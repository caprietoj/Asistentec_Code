"""Inicios de sesión dentro de la app. La contraseña solo se escribe en la página de la plataforma, en el navegador de la persona."""
import asyncio
import base64
import contextlib
import hashlib
import json
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from .. import config, vault
from ..errors import Friendly
from ..providers.http import client
from ..providers.plans import AGENT, ChatGPT, OpenCodeGo, host, pack

PATIENCE = 600  # segundos para terminar en el navegador
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
NEW = "dynamic_agent_client"  # con este nombre se registra la app la primera vez; luego usa el que le den


@dataclass
class Attempt:
    url: str = ""
    code: str = ""  # para comprobar que la página del navegador es la que abrió la app
    error: str = ""
    running: bool = True
    task: asyncio.Task | None = field(default=None, repr=False)


_attempts: dict[str, Attempt] = {}


def attempt(ident: str) -> Attempt | None:
    return _attempts.get(ident)


def cancel(ident: str) -> None:
    if (old := _attempts.pop(ident, None)) and old.task:
        old.task.cancel()


async def start(ident: str, keep: Callable[[dict], Awaitable[None]]) -> dict:
    """Prepara la página que hay que abrir y se queda esperando. Al terminar, entrega el permiso a keep."""
    cancel(ident)
    now = _attempts[ident] = Attempt()
    try:
        waiting = await WAYS[ident](now)
    except Friendly:
        _attempts.pop(ident, None)
        raise

    async def finish() -> None:
        try:
            async with asyncio.timeout(PATIENCE):
                held = await waiting
            await keep(held)
        except TimeoutError:
            now.error = "Se acabó el tiempo para iniciar sesión. Vuelve a intentarlo."
        except Friendly as e:
            now.error = e.message
        except Exception as e:  # una respuesta que no se esperaba: que no se quede girando para siempre
            print(f"signin: {type(e).__name__}", flush=True)
            now.error = "No se pudo completar el inicio de sesión. Vuelve a intentarlo."
        finally:
            now.running = False
    now.task = asyncio.create_task(finish())
    return {"url": now.url, "code": now.code}


# --- OpenCode Go: la persona confirma un código en la página de OpenCode ---

async def _opencode(now: Attempt):
    label, base = OpenCodeGo.title, OpenCodeGo.console

    async def post(path: str, body: dict):
        async with client(label) as c:
            return await c.post(base + path, json={"client_id": config.APP, **body}, headers={"User-Agent": AGENT})

    r = await post("/auth/device/code", {"supports_org_scope": True})
    if r.status_code >= 300:
        raise Friendly(f"{label} no deja iniciar sesión ahora mismo ({r.status_code}). Prueba en un rato.", "provider", 502)
    device = r.json()
    now.url, now.code = urljoin(base + "/", device["verification_uri_complete"]), device["user_code"]
    if urlsplit(now.url)[:2] != urlsplit(base)[:2]:
        raise Friendly(f"{label} dio una dirección que no es suya, así que no la he abierto.", "provider", 502)

    async def wait() -> dict:
        pause, end = float(device.get("interval") or 5), time.monotonic() + float(device.get("expires_in") or PATIENCE)
        while time.monotonic() < end:
            await asyncio.sleep(pause)
            try:
                r = await post("/auth/device/token", {"grant_type": "urn:ietf:params:oauth:grant-type:device_code", "device_code": device["device_code"]})
                answer = r.json()
            except (Friendly, ValueError):
                continue  # un corte de la conexión mientras se cambia de app
            if r.status_code < 300 and "error" not in answer:
                return pack(answer, org=answer.get("org_id") or "")
            problem = answer.get("error")
            if problem == "slow_down":
                pause += 5
            elif problem == "access_denied":
                raise Friendly("Rechazaste el acceso en la página de OpenCode.", "sign_in", 409)
            elif problem != "authorization_pending":
                break
        raise Friendly("El código caducó. Vuelve a iniciar sesión.", "sign_in", 409)
    return wait()


# --- ChatGPT: el navegador devuelve a la persona a una dirección de este mismo aparato ---

