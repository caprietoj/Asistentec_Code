"""El ordenador recibe órdenes de los teléfonos que la persona ha unido. Apagado hasta que ella lo enciende.

Lo que llega por aquí no pasa por la API interna: solo existen las peticiones de `_answer`, y ninguna toca ajustes, claves
ni cuentas. Las acciones delicadas siguen pidiendo permiso, salvo que la persona lo quitara en este ordenador; la tarjeta
sale en el teléfono que dio la orden.
"""
import asyncio
import contextlib
import ipaddress
import json
import secrets
import socket
import ssl
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

from . import agent, config, db, providers, tools, vault, wire
from .control import OVER, control
from .errors import Friendly
from .services import power, screen

PAIRING = 5 * 60  # segundos que vale un código
MISSES = 8  # intentos fallidos antes de retirar el código
CROWD = 24  # conexiones a la vez
WALK = 2.5  # segundos entre dos avisos a la red mientras se une un teléfono
VISIT = 20  # y a los teléfonos ya unidos: lo justo para que el cortafuegos no olvide el camino
AWAKE = 60  # cada cuánto se avisa a la ventana de que hay alguien al otro lado, para que el ordenador no se duerma
ALONE = 120  # segundos tras una orden antes de volver a bloquear la sesión que se abrió para ella
VIRTUAL = ("docker", "br-", "veth", "virbr", "lxc", "vmnet", "vboxnet")


def addresses() -> list[str]:
    """Las direcciones de este ordenador en su red, primero la que usa para salir."""
    found = []
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("8.8.8.8", 53))  # no envía nada: solo pregunta por dónde saldría
        found.append(s.getsockname()[0])
    if config.PLATFORM == "linux":
        import fcntl
        import struct
        for _, name in socket.if_nameindex():
            if name.startswith(VIRTUAL):
                continue
            with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                got = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name[:15].encode()))  # SIOCGIFADDR
                found.append(socket.inet_ntoa(got[20:24]))
    else:
        with contextlib.suppress(OSError):
            found += socket.gethostbyname_ex(socket.gethostname())[2]
    return [a for a in dict.fromkeys(found) if not a.startswith(("127.", "169.254.", "0."))][:4]


def _capture() -> str:
    """Una foto de la pantalla, para una pregunta sobre lo que se ve."""
    power.need_session()
    desk = screen.desk()
    try:
        return desk.picture()[0]
    finally:
        desk.close()


@dataclass
class Pairing:
    code: str
    key: bytes
    ends: float = field(default_factory=lambda: time.monotonic() + PAIRING)
    misses: int = 0


class _Bell(asyncio.DatagramProtocol):
    """Contesta a los teléfonos que preguntan en la red dónde está su ordenador."""

    def __init__(self, link):
        self.link = link

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, place):
        if self.link.expected(data):
            self.transport.sendto(json.dumps({"asistentec": self.link.port}).encode(), place)
        elif wanted := wire.requested(data):
            self.link.call_back(place, *wanted)

    def error_received(self, _):
        pass


