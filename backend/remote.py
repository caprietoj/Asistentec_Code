"""El teléfono da órdenes al ordenador unido. La otra punta está en link.py y el cifrado, en wire.py."""
import asyncio
import contextlib
import json
import platform
import re
import secrets
import socket
import ssl
import time
from collections.abc import AsyncIterator

from . import config, vault, wire
from .errors import Friendly
from .link import addresses
from .services import power

SILENCE = 5 * 60  # una IA puede tardar en pensar
CALLED = 5  # segundos que se espera a que el ordenador llame
JOINING = 9  # al unirse por primera vez, algo más
RINGING = 1.5  # cada cuánto se repite la señal de encendido
WAKING = 110  # segundos que se espera a un ordenador que se está encendiendo
EARS = (*wire.PORTS, 0)  # dónde se oye al ordenador; el primero es donde él avisa


class _Rejected(Exception):
    """Hay alguien ahí, pero no reconoce la llave."""


def saved() -> dict | None:
    return json.loads(vault.get("pc") or "null")


def _keep(pc: dict) -> None:
    vault.put("pc", json.dumps(pc))


def public() -> dict | None:
    pc = saved()
    return {"pc": pc["pc"], "address": pc["places"][0][0], "wakes": bool(pc.get("cards"))} if pc else None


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
    return await _greet(sock, identity, key)


async def _greet(sock: socket.socket, identity: str, key: bytes):
    try:
        return await asyncio.open_connection(sock=sock, ssl=wire.client_context(identity, key), server_hostname="", ssl_handshake_timeout=8, limit=16 * 1024 * 1024)
    except (OSError, ssl.SSLError):  # asyncio ya cierra el enchufe: cerrarlo aquí también se lo quitaría a la siguiente conexión
        raise _Rejected from None


class _Ear(asyncio.DatagramProtocol):
    """El teléfono también espera: pide al ordenador que le llame, por si a él no le dejan entrar."""

    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.knocks: dict[tuple[str, int], float] = {}  # ordenadores que se han dado a conocer
        self.asking: dict[str, bytes] = {}
        self.arrived: asyncio.Queue[tuple[socket.socket, str]] = asyncio.Queue()

    async def open(self) -> None:
        self.door = socket.socket()
        self.door.setblocking(False)
        self.door.bind(("0.0.0.0", 0))
        self.door.listen(8)
        self.port = self.door.getsockname()[1]
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setblocking(False)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        for port in EARS:
            with contextlib.suppress(OSError):
                s.bind(("0.0.0.0", port))
                break
        self.voice, _ = await self.loop.create_datagram_endpoint(lambda: self, sock=s)
        self.waiting = asyncio.create_task(self._wait())

    async def _wait(self) -> None:
        while True:
            try:
                sock, place = await self.loop.sock_accept(self.door)
            except OSError:
                await asyncio.sleep(0.2)
                continue
            if self.asking:
                self.arrived.put_nowait((sock, place[0]))
            else:
                sock.close()

    def datagram_received(self, data, place):
        if data == wire.KNOCK:
            if len(self.knocks) > 20:
                self.knocks.clear()
            self.knocks[place] = time.monotonic()
            for question in self.asking.values():
                self._say(question, place)

    def error_received(self, _):
        pass

    def _say(self, question: bytes, place) -> None:
        with contextlib.suppress(OSError):
            self.voice.sendto(question, place)

    async def called(self, places, want: str, identity: str, key: bytes, patience: float):
        """Pide la llamada por todos los caminos hasta que llega. Devuelve lo mismo que _reach, o None."""
        once = secrets.token_hex(4)
        question = self.asking[once] = wire.request(want, self.port, once)
        rejected, end = False, self.loop.time() + patience
        try:
            while (left := end - self.loop.time()) > 0:
                recent = [p for p, t in self.knocks.items() if time.monotonic() - t < 60]
                for place in dict.fromkeys([*recent, *places, wire.MEET, ("255.255.255.255", wire.PORT)]):
                    self._say(question, place)
                try:
                    sock, host = await asyncio.wait_for(self.arrived.get(), min(left, 0.8))
                except TimeoutError:
                    continue
                try:
                    pair = await _greet(sock, identity, key)
                    # Su entrada es desde donde se da a conocer; no siempre es la de costumbre.
                    port = next((p for h, p in [*reversed(self.knocks), *places] if h == host), wire.PORT)
                    return (host, port), pair
                except _Rejected:
                    rejected, once_more = True, secrets.token_hex(4)
                    self.asking.pop(once)
                    once, end = once_more, min(end, self.loop.time() + 1.5)
                    question = self.asking[once] = wire.request(want, self.port, once)
            if rejected:
                raise _Rejected
            return None
        finally:
            self.asking.pop(once, None)
            while not self.asking and not self.arrived.empty():
                self.arrived.get_nowait()[0].close()

    def close(self) -> None:
        with contextlib.suppress(RuntimeError):  # el motor ya se estaba cerrando
            self.waiting.cancel()
            self.voice.close()
        self.door.close()


