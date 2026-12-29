"""Las plataformas que se conectan con una suscripción: qué hay instalado, si hay sesión y cómo iniciarla."""
import asyncio
import json
import os
import subprocess
from dataclasses import dataclass

from .. import config, db, providers, vault
from ..errors import Friendly
from ..providers.base import Message
from ..providers.subscription import environment, find
from . import packs, signin

# Modelos rápidos que además ven imágenes, por orden de preferencia.
PREFERRED = ("kimi-k3.2-flash", "glm-5.3-flash", "kimi-k3")


@dataclass
class Way:
    """Una forma de entrar en una plataforma: qué programa hace falta y cómo abre su inicio de sesión."""
    type: str
    program: str
    login: list[str]
    source: str = ""  # la parte de OpenCode que corresponde a esta plataforma


PLATFORMS: dict[str, tuple[str, str, list[Way]]] = {
    "opencode-go": ("OpenCode Go", "https://opencode.ai/docs/", [
        Way("opencode", "opencode", ["auth", "login", "opencode", "--method", "device"], "opencode-go")]),
    "chatgpt": ("ChatGPT", "https://developers.openai.com/codex/cli", [
        Way("codex", "codex", ["login"]),
        Way("opencode", "opencode", ["auth", "login", "openai", "--method", "chatgpt-browser"], "openai")]),
    "claude": ("Claude", "https://code.claude.com/docs/en/setup", [Way("claude", "claude", ["auth", "login"])]),
    "grok": ("Grok", "https://docs.x.ai/build/overview", [Way("grok", "grok", ["login", "--oauth"])]),
    "copilot": ("GitHub Copilot", "https://opencode.ai/docs/", [
        Way("opencode", "opencode", ["auth", "login", "github-copilot", "--method", "device"], "github-copilot")]),
}