class Link:
    def __init__(self):
        self.tell: Callable[[dict], None] = lambda _: None  # avisos para la ventana; los conecta __main__
        self.port = 0
        self.keys: dict[str, bytes] = {}
        self.pairing: Pairing | None = None
        self.talks: dict[int, str] = {}  # conversación en marcha → teléfono que la empezó
        self.cards: dict[str, str] = {}  # permiso pendiente → teléfono que lo pidió
        self.open: dict[asyncio.StreamWriter, str] = {}
        self._listener: socket.socket | None = None
        self._door: asyncio.Task | None = None
        self._bell = None
        self._calls: set[asyncio.Task] = set()
        self._meeting: socket.socket | None = None
        self._ears = None  # el otro sitio donde se oye a los teléfonos, además de la propia entrada
        self._walk: asyncio.Task | None = None
        self._answered: dict[str, float] = {}  # peticiones de llamada ya atendidas
        self.near: dict[str, str] = {}  # teléfono → su última dirección
        self._told = float("-inf")
        self._locking: asyncio.Task | None = None

    # --- Encender y apagar ---

    @property
    def machine(self) -> str:
        """El nombre con el que los teléfonos reconocen a este ordenador en la red."""
        if not (known := db.settings()["machine"]):
            known = secrets.token_hex(16)
            db.save_settings({"machine": known})
        return known

    async def start(self) -> None:
        if self._door:
            return
        if config.PLATFORM == "android":
            raise Friendly("Las órdenes a distancia las recibe el ordenador, no el teléfono.")
        await asyncio.to_thread(self._load)
        for port in wire.PORTS:
            s = socket.socket()
            # En Windows esta opción evita que otro programa se quede con el mismo puerto; en Linux, poder volver a abrirlo enseguida.
            s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
            try:
                s.bind(("0.0.0.0", port))
                break
            except OSError:
                s.close()
        else:
            raise Friendly("Otro programa ocupa la entrada que necesito. Reinicia el ordenador y vuelve a encenderlo.", "port", 500)
        s.listen(32)
        s.setblocking(False)
        self._listener, self.port = s, port
        self._door = asyncio.create_task(self._receive())
        with contextlib.suppress(OSError):  # sin esto sigue funcionando con la dirección del código
            self._bell, _ = await asyncio.get_running_loop().create_datagram_endpoint(lambda: _Bell(self), local_addr=("0.0.0.0", port))
        with contextlib.suppress(OSError):
            self._ears, _ = await asyncio.get_running_loop().create_datagram_endpoint(lambda: _Bell(self), sock=self._meet())
        self._walk = asyncio.create_task(self._stroll())

    def _meet(self) -> socket.socket:
        s = self._meeting = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setblocking(False)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # el sistema suele tener ya a alguien escuchando ahí
            if hasattr(socket, "SO_REUSEPORT"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            # En Linux se escucha solo la dirección del grupo, para no quitarle al sistema lo que va dirigido a él.
            s.bind((wire.MEET[0] if config.PLATFORM == "linux" else "", wire.MEET[1]))
            return s
        except OSError:
            s.close()
            raise

    async def _stroll(self) -> None:
        """Se da a conocer. Quien contesta a algo que salió de este ordenador sí puede entrar por el cortafuegos."""
        joined, last, before = set(), 0.0, []
        while True:
            places = await asyncio.to_thread(addresses)
            for a in places:
                if self._ears and a not in joined:
                    with contextlib.suppress(OSError):
                        self._meeting.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(wire.MEET[0]) + socket.inet_aton(a))
                    joined.add(a)
            joined &= set(places)  # si vuelve a una red de antes, se apunta otra vez
            around = set()
            if time.monotonic() - last > VISIT or places != before:
                before = places
                last = time.monotonic()
                around |= set(self.near.values())
            if self._current():
                for a in places:
                    around |= {str(h) for h in ipaddress.ip_network(f"{a}/24", strict=False).hosts()}
            for host in around - set(places):
                self._knock((host, wire.PORT))
            await asyncio.sleep(WALK)

    def _knock(self, place: tuple[str, int]) -> None:
        if self._bell:
            with contextlib.suppress(OSError):
                self._bell.sendto(wire.KNOCK, place)

    def _load(self) -> None:
        self.keys, self.near = {}, dict(db.settings()["near"])
        for d in db.rows("SELECT id FROM devices"):
            if key := vault.get(f"device:{d['id']}"):
                self.keys[d["id"]] = bytes.fromhex(key)

    async def stop(self) -> None:
        self.pairing = None
        if self._locking:
            self._locking.cancel()
            await asyncio.to_thread(power.close_session)  # sin nadie que la vigile, no se queda abierta
        door, self._door = self._door, None
        if door:
            door.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await door
        if self._listener:
            self._listener.close()
            self._listener = None
        if self._walk:
            self._walk.cancel()
            self._walk = None
        for ear in (self._bell, self._ears):
            if ear:
                ear.close()
        self._bell = self._ears = self._meeting = None
        for call in list(self._calls):
            call.cancel()
        for writer in list(self.open):
            writer.close()
        self.port = 0

    # --- Teléfonos ---

    def pair(self) -> None:
        if not self._door:
            raise Friendly("Enciende antes las órdenes desde el teléfono.", "off", 409)
        code = wire.new_code()
        self.pairing = Pairing(code, wire.code_key(code))

    def _current(self) -> Pairing | None:
        if self.pairing and time.monotonic() > self.pairing.ends:
            self.pairing = None
        return self.pairing

    def forget(self, ident: str) -> None:
        self.keys.pop(ident, None)
        if self.near.pop(ident, None):
            db.save_settings({"near": self.near})
        if ident in (taught := db.settings()["taught"]):
            db.save_settings({"taught": [t for t in taught if t != ident]})
        db.run("DELETE FROM devices WHERE id = ?", ident)
        vault.forget(f"device:{ident}")
        for card in [c for c, owner in self.cards.items() if owner == ident]:
            tools.reject(card)
            del self.cards[card]

    def _hush(self, ident: str) -> None:
        for talk in [t for t, owner in self.talks.items() if owner == ident]:
            agent.stop(talk)

    async def drop(self, ident: str) -> None:
        """Quita un teléfono y corta lo que tuviera abierto."""
        self._hush(ident)
        await asyncio.to_thread(self.forget, ident)
        for writer in [w for w, owner in self.open.items() if owner == ident]:
            writer.close()

    def public(self) -> dict:
        p, places, taught = self._current(), addresses() if self._door else [], db.settings()["taught"]
        return {"on": bool(self._door), "port": self.port, "default_port": self.port == wire.PORT, "addresses": places,
                "devices": [{**d, "wakes": d["id"] in taught} for d in db.rows("SELECT id, name, created, seen FROM devices ORDER BY created")],
                "pairing": {"code": wire.spaced(p.code), "label": wire.label(p.code, self.port, places),
                            "seconds": max(0, round(p.ends - time.monotonic()))} if p else None}

    def expected(self, data: bytes) -> bool:
        """¿Preguntan por este ordenador? Solo lo saben los teléfonos unidos, o cualquiera mientras se está uniendo uno."""
        if not data.startswith(wire.GREETING) or len(data) > 80:
            return False
        return self._known(data[len(wire.GREETING):].decode("ascii", "ignore"))

    def _known(self, want: str) -> bool:
        return bool(self._current()) if want == wire.PAIR else want == self.machine

    def call_back(self, place: tuple[str, int], want: str, port: int, once: str) -> None:
        """Un teléfono pide que lo llamen. Solo se llama a quien lo pide, dentro de la red de casa, y una vez por petición."""
        now = time.monotonic()
        self._answered = {k: t for k, t in self._answered.items() if now - t < 30}
        if once in self._answered or not self._known(want) or not ipaddress.ip_address(place[0]).is_private or len(self._calls) >= CROWD:
            return
        self._answered[once] = now
        self._knock(place)  # deja abierto el camino corto para la próxima vez
        self._take(self._dial((place[0], port), once))

    async def _dial(self, place: tuple[str, int], once: str) -> None:
        sock = socket.socket()
        sock.setblocking(False)
        try:
            async with asyncio.timeout(3):
                await asyncio.get_running_loop().sock_connect(sock, place)
        except OSError:  # incluye que se acabe el tiempo
            sock.close()
            self._answered.pop(once, None)  # si lo vuelve a pedir, se intenta otra vez
            return
        except BaseException:
            sock.close()
            raise
        await self._call(sock)

    def _take(self, work) -> None:
        call = asyncio.create_task(work)
        self._calls.add(call)
        call.add_done_callback(self._calls.discard)

    # --- Conexiones ---

    def _key_of(self, identity: str) -> bytes:
        if identity == wire.PAIR:
            p = self._current()
            return p.key if p else b""
        return self.keys.get(identity, b"")

    async def _receive(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            try:
                sock, _ = await loop.sock_accept(self._listener)
            except OSError:  # una llamada que se cortó antes de entrar
                await asyncio.sleep(0.2)
                continue
            if len(self._calls) >= CROWD:
                sock.close()
                continue
            self._take(self._call(sock))

    async def _call(self, sock: socket.socket) -> None:
        loop, who, writer = asyncio.get_running_loop(), [], None
        reader = asyncio.StreamReader(limit=wire.LONGEST)
        try:
            try:
                sock.setblocking(False)
                protocol = asyncio.StreamReaderProtocol(reader)
                transport, _ = await loop.connect_accepted_socket(lambda: protocol, sock, ssl=wire.server_context(self._key_of, who), ssl_handshake_timeout=10)
            except (OSError, ssl.SSLError):  # el enchufe ya lo cierra asyncio
                if who == [wire.PAIR] and self.pairing:
                    self.pairing.misses += 1
                    if self.pairing.misses >= MISSES:
                        self.pairing = None
                return
            writer = asyncio.StreamWriter(transport, protocol, reader, loop)
            self.open[writer] = who[0]
            place = transport.get_extra_info("peername")[0]
            if who[0] in self.keys and self.near.get(who[0]) != place:
                self.near[who[0]] = place
                db.save_settings({"near": self.near})
            request = json.loads(await asyncio.wait_for(reader.readline(), 15))
            if isinstance(request, dict):
                await self._reply(who[0], request, writer)
        except (OSError, ValueError, TimeoutError):  # se cortó, o lo que llegó no se entiende
            pass
        finally:
            if writer:
                self.open.pop(writer, None)
                writer.close()

    async def rest(self) -> None:
        """Sesión bloqueada y pantalla apagada, pero atento a los teléfonos."""
        if control.busy():
            raise Friendly("Estoy usando la pantalla para una tarea. Párala antes de descansar.", "busy", 409)
        await asyncio.to_thread(power.rest)
        self.tell({"event": "rest"})

    def _awake(self) -> None:
        if time.monotonic() - self._told > AWAKE:
            self._told = time.monotonic()
            self.tell({"event": "awake"})

    async def _lock_later(self) -> None:
        """Lo que se abrió para una orden no se queda abierto en una casa vacía. Si alguien usa el ratón, es que hay alguien."""
        def pointer():
            desk = screen.desk()
            try:
                return desk.pointer()
            finally:
                desk.close()
        async def where():
            with contextlib.suppress(Friendly):
                return await asyncio.to_thread(pointer)
        before = await where()
        await asyncio.sleep(ALONE)
        if self.talks or control.busy():
            return  # al terminar esa orden se vuelve a contar
        if await where() == before:
            await asyncio.to_thread(power.close_session)
        power.opened = False

    async def _reply(self, who: str, request: dict, writer) -> None:
        if who != wire.PAIR:
            power.from_phone.set(True)
            self._awake()
        try:
            if request.get("do") == "chat" and who != wire.PAIR:
                there = True
                async for event in self._chat(who, request):
                    if there:
                        try:
                            await wire.put(writer, event)
                        except (OSError, TimeoutError):
                            there = False  # el teléfono se fue: la orden se termina igual y queda en el historial
                self.tell({"event": "changed"})
                return
            answer = {"ok": await self._answer(who, request)}
        except Friendly as e:
            answer = {"error": e.message, "code": e.code}
        except (KeyError, TypeError, ValueError):
            answer = {"error": "Tu ordenador no entendió la petición. Comprueba que los dos tienen la misma versión de Asistentec.", "code": "version"}
        await wire.put(writer, answer)

    # --- Lo que puede pedir un teléfono ---

    async def _answer(self, who: str, r: dict):
        if who == wire.PAIR:
            return await self._join(str(r["name"]))
        if who not in self.keys:
            raise Friendly("Este teléfono ya no está unido a tu ordenador.", "unknown", 403)
        match r["do"]:
            case "hello":
                db.run("UPDATE devices SET seen = ? WHERE id = ?", db.now(), who)
                s, job = db.settings(), control.status()
                if r.get("wakes") and who not in s["taught"] and power.readiness() == "on":
                    db.save_settings({"taught": [*s["taught"], who]})
                return {"pc": socket.gethostname(), "assistant": s["assistant_name"], "character": s["character"], "ai": bool(providers.resolve("chat")),
                        "screen": s["screen_control"] and screen.available() and bool(providers.resolve("vision")),
                        "job": job if job and job["state"] not in OVER else None, **await asyncio.to_thread(power.for_phone),
                        "locked": await asyncio.to_thread(power.locked), "opens": s["unlock"] and power.can_open(), "rests": power.can_open()}
            case "rest":
                await self.rest()
                return None
            case "open":
                await asyncio.to_thread(power.open_session)
                return None
            case "approve":
                card = str(r["id"])
                if self.cards.pop(card, None) != who:
                    raise Friendly("Esa petición ya caducó. Vuelve a pedirla.", "expired", 410)
                done = await tools.approve(card)
                self.tell({"event": "control" if done["result"] and done["label"] == tools.TOOLS["control_screen"].label else "changed"})
                return done
            case "reject":
                if self.cards.pop(str(r["id"]), None) == who:
                    tools.reject(str(r["id"]))
                return None
            case "control":
                job = control.status()
                return job and {**job, "frame": control.frame, "view": control.view if r.get("frame") != control.frame else ""}
            case "answer":
                # Solo vale para la pregunta que la persona estaba viendo.
                if control.job and r["question"] == control.job.question and r["detail"] == control.job.detail:
                    control.answer(r["yes"] is True, str(r.get("text", "")))
                return None
            case "stop":
                control.stop()
                return None
            case "halt":
                if self.talks.get(r["conversation"]) == who:
                    agent.stop(r["conversation"])
                return None
            case "bye":
                self._hush(who)
                await asyncio.to_thread(self.forget, who)
                self.tell({"event": "changed"})
                return None
        raise ValueError(r["do"])

    async def _join(self, name: str) -> dict:
        if not self._current():
            raise Friendly("Ese código ya se usó o caducó. Pide otro en el ordenador.", "code")
        self.pairing = None  # vale para un solo teléfono
        ident, key = secrets.token_hex(8), secrets.token_bytes(32)
        name = " ".join(name.split())[:40] or "Teléfono"
        await asyncio.to_thread(vault.put, f"device:{ident}", key.hex())
        db.run("INSERT INTO devices (id, name, created, seen) VALUES (?, ?, ?, ?)", ident, name, db.now(), db.now())
        self.keys[ident] = key
        self.tell({"event": "joined", "name": name})
        return {"id": ident, "key": key.hex(), "machine": self.machine, "pc": socket.gethostname(), **await asyncio.to_thread(power.for_phone)}

    async def _chat(self, who: str, r: dict) -> AsyncIterator[dict]:
        text, conversation = r.get("text"), r.get("conversation")
        if who not in self.keys or not isinstance(text, str) or not text.strip() or len(text) > 20_000:
            yield {"type": "error", "message": "Tu ordenador no entendió la orden.", "code": "error"}
            return
        try:
            images = [await asyncio.to_thread(_capture)] if r.get("look") is True else []
        except Friendly as e:
            yield {"type": "error", "message": e.message, "code": e.code}
            return
        talk, more = conversation if type(conversation) is int else None, True
        if self._locking:
            self._locking.cancel()
            self._locking = None
        try:
            while more:
                more = False
                async for event in self._events(agent.run(talk, text, images, away=True), who):
                    if event["type"] == "start":
                        talk = event["conversation"]
                        self.talks[talk] = who
                    if event["type"] == "capture" and db.settings()["trust"]:
                        more = True  # con permiso para todo, se mira la pantalla y se sigue
                        continue
                    yield event
                if more:
                    images = [await asyncio.to_thread(_capture)]
        except Friendly as e:
            yield {"type": "error", "message": e.message, "code": e.code}
        finally:
            self.talks.pop(talk, None)
            if power.opened and not self.talks:
                self._locking = asyncio.create_task(self._lock_later())

    async def _events(self, events: AsyncIterator[dict], who: str) -> AsyncIterator[dict]:
        """Lo que pasa en el encargo, contado para quien está en el teléfono."""
        async for event in events:
            self._awake()
            if event["type"] == "confirm":
                card = event["card"]
                self.cards[card["id"]] = who
                event = {**event, "card": {**card, "hint": card["hint"].replace(tools.HOW_TO_STOP, "Verás aquí lo que hago y podrás pararme cuando quieras.")}}
            yield event


link = Link()
