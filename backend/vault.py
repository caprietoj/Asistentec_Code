"""Claves y contraseñas: en el llavero del sistema; si no hay, en un archivo solo legible por la persona."""
import json
import os
import threading

from . import config

SERVICE = config.STORE
_backend: str | None = None
_lock = threading.RLock()
PART = 1000  # el almacén de Windows no admite valores largos: se guardan por trozos


def _file():
    return config.DATA_DIR / "secrets.json"


def backend() -> str:
    global _backend
    if _backend is None:
        _backend = "file"
        if os.environ.get("ASISTENTEC_SECRETS") != "file":
            try:
                import keyring
                if keyring.get_keyring().priority >= 1:
                    _backend = "keyring"
            except Exception:  # sin escritorio o sin llavero: se usa el archivo
                pass
    return _backend


def _read() -> dict:
    try:
        return json.loads(_file().read_text("utf-8"))
    except FileNotFoundError:
        return {}


def _write(data: dict) -> None:
    # Primero aparte y luego en su sitio: un corte a mitad no deja a la persona sin sus claves.
    fresh = _file().with_suffix(".nuevo")
    fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(fresh, _file())


def get(name: str) -> str:
    if backend() == "keyring":
        import keyring
        value = keyring.get_password(SERVICE, name) or ""
        if not value.startswith("\x01"):
            return value
        return "".join(keyring.get_password(SERVICE, f"{name}/{n}") or "" for n in range(int(value[1:])))
    with _lock:
        return _read().get(name, "")


def put(name: str, value: str) -> None:
    if backend() == "keyring":
        import keyring
        parts = [value[i:i + PART] for i in range(0, len(value), PART)]
        if len(parts) < 2:
            keyring.set_password(SERVICE, name, value)
            return
        for n, part in enumerate(parts):
            keyring.set_password(SERVICE, f"{name}/{n}", part)
        keyring.set_password(SERVICE, name, f"\x01{len(parts)}")
        return
    with _lock:
        _write({**_read(), name: value})


def forget(name: str) -> None:
    if backend() == "keyring":
        import keyring
        from keyring.errors import PasswordDeleteError
        held = keyring.get_password(SERVICE, name) or ""
        for each in [name, *(f"{name}/{n}" for n in range(int(held[1:]) if held.startswith("\x01") else 0))]:
            try:
                keyring.delete_password(SERVICE, each)
            except PasswordDeleteError:
                pass
        return
    with _lock:
        _write({k: v for k, v in _read().items() if k != name})
