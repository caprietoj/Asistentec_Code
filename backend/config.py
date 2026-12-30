"""Rutas y ajustes. Todo lo de la persona vive en una sola carpeta de su usuario."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

APP = "asistentec"
VERSION = "1.4.2"
BEFORE = "marlo"  # el primer nombre del programa: quien ya tenía datos los conserva donde están
PLATFORM = "android" if hasattr(sys, "getandroidapilevel") else "windows" if os.name == "nt" else "linux"
PUBLIC = bool(os.environ.get("ASISTENTEC_PUBLIC"))  # la versión empaquetada para compartir


def _data_dir() -> Path:
    if custom := os.environ.get("ASISTENTEC_DATA_DIR"):
        return Path(custom)
    if PLATFORM == "windows":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    old = not (base / APP / f"{APP}.db").exists() and (base / BEFORE / f"{BEFORE}.db").exists()
    return base / (BEFORE if old else APP)


def has(module: str) -> bool:
    """¿Viene esta biblioteca? No todas existen en todos los sistemas."""
    return importlib.util.find_spec(module) is not None


DATA_DIR = _data_dir()
# Con qué nombre se guardaron la base de datos y las claves del llavero.
STORE = BEFORE if (DATA_DIR / f"{BEFORE}.db").exists() else APP
MODELS_DIR = DATA_DIR / "models"
BACKUPS_DIR = DATA_DIR / "backups"

DEFAULTS = {
    "assistant_name": "Asistentec",
    "person_name": "",
    "theme": "noche",            # noche | dia | volcan | grafito
    "character": "robot",        # robot | dino | fox | panda | penguin
    "voices": {},                # voz elegida en cada proveedor; sin elección, la del personaje
    "language": "es",            # idioma de las respuestas: es | en | hi
    "speak_replies": True,
    "keep_listening": False,     # seguir escuchando tras cada respuesta
    "wake_word": False,          # escuchar siempre a la espera del nombre
    "offline": False,            # modo sin internet: bloquea cualquier proveedor remoto
    "screen_control": True,      # puede manejar ratón y teclado; pide permiso para cada tarea, salvo con trust
    "trust": False,              # hace las acciones delicadas sin preguntar cada vez
    "unlock": False,             # abre la sesión bloqueada cuando lo necesita una orden del teléfono
    "run_in_background": False,
    "remote": False,             # recibir órdenes de los teléfonos unidos (solo en el ordenador)
    "taught": [],                # teléfonos unidos que ya saben encender este ordenador
    "near": {},                  # última dirección de cada teléfono unido
    "machine": "",               # con qué nombre lo buscan ellos en la red; se crea la primera vez
    "folders": [],               # carpetas que el asistente puede leer y editar
    "routes": {},                # {"chat": {"provider": "...", "model": "..."}, ...}
    "watch_emails": [],          # direcciones vigiladas por si aparecen en filtraciones
    "onboarded": False,
}


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)
    MODELS_DIR.mkdir(exist_ok=True)
    BACKUPS_DIR.mkdir(exist_ok=True)


def _named(base: Path) -> Path:
    old = base / "Marlo"
    return old if old.is_dir() and not (base / "Asistentec").exists() else base / "Asistentec"


def default_folder() -> Path:
    """Carpeta de trabajo inicial: Documentos/Asistentec (se crea al guardar algo en ella)."""
    custom = os.environ.get("ASISTENTEC_FILES_DIR")
    if custom:
        return Path(custom)
    if PLATFORM == "windows":
        return _named(Path.home() / "Documents")
    try:
        out = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=3)
        base = Path(out.stdout.strip() or Path.home())
    except (OSError, subprocess.SubprocessError):
        base = Path.home()
    return _named(base)
