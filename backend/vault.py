"""Claves y contraseñas: en el llavero del sistema; si no hay, en un archivo solo legible por la persona."""
import json
import os

from . import config

SERVICE = config.STORE
_backend: str | None = None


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
    fd = os.open(_file(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)


def get(name: str) -> str:
    if backend() == "keyring":
        import keyring
        return keyring.get_password(SERVICE, name) or ""
    return _read().get(name, "")


def put(name: str, value: str) -> None:
    if backend() == "keyring":
        import keyring
        keyring.set_password(SERVICE, name, value)
        return
    _write({**_read(), name: value})


def forget(name: str) -> None:
    if backend() == "keyring":
        import keyring
        from keyring.errors import PasswordDeleteError
        try:
            keyring.delete_password(SERVICE, name)
        except PasswordDeleteError:
            pass
        return
    _write({k: v for k, v in _read().items() if k != name})
