"""Registro de proveedores y reparto: qué IA atiende cada capacidad."""
import importlib
import json
import pkgutil

from .. import db, vault
from ..errors import Friendly
from .base import CAPABILITIES, TTS, Provider

TYPES: dict[str, type[Provider]] = {}

NAMES = {"chat": "conversar", "vision": "ver imágenes", "transcribe": "escuchar", "tts": "hablar",
         "embed": "buscar por significado"}


def register(type_name: str):
    def wrap(cls):
        cls.type = type_name
        TYPES[type_name] = cls
        return cls
    return wrap


def load_all() -> None:
    """Importa cada archivo de esta carpeta; con eso basta para que un proveedor nuevo aparezca."""
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")


def build(row: dict) -> Provider:
    return TYPES[row["type"]](str(row["id"]), row["label"], json.loads(row["config"]),
                              vault.get(f"provider:{row['id']}"))


def included() -> Provider:
    return TYPES["local"]("local", TYPES["local"].title, {})


def all_providers() -> list[Provider]:
    return [included()] + [build(r) for r in db.rows("SELECT * FROM providers ORDER BY id") if r["type"] in TYPES]


def get(provider_id: str) -> Provider:
    if provider_id == "local":
        return included()
    row = db.row("SELECT * FROM providers WHERE id = ?", provider_id)
    if not row:
        raise Friendly("Ese proveedor ya no existe.", "missing", 404)
    return build(row)


def usable(p: Provider, capability: str, offline: bool, language: str = "") -> bool:
    if capability not in p.capabilities or (offline and not p.is_local):
        return False
    if p.type == "local":
        return p.ready(capability, language if capability == TTS else "")
    return True


def resolve(capability: str, language: str = "") -> tuple[Provider, str] | None:
    """El proveedor elegido para esa capacidad; si no hay elección, el primero que pueda."""
    s = db.settings()
    route = s["routes"].get(capability) or {}
    if route.get("provider") == "none":
        return None
    candidates = all_providers()
    chosen = next((p for p in candidates if p.id == str(route.get("provider"))), None)
    if chosen and usable(chosen, capability, s["offline"], language):
        return chosen, chosen.model(capability, route.get("model", ""))
    if capability in ("chat", "vision", "embed"):
        # Las IA añadidas a mano suelen ser más capaces que el modelo pequeño incluido.
        candidates = candidates[1:] + candidates[:1]
    for p in candidates:
        if usable(p, capability, s["offline"], language) and p.model(capability):
            return p, p.model(capability)
    return None


def need(capability: str, language: str = "") -> tuple[Provider, str]:
    found = resolve(capability, language)
    if not found:
        raise Friendly(f"No hay ninguna IA preparada para {NAMES[capability]}.", f"no_{capability}", 409)
    return found


__all__ = ["CAPABILITIES", "NAMES", "TYPES", "all_providers", "build", "get", "included", "load_all", "need",
           "register", "resolve", "usable"]
