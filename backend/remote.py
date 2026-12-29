"""El teléfono da órdenes al ordenador unido. La otra punta está en link.py y el cifrado, en wire.py."""
import asyncio
import contextlib
import json
import platform
import re
import socket
import ssl
from collections.abc import AsyncIterator

from . import config, vault, wire
from .errors import Friendly

SILENCE = 5 * 60  # una IA puede tardar en pensar


class _Rejected(Exception):
    """Hay alguien ahí, pero no reconoce la llave."""


def saved() -> dict | None:
    return json.loads(vault.get("pc") or "null")


def _keep(pc: dict) -> None:
    vault.put("pc", json.dumps(pc))


def public() -> dict | None:
    pc = saved()
    return {"pc": pc["pc"], "address": pc["places"][0][0]} if pc else None


def _own_name() -> str:
    if config.PLATFORM == "android":
        with contextlib.suppress(Exception):  # el nombre es un adorno: sin él se une igual
            a = platform.android_ver()
            maker = a.manufacturer.capitalize()
            return a.model if a.model.lower().startswith(maker.lower()) else f"{maker} {a.model}".strip()
        return "Teléfono"
    return socket.gethostname()


async def _open(place: tuple[str, int], identity: str, key: bytes, patience: float = 3):
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(patience):
            info = await loop.getaddrinfo(*place, family=socket.AF_INET, type=socket.SOCK_STREAM)
            sock = socket.socket()
            sock.setblocking(False)
            try:
                await loop.sock_connect(sock, info[0][4])
            except BaseException:
                sock.close()
                raise
    except (OSError, UnicodeError):  # incluye que se acabe el tiempo
        return None
    try:
        return await asyncio.open_connection(sock=sock, ssl=wire.client_context(identity, key), server_hostname="", ssl_handshake_timeout=8, limit=16 * 1024 * 1024)
    except (OSError, ssl.SSLError):
        sock.close()
        raise _Rejected from None


async def _look_around(want: str, seconds: float = 1.3) -> list[tuple[str, int]]:
    """Pregunta en la red de casa dónde está el ordenador: su dirección puede cambiar de un día para otro."""
    found: list[tuple[str, int]] = []

    class Ask(asyncio.DatagramProtocol):
        def datagram_received(self, data, place):
            with contextlib.suppress(ValueError, KeyError, TypeError):
                port = json.loads(data)["asistentec"]
                if port in wire.PORTS and (place[0], port) not in found:
                    found.append((place[0], port))

        def error_received(self, _):
            pass
    try:
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(Ask, local_addr=("0.0.0.0", 0), allow_broadcast=True)
    except OSError:
        return found
    try:
        for _ in range(2):  # un paquete se puede perder
            for port in wire.PORTS:
                with contextlib.suppress(OSError):
                    transport.sendto(wire.GREETING + want.encode(), ("255.255.255.255", port))
            await asyncio.sleep(seconds / 2)
            if found:
                break
    finally:
        transport.close()
    return found


async def _reach(places: list[tuple[str, int]], want: str, identity: str, key: bytes):
    """Prueba las direcciones conocidas y, si ninguna contesta, busca en la red. Devuelve la que funcionó y su conexión."""
    rejected = False
    tried = []
    for search in (False, True):
        for place in await _look_around(want) if search else places:
            if place in tried:
                continue
            tried.append(place)
            try:
                if pair := await _open(place, identity, key):
                    return place, pair
            except _Rejected:
                rejected = True
    if rejected:
        raise _Rejected
    return None


async def _connect():
    pc = saved()
    if not pc:
        raise Friendly("Todavía no has unido este teléfono con tu ordenador.", "no_pc", 409)
    places = [tuple(p) for p in pc["places"]]
    try:
        found = await _reach(places, pc["machine"], pc["id"], bytes.fromhex(pc["key"]))
    except _Rejected:
        raise Friendly("Tu ordenador ya no reconoce este teléfono. Vuelve a unirlos en la sección «Mi PC».", "unpaired", 403) from None
    if not found:
        raise Friendly("No encuentro tu ordenador. Comprueba que está encendido, con Asistentec abierto, y que los dos usan la misma red wifi.", "no_reach", 502)
    place, pair = found
    if place != places[0]:
        _keep({**pc, "places": [place, *(p for p in places if p != place)][:6]})
    return pair


LOST = ("Se cortó la conexión con tu ordenador.", "no_reach", 502)


async def _read(reader, patience: float) -> dict | None:
    try:
        line = await asyncio.wait_for(reader.readline(), patience)
        return json.loads(line) if line else None
    except (OSError, ValueError, TimeoutError):  # incluye los fallos del cifrado
        raise Friendly(*LOST) from None


async def _send(pair, request: dict) -> None:
    try:
        await wire.put(pair[1], request)
    except (OSError, TimeoutError):
        raise Friendly(*LOST) from None


async def _ask(pair, request: dict, patience: float):
    try:
        await _send(pair, request)
        answer = await _read(pair[0], patience)
    finally:
        pair[1].close()
    if answer is None:
        raise Friendly(*LOST)
    if "error" in answer:
        raise Friendly(answer["error"], answer.get("code", "error"), 409)
    return answer.get("ok")


async def call(do: str, patience: float = 20, **data):
    return await _ask(await _connect(), {"do": do, **data}, patience)


async def chat(conversation: int | None, text: str, look: bool) -> AsyncIterator[dict]:
    try:
        reader, writer = await _connect()
        try:
            await _send((reader, writer), {"do": "chat", "conversation": conversation, "text": text, "look": look})
            ended = False
            while (event := await _read(reader, SILENCE)) is not None:
                ended = ended or event.get("type") in ("done", "error", "capture")
                yield event
            if not ended:
                raise Friendly(*LOST)
        finally:
            writer.close()
    except Friendly as e:
        yield {"type": "error", "message": e.message, "code": e.code}


def _typed(address: str) -> list[tuple[str, int]]:
    address = address.strip()
    if not address:
        return []
    m = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9.-]{0,200})(?::(\d{1,5}))?", address)
    if not m or not 0 < int(m[2] or wire.PORT) < 65536:
        raise Friendly("Esa dirección no es correcta. Tiene que ser como 192.168.1.20.", "address")
    return [(m[1], int(m[2] or wire.PORT))]


async def pair(code: str, address: str = "") -> dict:
    """Une este teléfono con el ordenador que enseña el código. Sustituye al que hubiera."""
    secret, places = wire.read_label(code)
    typed = _typed(address)
    key = await asyncio.to_thread(wire.code_key, secret)
    try:
        found = await _reach([*typed, *places], wire.PAIR, wire.PAIR, key)
    except _Rejected:
        raise Friendly("El ordenador no aceptó el código. Puede haber caducado: pide otro y vuelve a probar.", "code") from None
    if not found:
        raise Friendly("No encuentro tu ordenador. Comprueba que los dos usan la misma red wifi"
                       + ("." if typed or places else " o escribe también la dirección que sale junto al código."), "no_reach", 502)
    place, connection = found
    new = await _ask(connection, {"do": "join", "name": _own_name()}, 20)
    _keep({**new, "places": list(dict.fromkeys([place, *places]))})
    return public()


async def leave() -> None:
    """Olvida el ordenador y, si está a mano, le dice que olvide este teléfono."""
    if saved():
        with contextlib.suppress(Friendly):
            await call("bye", 5)
        vault.forget("pc")