PAGE = """<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Asistentec</title>
<body style="margin:0;min-height:100vh;display:grid;place-content:center;gap:16px;text-align:center;padding:24px;font:18px system-ui;background:#101a3d;color:#fff">
<h1 style="font-size:26px;margin:0">{title}</h1><p style="margin:0">{text}</p>{link}</body></html>"""
BACK = '<p><a href="asistentec://volver" style="display:inline-block;padding:14px 22px;border-radius:26px;background:#ffbf4a;color:#101a3d;text-decoration:none;font-weight:600">Volver a Asistentec</a></p>'


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _raw(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


async def _listen(state: str):
    """Espera la vuelta del navegador en este aparato. Devuelve el servidor, su dirección y la promesa de los datos."""
    came: asyncio.Future[dict] = asyncio.get_running_loop().create_future()

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(ConnectionError, TimeoutError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 20)
            target = urlsplit(head.split(b" ", 2)[1].decode("latin-1"))
            data = {k: v[0] for k, v in parse_qs(target.query).items()}
            mine = target.path == "/auth/callback" and secrets.compare_digest(data.get("state", "").encode(), state.encode())
            good = mine and "code" in data
            link = BACK if config.PLATFORM == "android" else ""
            page = PAGE.format(title="Ya casi está" if good else "No se ha conectado", link=link if mine else "",
                               text="Vuelve a Asistentec para terminar." if good else "Vuelve a Asistentec e inténtalo de nuevo.").encode()
            writer.write(f"HTTP/1.1 {'200 OK' if mine else '404 Not Found'}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(page)}\r\n"
                         "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n\r\n".encode() + page)
            await writer.drain()
            if mine and not came.done():
                came.set_result(data)
        writer.close()

    for port in (1455, 0):
        with contextlib.suppress(OSError):
            server = await asyncio.start_server(serve, "127.0.0.1", port, limit=32 * 1024)
            return server, f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/auth/callback", came
    raise Friendly("No se pudo preparar el inicio de sesión en este aparato.", "sign_in", 500)


def signed(token: str, keys: list[dict]) -> dict:
    """Comprueba la firma RS256 y devuelve lo que afirma. Hecho a mano porque en el teléfono no hay biblioteca que lo haga."""
    try:
        head, body, mark = token.split(".")
        about = json.loads(_raw(head))
        key = next(k for k in keys if k.get("kty") == "RSA" and k.get("kid") == about.get("kid"))
        if about.get("alg") != "RS256":
            raise ValueError
        n, e = int.from_bytes(_raw(key["n"])), int.from_bytes(_raw(key["e"]))
        size, sent = (n.bit_length() + 7) // 8, _raw(mark)
        wanted = b"\x30\x31\x30\x0d\x06\x09\x60\x86\x48\x01\x65\x03\x04\x02\x01\x05\x00\x04\x20" + hashlib.sha256(f"{head}.{body}".encode()).digest()
        padded = b"\x00\x01" + b"\xff" * (size - len(wanted) - 3) + b"\x00" + wanted
        if n.bit_length() < 2048 or len(sent) != size or not secrets.compare_digest(pow(int.from_bytes(sent), e, n).to_bytes(size), padded):
            raise ValueError
        return json.loads(_raw(body))
    except (ValueError, KeyError, StopIteration, TypeError) as error:
        raise Friendly("La respuesta de ChatGPT no se pudo comprobar, así que no la he aceptado.", "sign_in", 502) from error


async def _chatgpt(now: Attempt):
    known = vault.get("chatgpt:client")
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    server, back, came = await _listen(state)
    ask = {"client_id": known or NEW, **({} if known else {"agent_name_hint": "Asistentec"}), "ext_agent_host_id": f"urn:uuid:{host()}",
           "response_type": "code", "redirect_uri": back, "scope": SCOPES, "resource": ChatGPT.resource, "state": state, "nonce": nonce,
           "code_challenge_method": "S256", "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest())}
    now.url = f"{ChatGPT.auth}/authorize?{urlencode(ask)}"

    async def wait() -> dict:
        try:
            data = await came
        finally:
            server.close()
        try:
            return await exchange(data)
        except Friendly:
            vault.forget("chatgpt:client")  # quizá era de otra cuenta: la próxima vez se registra de nuevo
            raise

    async def exchange(data: dict) -> dict:
        if data.get("error") == "access_denied":
            raise Friendly("No diste permiso en la página de ChatGPT.", "sign_in", 409)
        mine = data.get("client_id") or known
        if "code" not in data or not mine or mine == NEW or (known and mine != known):
            raise Friendly("ChatGPT no completó el inicio de sesión. Vuelve a intentarlo.", "sign_in", 502)
        async with client(ChatGPT.title) as c:
            r = await c.post(ChatGPT.auth + "/oauth/token", data={"grant_type": "authorization_code", "client_id": mine, "code": data["code"],
                                                                  "code_verifier": verifier, "redirect_uri": back, "resource": ChatGPT.resource})
            keys = await c.get(urljoin(ChatGPT.auth, "/.well-known/jwks.json"))
        if r.status_code >= 300 or keys.status_code >= 300:
            raise Friendly("ChatGPT no completó el inicio de sesión. Vuelve a intentarlo.", "sign_in", 502)
        answer = r.json()
        who = signed(answer.get("id_token") or "", keys.json().get("keys", []))
        meant = who.get("aud") if isinstance(who.get("aud"), list) else [who.get("aud")]
        if urlsplit(who.get("iss") or "")[:2] != urlsplit(ChatGPT.auth)[:2] or mine not in meant or who.get("nonce") != nonce or float(who.get("exp") or 0) < time.time() - 120:
            raise Friendly("La respuesta de ChatGPT no se pudo comprobar, así que no la he aceptado.", "sign_in", 502)
        vault.put("chatgpt:client", mine)
        if PLAN_SCOPE not in (answer.get("scope") or "").split():
            raise Friendly("Entraste con tu cuenta, pero sin permiso para usar tu plan de ChatGPT. Vuelve a entrar y acéptalo.", "sign_in", 409)
        return pack(answer, client=mine, id=answer["id_token"], sub=who.get("sub", ""))
    return wait()


WAYS = {"opencode-go": _opencode, "chatgpt": _chatgpt}
