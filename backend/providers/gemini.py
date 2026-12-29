"""Google Gemini, por su API REST."""
import base64
import io
import re
import wave

from ..errors import Friendly
from . import register
from .base import CHAT, EMBED, TRANSCRIBE, TTS, VISION, Audio, Message, Provider, ToolCall
from .http import request, stream_sse

LANGUAGES = {"es": "español", "en": "inglés", "hi": "hindi"}


def to_wire(messages: list[Message]) -> tuple[str, list[dict]]:
    system, contents = [], []
    for m in messages:
        if m.role == "system":
            system.append(m.text)
            continue
        if m.role == "tool":
            role, parts = "user", [{"functionResponse": {"name": m.name, "response": {"result": m.text}}}]
        else:
            role = "model" if m.role == "assistant" else "user"
            parts = [{"text": m.text}] if m.text else []
            parts += [{"inlineData": {"mimeType": "image/jpeg", "data": i}} for i in m.images]
            parts += [{"functionCall": {"name": c.name, "args": c.args}, **c.extra} for c in m.tool_calls]
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"] += parts
        else:
            contents.append({"role": role, "parts": parts})
    return "\n\n".join(system), contents


@register("gemini")
class Gemini(Provider):
    title = "Google Gemini"
    capabilities = (CHAT, VISION, TRANSCRIBE, TTS, EMBED)
    defaults = {CHAT: "gemini-flash-latest", VISION: "gemini-flash-latest", TRANSCRIBE: "gemini-flash-latest",
                TTS: "gemini-2.5-flash-preview-tts", EMBED: "gemini-embedding-001"}
    voices = {v: f"{v}, {how}" for v, how in (("Puck", "animada"), ("Leda", "juvenil"), ("Aoede", "ligera"), ("Zephyr", "luminosa"), ("Kore", "firme"),
              ("Sulafat", "cálida"), ("Achird", "amable"), ("Fenrir", "enérgica"), ("Orus", "firme"), ("Charon", "informativa"))}
    grid = 1000
    cast = {"dino": "Puck", "robot": "Orus", "fox": "Fenrir", "panda": "Charon", "penguin": "Leda"}

    @property
    def url(self) -> str:
        return (self.config.get("base_url") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")

    @property
    def headers(self) -> dict:
        return {"x-goog-api-key": self.key}

    async def models(self):
        r = await request(self.label, "GET", f"{self.url}/models?pageSize=200", headers=self.headers)
        return sorted(m["name"].removeprefix("models/") for m in r.json().get("models", []))

    async def chat(self, messages, tools, model):
        system, contents = to_wire(messages)
        body: dict = {"contents": contents}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t.name, "description": t.description, "parameters": t.parameters} for t in tools]}]
        count = 0
        async for event in stream_sse(self.label, f"{self.url}/models/{model}:streamGenerateContent?alt=sse",
                                      self.headers, body):
            for candidate in event.get("candidates", []):
                for part in candidate.get("content", {}).get("parts", []):
                    if part.get("text") and not part.get("thought"):
                        yield part["text"]
                    if "functionCall" in part:
                        call = part["functionCall"]
                        # La firma hay que devolverla intacta en la siguiente petición.
                        extra = {k: part[k] for k in ("thoughtSignature",) if k in part}
                        yield ToolCall(f"call_{count}", call["name"], call.get("args") or {}, extra)
                        count += 1

    async def _generate(self, model: str, body: dict) -> list[dict]:
        r = await request(self.label, "POST", f"{self.url}/models/{model}:generateContent",
                          headers=self.headers, json=body)
        candidates = r.json().get("candidates") or [{}]
        return candidates[0].get("content", {}).get("parts", [])

    async def transcribe(self, wav, language, model, hint=""):
        ask = "Transcribe el audio palabra por palabra. Devuelve solo la transcripción, o nada si no hay voz."
        if language:
            ask += f" El idioma es {LANGUAGES.get(language, language)}."
        if hint:
            ask += f" Puede aparecer el nombre «{hint}»."
        parts = await self._generate(model, {"contents": [{"role": "user", "parts": [
            {"text": ask}, {"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav).decode()}}]}]})
        return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()

    async def speak(self, text, language, model, voice=""):
        parts = await self._generate(model, {
            "contents": [{"role": "user", "parts": [{"text": text[:4000]}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {
                "prebuiltVoiceConfig": {"voiceName": voice or "Puck"}}}}})
        for p in parts:
            if "inlineData" in p:
                rate = re.search(r"rate=(\d+)", p["inlineData"].get("mimeType", ""))
                out = io.BytesIO()
                with wave.open(out, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(int(rate.group(1)) if rate else 24000)
                    w.writeframes(base64.b64decode(p["inlineData"]["data"]))
                return Audio(out.getvalue(), "audio/wav")
        raise Friendly("Gemini no devolvió audio.", "provider", 502)

    async def embed(self, texts, model):
        r = await request(self.label, "POST", f"{self.url}/models/{model}:batchEmbedContents", headers=self.headers,
                          json={"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": t}]}}
                                             for t in texts]})
        return [e["values"] for e in r.json()["embeddings"]]
