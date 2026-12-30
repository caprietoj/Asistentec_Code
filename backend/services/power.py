"""Encender el ordenador desde el teléfono y abrir su sesión cuando un encargo la necesita.

Un ordenador apagado no puede hacer nada por sí mismo: despierta la tarjeta de red, que sigue atenta a una señal con su
número (Wake on LAN). El ordenador prepara aquí su tarjeta y le da el número al teléfono, que es quien manda la señal.

La sesión solo se abre por una orden de un teléfono unido, si la persona lo encendió, y con la vía propia del sistema:
Asistentec no conoce ni guarda su contraseña.
"""
import base64
import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import time
from contextvars import ContextVar
from pathlib import Path

from .. import config, db
from ..errors import Friendly
from .desktop import clean_env

NET = Path("/sys/class/net")
FIRMWARE = Path("/sys/class/firmware-attributes")
WOL = "802-3-ethernet.wake-on-lan"
SETTLE = 4  # segundos para que el sistema aplique un cambio

from_phone: ContextVar[bool] = ContextVar("from_phone", default=False)  # lo pide un teléfono unido
opened = False  # la sesión la abrió Asistentec: al terminar se vuelve a cerrar


def _run(*command: str, patience: float = 15) -> str | None:
    """Lo que contesta un programa del sistema, o None si no se pudo."""
    flags = {"creationflags": 0x08000000} if config.PLATFORM == "windows" else {}
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=patience, env={**clean_env(), "LC_ALL": "C"}, stdin=subprocess.DEVNULL, **flags)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _until(check, patience: float = 0) -> bool:
    end = time.monotonic() + (patience or SETTLE)
    while not check():
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    return True


# --- La tarjeta de red ---

def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _linux_cards() -> list[dict]:
    found = []
    for path in sorted(NET.glob("*")):
        if not (path / "device").exists() or _read(path / "type") != "1":
            continue
        cable = not (path / "wireless").exists() and not (path / "phy80211").exists()
        found.append({"name": path.name, "mac": _read(path / "address"), "cable": cable, "up": _read(path / "carrier") == "1",
                      "wake": {"enabled": "on", "disabled": "off"}.get(_read(path / "device/power/wakeup"), "")})
    return found


# 1, 8, 9 y 10 son wifi, móvil y Bluetooth.
_CABLES = "Get-NetAdapter -Physical | Where-Object { $_.NdisPhysicalMedium -notin 1,8,9,10 }"
_ASK = ("$ErrorActionPreference='SilentlyContinue'; ConvertTo-Json -Compress -InputObject @(Get-NetAdapter -Physical | ForEach-Object { "
        "$p = Get-NetAdapterPowerManagement -Name $_.Name; [pscustomobject]@{ mac=$_.MacAddress; cable=($_.NdisPhysicalMedium -notin 1,8,9,10); "
        "up=(\"$($_.Status)\" -eq 'Up'); wake=\"$($p.WakeOnMagicPacket)\" } })")


