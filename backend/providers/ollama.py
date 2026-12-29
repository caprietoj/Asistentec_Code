"""Ollama: modelos abiertos en este ordenador (o en otro de tu red)."""
import json

from ..errors import Friendly
from . import register
from .base import CHAT, EMBED, VISION, Message, Provider, ToolCall
from .http import is_loopback, request, stream_lines


def to_wire(m: Message) -> dict:
    out: dict = {"role": m.role, "content": m.text}
    if m.images:
        out["images"] = m.images
    if m.tool_calls:
        out["tool_calls"] = [{"function": {"name": c.name, "arguments": c.args}} for c in m.tool_calls]
    if m.role == "tool":
        out["tool_name"] = m.name
    return out


@register("ollama")
class Ollama(Provider):
    title = "Ollama"
    capabilities = (CHAT, VISION, EMBED)
    defaults = {CHAT: "qwen3:4b", VISION: "qwen2.5vl:3b", EMBED: "nomic-embed-text"}

    @property
    def url(self) -> str:
        return (self.config.get("base_url") or "http://127.0.0.1:11434").rstrip("/")

    @property
    def is_local(self):
        return is_loopback(self.url)

    async def models(self):
        r = await request(self.label, "GET", f"{self.url}/api/tags")
        return sorted(m["name"] for m in r.json().get("models", []))

    async def chat(self, messages, tools, model):
        body: dict = {"model": model, "messages": [to_wire(m) for m in messages], "stream": True}
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t.name, "description": t.description, "parameters": t.parameters}} for t in tools]
        count = 0
        try:
            async for line in stream_lines(self.label, f"{self.url}/api/chat", {}, body):
                event = json.loads(line)
                if event.get("error"):
                    raise Friendly(f"{self.label}: {event['error']}", "provider", 502)
                message = event.get("message") or {}
                if message.get("content"):
                    yield message["content"]
                for call in message.get("tool_calls") or []:
                    fn = call["function"]
                    yield ToolCall(f"call_{count}", fn["name"], fn.get("arguments") or {})
                    count += 1
        except Friendly as e:
            if tools and "support tools" in e.message:
                async for chunk in self.chat(messages, [], model):
                    yield chunk
                return
            raise

    async def embed(self, texts, model):
        r = await request(self.label, "POST", f"{self.url}/api/embed", json={"model": model, "input": texts})
        return r.json()["embeddings"]