_ear: _Ear | None = None


async def _listen() -> _Ear | None:
    global _ear
    if _ear and _ear.loop is not asyncio.get_running_loop():
        _ear.close()
        _ear = None
    if not _ear:
        ear = _Ear()
        try:
            await ear.open()
        except OSError:
            return None  # se sigue pudiendo llamar
        _ear = ear
    return _ear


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


async def _straight(places, want: str, identity: str, key: bytes):
    """Llama a las direcciones conocidas y, si ninguna contesta, a la que se encuentre preguntando en la red."""
    rejected, tried = False, []
    for search in (False, True):
        new = [p for p in (await _look_around(want) if search else places) if p not in tried]
        tried += new
        calls = [asyncio.create_task(_named(p, identity, key)) for p in new]
        try:
            for call in asyncio.as_completed(calls):
                try:
                    if found := await call:
                        calls = [c for c in calls if not c.done() or c.exception() or c.result() is not found]
                        return found
                except _Rejected:
                    rejected = True
        finally:
            _discard(calls)
    if rejected:
        raise _Rejected
    return None


def _discard(calls) -> None:
    """Corta las llamadas que ya no hacen falta, también las que justo acaban de contestar."""
    def hang_up(call):
        if not call.cancelled() and not call.exception() and call.result():
            call.result()[1][1].close()
    for call in calls:
        call.cancel()
        call.add_done_callback(hang_up)


async def _named(place, identity, key):
    pair = await _open(place, identity, key)
    return pair and (place, pair)


_easy = False  # la última vez bastó con llamar


async def _reach(places: list[tuple[str, int]], want: str, identity: str, key: bytes, patience: float):
    """Llama al ordenador y a la vez le pide que llame él: vale lo primero que funcione. Devuelve su dirección y la conexión."""
    global _easy
    ear = await _listen()

    async def called():
        if _easy:
            await asyncio.sleep(0.5)
        return await ear.called(places, want, identity, key, patience)
    straight = asyncio.create_task(_straight(places, want, identity, key))
    left, rejected, found = {straight, *([asyncio.create_task(called())] if ear else [])}, False, None
    try:
        while left and not found:
            done, left = await asyncio.wait(left, timeout=1.5 if rejected else None, return_when=asyncio.FIRST_COMPLETED)
            if not done:
                break
            for task in done:
                if isinstance(task.exception(), _Rejected):
                    rejected = True
                elif result := task.result():
                    if found:
                        result[1][1].close()  # llegaron las dos a la vez: sobra una
                    else:
                        found, _easy = result, task is straight
    finally:
        _discard(left)
    if not found and rejected:
        raise _Rejected
    return found


def _nets(places) -> tuple[list[str], list[str]]:
    """Las redes de este teléfono y las del ordenador, sin el último número."""
    return [a.rsplit(".", 1)[0] for a in addresses()], [p[0].rsplit(".", 1)[0] for p in places if re.fullmatch(r"[0-9.]+", p[0])]


def _why(places) -> str:
    """Por qué puede no aparecer, con lo que se sabe de la red."""
    own, his = _nets(places)
    if not own:
        return "Este teléfono no está conectado a ninguna red. Conéctalo a la de tu casa."
    if his and not set(own) & set(his):
        return (f"Este teléfono está en otra red ({own[0]}.x) y tu ordenador en la {his[0]}.x. "
                "Mira que no esté usando los datos móviles, una VPN o la red de invitados.")
    return ("Da igual que uno vaya por cable y otro por wifi, pero tienen que ser del mismo router y no de la red de invitados. "
            "Comprueba que el ordenador está encendido y con Asistentec abierto.")


async def _connect():
    pc = saved()
    if not pc:
        raise Friendly("Todavía no has unido este teléfono con tu ordenador.", "no_pc", 409)
    places = [tuple(p) for p in pc["places"]]
    try:
        found = await _reach(places, pc["machine"], pc["id"], bytes.fromhex(pc["key"]), CALLED)
    except _Rejected:
        raise Friendly("Tu ordenador ya no reconoce este teléfono. Vuelve a unirlos en la sección «Mi PC».", "unpaired", 403) from None
    if not found:
        raise Friendly(f"No encuentro tu ordenador. {_why(places)}", "no_reach", 502)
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


