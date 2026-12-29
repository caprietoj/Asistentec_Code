"""Abrir aplicaciones, manejar ventanas y escribir texto. Aquí está la parte de Linux; Windows y Android cambian lo suyo al final."""
import configparser
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from .. import config
from ..errors import Friendly
from . import screen
from .when import fold


def capabilities() -> dict:
    if config.PLATFORM != "linux":
        able = config.PLATFORM == "windows"
        return {"platform": config.PLATFORM, "session": config.PLATFORM.capitalize(), "windows": able, "typing": able, "x11": able}
    x11 = os.environ.get("XDG_SESSION_TYPE", "x11") != "wayland"
    return {"platform": "linux", "session": "X11" if x11 else "Wayland", "windows": x11 and bool(shutil.which("wmctrl")),
            "typing": screen.available(), "x11": x11}


def _folders() -> list[Path]:
    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    dirs = [home, *map(Path, system.split(":")), Path("/var/lib/snapd/desktop"),
            Path("/var/lib/flatpak/exports/share"), home / "flatpak/exports/share"]
    return [d / "applications" for d in dict.fromkeys(dirs)]


def apps() -> list[dict]:
    found: dict[str, dict] = {}
    for folder in _folders():
        for file in sorted(folder.glob("*.desktop")) if folder.is_dir() else ():
            if file.name in found:
                continue
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            parser.optionxform = str
            try:
                parser.read(file, "utf-8")
                entry = parser["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError, OSError):
                continue
            if entry.get("NoDisplay") == "true" or entry.get("Type", "Application") != "Application" or "Exec" not in entry:
                continue
            found[file.name] = {"id": file.stem, "name": entry.get("Name[es]") or entry.get("Name", file.stem),
                                "names": [v for k, v in entry.items() if k.startswith(("Name", "GenericName"))],
                                "exec": entry["Exec"], "terminal": entry.get("Terminal") == "true"}
    return sorted(found.values(), key=lambda a: a["name"].lower())


def match(name: str) -> dict:
    wanted = fold(name).strip()
    best, score = None, 0
    for app in apps():
        for label in [*app["names"], app["id"]]:
            low = fold(label)
            s = 3 if low == wanted else 2 if low.startswith(wanted) else 1 if re.search(rf"\b{re.escape(wanted)}\b", low) else 0
            if s > score:
                best, score = app, s
    if not wanted or not best:
        raise Friendly(f"No encuentro ninguna aplicación llamada «{name}».", "missing", 404)
    return best


def clean_env() -> dict:
    """El entorno para otros programas, sin lo que es solo de Asistentec."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ASISTENTEC_", "ELECTRON_", "PYTHON", "APPIMAGE"))}
    if bundle := env.pop("APPDIR", ""):
        # Dentro de un AppImage las rutas apuntan a sus piezas: los demás programas no deben heredarlas.
        for k, v in list(env.items()):
            if bundle in v:
                env[k] = ":".join(p for p in v.split(":") if bundle not in p)
                if not env[k].strip(":"):
                    del env[k]
    return env


def _launch(command: list[str]) -> None:
    try:
        subprocess.Popen(command, start_new_session=True, env=clean_env(), cwd=Path.home(), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        raise Friendly("No se pudo abrir.", "launch", 500) from e


def _start(app: dict) -> None:
    command = [a for a in shlex.split(app["exec"]) if not re.fullmatch(r"%[a-zA-Z]|@@u?", a)]
    if app["terminal"]:
        command = ["x-terminal-emulator", "-e", *command]
    _launch(command)


def _browse(url: str) -> None:
    _launch(["xdg-open", url])


def open_app(name: str) -> str:
    app = match(name)
    _start(app)
    return app["name"]


def open_url(url: str) -> str:
    if not re.match(r"https?://[^\s]+$", url):
        raise Friendly("Solo puedo abrir direcciones web.", "url")
    _browse(url)
    return url


def _need(tool: str) -> None:
    caps = capabilities()
    if not caps["x11"]:
        raise Friendly("Tu escritorio usa Wayland, que no permite a una app controlar otras ventanas.", "wayland", 409)
    if not shutil.which(tool):
        raise Friendly(f"Para esto hace falta instalar el programa «{tool}» desde tu tienda de software.", "tool", 409)


def _run(*command: str) -> str:
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired as e:
        raise Friendly("El escritorio no respondió a tiempo.", "timeout", 504) from e
    if r.returncode:
        raise Friendly("El escritorio no permitió esa acción.", "desktop", 500)
    return r.stdout


def windows() -> list[dict]:
    _need("wmctrl")
    out = []
    for line in _run("wmctrl", "-lx").splitlines():
        parts = line.split(None, 4)
        # El fondo del escritorio también cuenta como ventana, pero no tiene sentido manejarlo.
        if len(parts) == 5 and parts[1] != "-1" and "desktop" not in parts[2].lower():
            out.append({"id": parts[0], "title": parts[4]})
    return out


def window(name: str) -> dict:
    wanted = fold(name).strip()
    for w in windows():
        if wanted and (wanted in fold(w["title"]) or wanted == w["id"]):
            return w
    raise Friendly(f"No hay ninguna ventana abierta que se llame «{name}».", "missing", 404)


def _activate(ident: str) -> None:
    _run("wmctrl", "-i", "-a", ident)


def _shut(ident: str) -> None:
    _run("wmctrl", "-i", "-c", ident)


def focus(name: str) -> str:
    w = window(name)
    _activate(w["id"])
    return w["title"]


def close(name: str) -> str:
    w = window(name)
    _shut(w["id"])
    return w["title"]


def type_text(text: str, target: str) -> str:
    """Escribe en una ventana concreta, nunca «donde caiga»."""
    desk = screen.desk()
    try:
        title = focus(target)
        time.sleep(0.3)
        if fold(title) != fold(desk.active()["title"]):
            raise Friendly("Esa ventana no se puso delante, así que no he escrito nada.", "desktop", 409)
        desk.write(text[:2000])
    finally:
        desk.close()
    return title


if config.PLATFORM == "windows":
    from .windows_desk import activate as _activate, apps, launch as _browse, shut as _shut, windows  # noqa: F811

    def _start(app: dict) -> None:  # noqa: F811
        _browse(app["exec"])
elif config.PLATFORM == "android":
    from .android_desk import apps, launch as _browse  # noqa: F811

    def _start(app: dict) -> None:  # noqa: F811
        _browse(app["exec"])