TERMINALS = (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"), ("xfce4-terminal", "-x"), ("xterm", "-e"))
# La ventana espera al terminar para que se pueda leer si algo salió mal.
WAIT = '"$@"; printf "\\nYa puedes cerrar esta ventana y volver a la app. "; read -r _'


# Quien publica un instalador de una línea lo enseña así en su web: (Windows, los demás).
SETUP = {"grok": ("irm https://x.ai/cli/unified/install.ps1 | iex", "curl -fsSL https://x.ai/cli/unified/install.sh | bash")}


def _platform(ident: str) -> tuple[str, str, list[Way]]:
    if ident not in PLATFORMS:
        raise Friendly("Esa plataforma no existe.", "missing", 404)
    return PLATFORMS[ident]


def _way(ways: list[Way]) -> Way | None:
    return next((w for w in ways if find(w.program)), None)


def _connected(ident: str) -> str:
    for row in db.rows("SELECT id, config FROM providers ORDER BY id"):
        if json.loads(row["config"]).get("platform") == ident:
            return str(row["id"])
    return ""


def _provider(ident: str, name: str, way: Way):
    return providers.TYPES[way.type]("", name, {"platform": ident, **({"source": way.source} if way.source else {})})


def _online() -> None:
    if db.settings()["offline"]:
        raise Friendly("El modo sin internet está activado. Desactívalo para usar tus suscripciones.", "offline", 409)


async def status(ident: str) -> dict:
    name, install, ways = _platform(ident)
    way, connected, inside = _way(ways), _connected(ident), ident in signin.WAYS
    if connected:
        state = "connected"
    elif not way and not inside:
        state = "missing"
    elif db.settings()["offline"]:
        state = "offline"
    else:
        state = "ready" if way and await _ready(ident, name, way) else "signed_out"
    now, job = signin.attempt(ident), packs.job("opencode") if ident == "copilot" else None
    return {"id": ident, "name": name, "state": state, "provider": connected, "install": install, "inside": inside,
            "through": "OpenCode" if way and way.type == "opencode" and ident != "opencode-go" and (not inside or state == "ready") else "",
            "waiting": bool(now and now.running), "url": now.url if now and now.running else "", "code": now.code if now and now.running else "", "error": now.error if now else (job or {}).get("error", ""),
            "setup": "" if state != "missing" else "download" if ident == "copilot" and "opencode" in packs.PACKS else "window" if ident in SETUP else "",
            "loading": job["done"] / packs.PACKS["opencode"]["mb"] / 1e6 if job and job["state"] == "running" else None}


async def _ready(ident: str, name: str, way: Way) -> bool:
    try:
        return await _provider(ident, name, way).signed_in()
    except (Friendly, OSError):
        return False  # un programa que no arranca no debe esconder a los demás


async def everything() -> list[dict]:
    if config.PLATFORM == "android":
        return list(await asyncio.gather(*(status(i) for i in signin.WAYS)))  # los programas oficiales solo existen para ordenador
    # Anthropic no permite que una app repartida a otras personas ofrezca entrar con la cuenta de Claude:
    # en la versión para compartir solo aparece si ya estaba conectada.
    offered = [i for i in PLATFORMS if not (i == "claude" and config.PUBLIC and not _connected(i))]
    return list(await asyncio.gather(*(status(i) for i in offered)))


async def login(ident: str) -> dict:
    """Devuelve la página que hay que abrir o, si la plataforma lo hace con su programa, lo abre en su ventana."""
    _online()
    name, _, ways = _platform(ident)
    if ident in signin.WAYS:
        return await signin.start(ident, lambda held: _keep(ident, name, held))
    way = _way(ways)
    if not way:
        raise Friendly(f"Antes hay que instalar el programa de {name}.", "no_program", 409)
    if os.name == "nt":
        subprocess.Popen(["cmd", "/k", find(way.program), *way.login], env=environment(), creationflags=0x10)  # en su propia ventana
    else:
        _window([find(way.program), *way.login], f"{way.program} {' '.join(way.login)}")
    return {"url": "", "code": ""}


def _window(command: list[str], written: str) -> None:
    terminal = next(((t, flag) for t, flag in TERMINALS if find(t)), None)
    if not terminal:
        raise Friendly(f"No encuentro una ventana de terminal. Abre una y escribe: {written}", "no_terminal", 409)
    subprocess.Popen([find(terminal[0]), terminal[1], "sh", "-c", WAIT, "sh", *command],
                     env=environment(), start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def setup(ident: str) -> None:
    """Instala el programa oficial que falta: el de OpenCode lo descarga la app; el de Grok, su propio instalador, a la vista."""
    _online()
    _platform(ident)
    if ident == "copilot":
        packs.install("opencode")
    elif ident not in SETUP:
        raise Friendly("Esta plataforma no necesita instalar nada.", "missing", 404)
    elif os.name == "nt":
        subprocess.Popen(["powershell", "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", SETUP[ident][0]], env=environment(), creationflags=0x10)
    else:
        _window(["bash", "-c", SETUP[ident][1]], SETUP[ident][1])


async def _keep(ident: str, name: str, held: dict) -> None:
    """Guarda la cuenta recién abierta y comprueba con una pregunta mínima que contesta."""
    old = _connected(ident)
    new = str(db.run("INSERT INTO providers (type, label, config) VALUES (?, ?, ?)", ident, name, json.dumps({"platform": ident})))
    vault.put(f"provider:{new}", json.dumps(held))
    p = providers.get(new)
    try:
        chosen = await p.pick()
        if not chosen:
            raise Friendly(f"Tu cuenta no muestra ningún modelo de {name}. Comprueba que la suscripción esté activa.", "sign_in", 409)
        db.run("UPDATE providers SET config = ? WHERE id = ?", json.dumps({"platform": ident, "models": chosen}), new)
        async for _ in p.chat([Message("user", "Responde solo con la palabra: listo")], [], chosen["chat"]):
            pass
    except Friendly as e:
        if e.code not in ("limit", "timeout", "offline"):  # la cuenta vale aunque ahora mismo no pueda contestar
            db.run("DELETE FROM providers WHERE id = ?", new)
            await p.sign_out()
            vault.forget(f"provider:{new}")
            raise
    if old:
        db.run("DELETE FROM providers WHERE id = ?", old)
        vault.forget(f"provider:{old}")


async def connect(ident: str) -> str:
    """Hace una pregunta mínima de verdad y solo guarda la conexión si contesta."""
    _online()
    if already := _connected(ident):
        return already
    name, _, ways = _platform(ident)
    way = _way(ways)
    if not way:
        raise Friendly(f"Antes hay que instalar el programa de {name}.", "no_program", 409)
    p = _provider(ident, name, way)
    model = p.model("chat")
    if not model:
        found = await p.models()
        if not found:
            raise Friendly(f"Tu cuenta no muestra ningún modelo de {name}. Inicia sesión y comprueba que la suscripción esté activa.", "sign_in", 409)
        model = next((m for want in PREFERRED for m in found if m == p.prefix + want), found[0])
        p.config["models"] = {"chat": model, "vision": model}
    async for _ in p.chat([Message("user", "Responde solo con la palabra: listo")], [], model):
        pass
    # Mientras contestaba pudo pulsarse dos veces.
    return _connected(ident) or str(db.run("INSERT INTO providers (type, label, config) VALUES (?, ?, ?)", way.type, name, json.dumps(p.config)))