def _powershell(script: str, patience: float = 30) -> str | None:
    return _run("powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode(), patience=patience)


def _windows_cards() -> list[dict]:
    try:
        raw = json.loads(_powershell(_ASK) or "[]")
    except ValueError:
        return []
    return [{"name": "", "mac": str(c.get("mac") or "").replace("-", ":").lower(), "cable": bool(c.get("cable")), "up": bool(c.get("up")),
             "wake": {"enabled": "on", "disabled": "off"}.get(str(c.get("wake")).lower(), "")} for c in (raw if isinstance(raw, list) else [raw])]


_known: list[dict] | None = None


def cards(fresh: bool = False) -> list[dict]:
    """Las tarjetas de red de este ordenador, primero las que están en uso. En Windows preguntar tarda, así que se recuerda."""
    global _known
    if config.PLATFORM == "android":
        return []
    if _known is None or fresh or config.PLATFORM == "linux":
        got = _windows_cards() if config.PLATFORM == "windows" else _linux_cards()
        _known = sorted((c for c in got if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", c["mac"]) and c["mac"] != "00:00:00:00:00:00"),
                        key=lambda c: (not c["cable"], not c["up"]))
    return _known


def readiness(fresh: bool = False) -> str:
    """on: se puede encender desde el teléfono | off: falta prepararlo | wifi: no va por cable | none: la tarjeta no sabe."""
    used = [c for c in cards(fresh) if c["cable"] and c["up"]]
    if not used:
        return "wifi"
    return "on" if any(c["wake"] == "on" for c in used) else "off" if any(c["wake"] == "off" for c in used) else "none"


def for_phone() -> dict:
    """Lo que necesita un teléfono unido para encenderlo."""
    return {"cards": [c["mac"] for c in cards()][:4], "wakes": readiness() == "on"}


def bios() -> str:
    """Si la BIOS ofrece encenderlo por la red estando apagado: yes | no | vacío si no se puede saber."""
    names = [re.sub(r"[^a-z]", "", a.name.lower()) for a in FIRMWARE.glob("*/attributes/*")] if config.PLATFORM == "linux" else []
    return "" if len(names) < 10 else "yes" if any(re.search(r"wakeon(w?lan|network)|remotewake|pmeevent", n) for n in names) else "no"


def prepare(on: bool) -> str:
    """Pide al sistema que la tarjeta escuche la señal también dormida. El ajuste queda guardado en el sistema."""
    before = readiness(fresh=True)
    if before in ("wifi", "none"):
        raise Friendly("Este ordenador no está conectado por cable a la red." if before == "wifi" else "La tarjeta de red de este ordenador no sabe despertarlo.", "wake", 409)
    if (before == "on") != on:
        (_windows_prepare if config.PLATFORM == "windows" else _linux_prepare)(on)
    now = readiness(fresh=True)
    if (now == "on") != on:
        raise Friendly("El sistema no aplicó el cambio. Reinicia el ordenador y vuelve a probar.", "wake", 500)
    return now


def _linux_prepare(on: bool) -> None:
    if not shutil.which("nmcli"):
        raise Friendly("Tu sistema no usa NetworkManager, así que esto se activa en su configuración de red (Wake on LAN).", "wake", 409)
    goal = "on" if on else "off"
    for card in [c for c in cards() if c["cable"] and c["up"] and c["wake"] not in ("", goal)]:
        done = lambda name=card["name"]: any(c["name"] == name and c["wake"] == goal for c in cards())  # noqa: E731
        profile = _run("nmcli", "-g", "GENERAL.CON-UUID", "device", "show", card["name"])
        if not profile or _run("nmcli", "connection", "modify", "uuid", profile, WOL, "magic" if on else "0") is None:
            raise Friendly("El sistema no me dejó cambiar la conexión de red. Puede hacer falta una cuenta de administrador.", "wake", 403)
        # Primero sin cortar la red; si a esta tarjeta no le basta, reconectando un momento.
        _run("nmcli", "device", "reapply", card["name"])
        if not _until(done):
            _run("nmcli", "connection", "up", "uuid", profile, patience=40)
            _until(done)


def _windows_prepare(on: bool) -> None:
    word, power = ("Enabled", "deviceenablewake") if on else ("Disabled", "devicedisablewake")
    inner = f"{_CABLES} | ForEach-Object {{ Set-NetAdapterPowerManagement -Name $_.Name -WakeOnMagicPacket {word}; powercfg /{power} $_.InterfaceDescription }}"
    code = base64.b64encode(inner.encode("utf-16-le")).decode()
    # Cambiarlo necesita permiso de administrador: lo pide el propio Windows con su ventana.
    if _powershell(f"$ErrorActionPreference='Stop'; Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile','-EncodedCommand','{code}'", 180) is None:
        raise Friendly("Windows no dio el permiso, así que no he cambiado nada.", "wake", 403)
    _until(lambda: (readiness(fresh=True) == "on") == on)


def signal(macs: list[str], places: list[str]) -> None:
    """La señal de encendido, por todos los caminos: a toda la red y a donde estuvo la última vez."""
    packets = [b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16 for mac in macs]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for place in dict.fromkeys(["255.255.255.255", *places]):
            for port in (9, 7):
                for packet in packets:
                    with contextlib.suppress(OSError):
                        s.sendto(packet, (place, port))


# --- La sesión ---

_graphical = ""


def _session() -> str:
    """El número de la sesión de la persona. Si la app no lo heredó al abrirse, lo sabe el sistema."""
    global _graphical
    if known := os.environ.get("XDG_SESSION_ID") or _graphical:
        return known
    if config.PLATFORM == "linux" and "ASISTENTEC_SECRETS" not in os.environ:  # las pruebas no miran la sesión de verdad
        _graphical = _run("loginctl", "show-user", str(os.getuid()), "-p", "Display", "--value") or ""
    return _graphical


def can_open() -> bool:
    return config.PLATFORM == "linux" and bool(_session()) and bool(shutil.which("loginctl"))


def locked() -> bool:
    if config.PLATFORM == "windows":
        import ctypes
        user32 = ctypes.WinDLL("user32")
        user32.OpenInputDesktop.restype = ctypes.c_void_p
        desk = user32.OpenInputDesktop(0, False, 0x0100)
        if desk:
            user32.CloseDesktop(ctypes.c_void_p(desk))
        return not desk  # con la sesión bloqueada manda el escritorio de Windows, que no deja entrar a nadie
    return can_open() and _run("loginctl", "show-session", _session(), "-p", "LockedHint", "--value") == "yes"


def open_session() -> None:
    """La vía del sistema para abrir una sesión ya iniciada, la misma que usa al volver de su pantalla de entrada."""
    global opened
    opened = False  # abierta a propósito, abierta se queda; need_session dice lo contrario
    if not can_open():
        raise Friendly("Este ordenador está encendido, pero Windows no deja que ninguna app abra la sesión. Hazlo tú una vez, o quita en Windows la contraseña al volver de la suspensión."
                       if config.PLATFORM == "windows" else "No sé abrir la sesión en este escritorio.", "locked", 409)
    if not db.settings()["unlock"]:
        raise Friendly("Tu ordenador está encendido, pero con la sesión bloqueada. Para que pueda abrirla, enciende en el ordenador «Abrir la sesión para mis órdenes», en la sección Teléfono.", "locked", 409)
    if locked():
        _run("loginctl", "unlock-session", _session())
        if not _until(lambda: not locked()):
            raise Friendly("El escritorio no quiso abrir la sesión.", "locked", 500)
        time.sleep(0.6)  # que termine de apartarse la pantalla de bloqueo
    if shutil.which("xset"):
        _run("xset", "dpms", "force", "on")


def need_session() -> None:
    """Antes de usar la pantalla. A quien está delante no se le abre nada: que ponga su contraseña."""
    global opened
    if not locked():
        return
    if not from_phone.get():
        raise Friendly("La sesión está bloqueada. Ábrela y vuelve a pedírmelo.", "locked", 409)
    open_session()
    opened = True


def show_session() -> None:
    """Para lo que se puede hacer con la sesión bloqueada, pero no se vería: si la persona lo permitió, se abre."""
    if from_phone.get() and can_open() and db.settings()["unlock"]:
        need_session()


def rest() -> None:
    """Como suspenderse, pero atento al teléfono: sesión bloqueada y pantalla apagada."""
    global opened
    if not can_open():
        raise Friendly("No sé hacerlo en este escritorio.", "rest", 409)
    opened = False
    _run("loginctl", "lock-session", _session())
    if not _until(locked):
        raise Friendly("El escritorio no quiso bloquear la sesión.", "rest", 500)
    if shutil.which("xset"):
        time.sleep(1.5)  # el bloqueo enciende la pantalla al aparecer
        _run("xset", "dpms", "force", "off")


def close_session() -> None:
    """Vuelve a bloquear lo que se abrió para una orden."""
    global opened
    if opened:
        opened = False
        _run("loginctl", "lock-session", _session())
