"""OpenAI y cualquier servicio que hable su mismo idioma (llama.cpp, LM Studio, Groq, OpenRouter...)."""
import json

from ..errors import Friendly
from . import register
from .base import CHAT, EMBED, TRANSCRIBE, TTS, VISION, Audio, Message, Provider, ToolCall
from .http import is_loopback, request, stream_sse


def to_wire(messages: list[Message]) -> list[dict]:
    out = []
    for m in messages:
        if m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.text})
        elif m.images:
            parts = [{"type": "text", "text": m.text}]
            parts += [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{i}"}} for i in m.images]
            out.append({"role": m.role, "content": parts})
        else:
            item: dict = {"role": m.role, "content": m.text}
            if m.tool_calls:
                item["tool_calls"] = [
                    {"id": c.id, "type": "function",
                     "function": {"name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}, **c.extra}
                    for c in m.tool_calls]
            out.append(item)
    return out


class OpenAIBase(Provider):
    base_url = ""

    @property
    def url(self) -> str:
        return (self.config.get("base_url") or self.base_url).rstrip("/")

    @property
    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    async def models(self) -> list[str]:
        r = await request(self.label, "GET", f"{self.url}/models", headers=self.headers)
        return sorted(m["id"] for m in r.json().get("data", []))

    async def chat(self, messages, tools, model):
        body: dict = {"model": model, "messages": to_wire(messages), "stream": True}
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t.name, "description": t.description, "parameters": t.parameters}} for t in tools]
        pending: dict[int, dict] = {}
        try:
            async for event in stream_sse(self.label, f"{self.url}/chat/completions", self.headers, body):
                for choice in event.get("choices", []):
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        yield delta["content"]
                    for part in delta.get("tool_calls") or []:
                        slot = pending.setdefault(part.get("index", 0), {"id": "", "name": "", "args": "", "extra": {}})
                        slot["id"] = part.get("id") or slot["id"]
                        fn = part.get("function") or {}
                        slot["name"] += fn.get("name") or ""
                        slot["args"] += fn.get("arguments") or ""
                        if part.get("extra_content"):
                            slot["extra"]["extra_content"] = part["extra_content"]
        except Friendly as e:
            # Hay modelos sin herramientas: se repite como conversación normal.
            if tools and "tool" in e.message.lower() and e.code == "provider":
                async for chunk in self.chat(messages, [], model):
                    yield chunk
                return
            raise
        for i, slot in sorted(pending.items()):
            try:
                args = json.loads(slot["args"] or "{}")
            except ValueError:
                args = {}
            yield ToolCall(slot["id"] or f"call_{i}", slot["name"], args, slot["extra"])

    async def transcribe(self, wav, language, model, hint=""):
        data = {"model": model, "response_format": "json"}
        if language:
            data["language"] = language
        if hint:
            data["prompt"] = hint
        r = await request(self.label, "POST", f"{self.url}/audio/transcriptions", headers=self.headers,
                          data=data, files={"file": ("voz.wav", wav, "audio/wav")})
        return r.json().get("text", "").strip()

    async def speak(self, text, language, model, voice=""):
        r = await request(self.label, "POST", f"{self.url}/audio/speech", headers=self.headers,
                          json={"model": model, "voice": voice or self.config.get("voice") or "alloy",
                                "input": text[:4000], "response_format": "mp3"})
        return Audio(r.content, "audio/mpeg")

    async def embed(self, texts, model):
        r = await request(self.label, "POST", f"{self.url}/embeddings", headers=self.headers,
                          json={"model": model, "input": texts})
        return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]


@register("openai")
class OpenAI(OpenAIBase):
    title = "OpenAI (ChatGPT)"
    base_url = "https://api.openai.com/v1"
    capabilities = (CHAT, VISION, TRANSCRIBE, TTS, EMBED)
    defaults = {CHAT: "gpt-5-mini", VISION: "gpt-5-mini", TRANSCRIBE: "gpt-4o-mini-transcribe",
                TTS: "gpt-4o-mini-tts", EMBED: "text-embedding-3-small"}
    voices = {v: v.capitalize() for v in ("coral", "nova", "shimmer", "sage", "ash", "ballad", "echo", "fable", "onyx", "verse", "alloy")}
    cast = {"dino": "coral", "robot": "echo", "fox": "ash", "panda": "onyx", "penguin": "nova"}


@register("compatible")
class Compatible(OpenAIBase):
    """Cualquier dirección compatible con OpenAI. Las capacidades se marcan al configurarla."""
    title = "Otro servicio compatible"
    capabilities = (CHAT, VISION, TRANSCRIBE, TTS, EMBED)

    def __init__(self, id, label, config, key=""):
        super().__init__(id, label, config, key)
        self.capabilities = tuple(config.get("capabilities") or (CHAT,))

    @property
    def is_local(self):
        return is_loopback(self.url)