async def hello() -> dict:
    return _learn(await call("hello", wakes=True))


def _learn(said: dict) -> dict:
    """Se queda con lo que hace falta para encenderlo otro día, cuando ya no pueda contestar."""
    new = {k: said[k] for k in ("pc", "cards", "wakes") if k in said}
    if (pc := saved()) and any(pc.get(k) != v for k, v in new.items()):
        _keep({**pc, **new})
    return said


# --- Encenderlo ---

_enough: asyncio.Event | None = None


def give_up() -> None:
    """La persona ya no quiere esperar a que el ordenador conteste."""
    if _enough:
        _enough.set()


async def _unless(stop: asyncio.Event, work):
    """Espera a `work`, salvo que la persona diga basta."""
    doing, waiter = asyncio.create_task(work), asyncio.create_task(stop.wait())
    try:
        await asyncio.wait({doing, waiter}, return_when=asyncio.FIRST_COMPLETED)
        if doing.done():
            return doing.result()
        raise Friendly("He dejado de intentarlo.", "stopped", 409)
    finally:
        waiter.cancel()
        doing.cancel()  # si ya terminó, no hace nada


async def _connect_awake() -> AsyncIterator[tuple | None]:
    """Como _connect, pero si el ordenador no contesta le manda la señal de encendido e insiste. Entrega None mientras espera y al final la conexión."""
    global _enough
    stop = _enough = asyncio.Event()
    pc = saved() or {"places": []}
    own, his = _nets(pc["places"])
    home = bool(set(own) & set(his))
    everywhere = list(dict.fromkeys([f"{net}.255" for net in (*own, *his)] + [p[0] for p in pc["places"]]))

    async def ring():
        while True:  # si está despierto, contesta antes de que empiece a sonar
            await asyncio.sleep(RINGING)
            await asyncio.to_thread(power.signal, pc["cards"], everywhere)
    bell = asyncio.create_task(ring()) if home and pc.get("cards") else None
    try:
        try:
            yield await _unless(stop, _connect())
            return
        except Friendly as e:
            if e.code != "no_reach" or not home:
                raise
            if not bell:
                raise Friendly(f"{e.message} Si está dormido, todavía no sé despertarlo: enciéndelo tú una vez, actualiza Asistentec en él y abre aquí «Mi PC».", e.code, e.status) from None
        # Aunque la última noticia sea que no estaba preparado, pudo prepararse después: se intenta igual.
        end = time.monotonic() + (WAKING if pc.get("wakes") else WAKING / 2)
        while time.monotonic() < end:
            yield None
            try:
                yield await _unless(stop, _connect())
                return
            except Friendly as e:
                if e.code != "no_reach":
                    raise
            await _unless(stop, asyncio.sleep(1))
    finally:
        if bell:
            bell.cancel()
    raise Friendly("Le mandé la señal de encendido durante un rato, pero tu ordenador no despierta. "
                   + ("" if pc.get("wakes") else "Mira que en él esté activado «Encender este ordenador a distancia», en la sección Teléfono. ")
                   + "Si estaba suspendido, puede que su tarjeta de red no sepa despertarlo: usa «Descansar» en lugar de Suspender y siempre lo encontraré. "
                   "Si estaba apagado del todo, puede que esté esperando tu contraseña o que su BIOS no permita encenderlo por la red.", "asleep", 502)


async def wake() -> dict:
    async for pair in _connect_awake():
        if pair:
            said = _learn(await _ask(pair, {"do": "hello", "wakes": True}, 20))
            if said.get("locked") and said.get("opens"):  # encenderlo a propósito es para usarlo
                with contextlib.suppress(Friendly):
                    await call("open")
                    said["locked"] = False
            return said
    raise Friendly(*LOST)


async def chat(conversation: int | None, text: str, look: bool) -> AsyncIterator[dict]:
    try:
        async for pair in _connect_awake():
            if pair:
                break
            yield {"type": "waking"}
        reader, writer = pair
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
        found = await _reach([*typed, *places], wire.PAIR, wire.PAIR, key, JOINING)
    except _Rejected:
        raise Friendly("El ordenador no aceptó el código. Puede haber caducado: pide otro y vuelve a probar.", "code") from None
    if not found:
        raise Friendly(f"No encuentro tu ordenador. {_why([*typed, *places])}"
                       + ("" if typed or places else " También puedes escribir la dirección que sale junto al código."), "no_reach", 502)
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
