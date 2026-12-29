"""La interfaz común de todos los proveedores de IA.

Para añadir uno nuevo: crea un archivo en esta carpeta, hereda de Provider, decóralo con
@register("mi_tipo") e implementa solo lo que ofrezca. El resto de la app no cambia.
"""
from __future__ import annotations

from abc import ABC
from collections.abc import AsyncIterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, ClassVar

from ..errors import Friendly

CHAT, VISION, TRANSCRIBE, TTS, EMBED = "chat", "vision", "transcribe", "tts", "embed"
CAPABILITIES = (CHAT, VISION, TRANSCRIBE, TTS, EMBED)


# Cuánto debe pensar la IA antes de contestar. Lo entienden los programas de suscripción; las demás deciden solas.
effort: ContextVar[str] = ContextVar("effort", default="low")
# De qué conversación es cada petición. Hay plataformas que lo piden para ir más rápido.
talk: ContextVar[str] = ContextVar("talk", default="")


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict  # JSON Schema


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict
    extra: dict = field(default_factory=dict)  # datos opacos que el proveedor pide devolver


@dataclass
class Message:
    role: str  # system | user | assistant | tool
    text: str = ""
    images: list[str] = field(default_factory=list)  # JPEG en base64, sin cabecera
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str = ""
    name: str = ""


@dataclass
class Audio:
    data: bytes
    mime: str


Chunk = str | ToolCall


class Provider(ABC):
    type: ClassVar[str] = ""
    title: ClassVar[str] = ""
    capabilities: tuple[str, ...] = ()
    defaults: ClassVar[dict[str, str]] = {}  # modelo sugerido por capacidad
    voices: ClassVar[dict[str, str]] = {}  # voces que se pueden elegir y cómo se presentan
    grid: ClassVar[int] = 0  # si señala puntos en una cuadrícula propia (0 a grid) en vez de en píxeles
    cast: ClassVar[dict[str, str]] = {}  # la voz que le va a cada personaje

    def __init__(self, id: str, label: str, config: dict[str, Any], key: str = ""):
        self.id, self.label, self.config, self.key = id, label, config, key

    @property
    def is_local(self) -> bool:
        """True si los datos no salen de este ordenador."""
        return False

    def model(self, capability: str, chosen: str = "") -> str:
        return chosen or self.config.get("models", {}).get(capability) or self.defaults.get(capability, "")

    def voice(self, character: str, chosen: str = "") -> str:
        return next((v for v in (chosen, self.config.get("voice"), self.cast.get(character)) if v), next(iter(self.voices), ""))

    def _missing(self, what: str) -> Friendly:
        return Friendly(f"{self.label} no ofrece {what}.", "unsupported")

    async def models(self) -> list[str]:
        return []

    async def chat(self, messages: list[Message], tools: list[ToolSpec], model: str) -> AsyncIterator[Chunk]:
        """Va entregando texto y, si el modelo lo pide, llamadas a herramientas. Las imágenes van en Message."""
        raise self._missing("conversación")
        yield  # convierte el método en generador

    async def transcribe(self, wav: bytes, language: str, model: str, hint: str = "") -> str:
        raise self._missing("transcripción")

    async def speak(self, text: str, language: str, model: str, voice: str = "") -> Audio:
        raise self._missing("voz")

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        raise self._missing("búsqueda por significado")
