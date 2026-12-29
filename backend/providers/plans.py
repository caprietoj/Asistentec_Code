"""Suscripciones que se usan iniciando sesión dentro de Asistentec, sin instalar nada: OpenCode Go y ChatGPT.

Las dos plataformas admiten que otra app se presente con su propio nombre y que la persona le dé permiso en el navegador.
Lo que entregan es un permiso que caduca y se renueva solo. Se guarda donde las claves y no sale de este aparato.
"""
import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator

import httpx

from .. import config, vault
from ..errors import Friendly
from . import register
from .base import CHAT, VISION, Message, Provider, ToolCall, ToolSpec, effort, talk
from .http import client, explain, request, stream_sse
from .openai_compat import OpenAIBase

AGENT = f"{config.APP}/{config.VERSION}"
_locks: dict[str, asyncio.Lock] = {}  # un permiso solo se puede renovar una vez: nunca dos a la vez


def host() -> str:
    """Un número al azar que distingue a este aparato. No dice nada de la persona."""
    if not (known := vault.get("host")):
        known = str(uuid.uuid4())
        vault.put("host", known)
    return known


def pack(answer: dict, **more) -> dict:
    """Lo que hay que guardar de una respuesta de inicio de sesión."""
    if not (isinstance(answer.get("access_token"), str) and isinstance(answer.get("refresh_token"), str)):
        raise Friendly("La respuesta del inicio de sesión llegó incompleta. Vuelve a intentarlo.", "sign_in", 502)
    return {**more, "access": answer["access_token"], "refresh": answer["refresh_token"], "expires": time.time() + float(answer.get("expires_in") or 3600)}


class Plan(Provider):
    capabilities = (CHAT, VISION)

    async def renew(self, held: dict) -> httpx.Response:
        raise NotImplementedError

    async def revoke(self, held: dict) -> None:
        raise NotImplementedError

    def held(self) -> dict:
        try:
            return json.loads((vault.get(f"provider:{self.id}") if self.id else "") or self.key or "{}")
        except ValueError:
            return {}

    def _again(self) -> Friendly:
        return Friendly(f"{self.label} pide que vuelvas a iniciar sesión. Hazlo en la pantalla IA.", "sign_in", 409)

    async def token(self, refused: str = "") -> str:
        """Un permiso que sirva ahora. Con refused, el que acaban de rechazar: hay que cambiarlo."""
        async with _locks.setdefault(self.id, asyncio.Lock()):
            held = self.held()
            if not held.get("refresh"):
                raise self._again()
            if held["access"] != refused and held["expires"] - time.time() > 120:
                return held["access"]
            r = await self.renew(held)
            if r.status_code in (400, 401, 403):
                raise self._again()
            if r.status_code >= 300:
                raise explain(self.label, r.status_code, r.text)
            fresh = pack({"refresh_token": held["refresh"], **r.json()}, **{k: v for k, v in held.items() if k not in ("access", "refresh", "expires")})
            self.key = json.dumps(fresh)
            if self.id:
                vault.put(f"provider:{self.id}", self.key)
            return fresh["access"]

    async def sign_out(self) -> None:
        """Cierra la sesión también en la plataforma. Si no hay conexión, el permiso caduca solo."""
        held = self.held()
        if held.get("refresh"):
            try:
                await asyncio.wait_for(self.revoke(held), 6)
            except (Friendly, TimeoutError):
                pass

    async def chat(self, messages, tools, model):
        token = await self.token()
        for last in (False, True):
            began = False
            try:
                async for chunk in self.ask(messages, tools, model, token):
                    began = True
                    yield chunk
                return
            except Friendly as e:
                if e.code != "auth" or began:
                    raise
                if last:
                    raise self.refused(e) from None
                token = await self.token(refused=token)

    def ask(self, messages: list[Message], tools: list[ToolSpec], model: str, token: str) -> AsyncIterator[str | ToolCall]:
        raise NotImplementedError

    def refused(self, e: Friendly) -> Friendly:
        return self._again()


@register("opencode-go")
class OpenCodeGo(Plan, OpenAIBase):
    title = "OpenCode Go"
    console = "https://opencode.ai/console"
    base_url = "https://opencode.ai/inference/go/openai/v1"
    catalogue = "https://opencode.ai/inference/go/v1/models"
    # Rápidos y capaces de ver imágenes, por orden de preferencia.
    preferred = ("kimi-k3.2-flash", "glm-5.3-flash", "deepseek-v4.1-flash", "kimi-k3")
    url = property(lambda self: self.base_url)

    @property
    def headers(self):
        return self._headers

    async def ask(self, messages, tools, model, token):
        self._headers = {"Authorization": f"Bearer {token}", "User-Agent": AGENT,
                         "x-opencode-session": f"ses_{uuid.uuid5(uuid.UUID(host()), talk.get()).hex}"}
        if org := self.held().get("org"):
            self._headers["x-org-id"] = org
        async for chunk in OpenAIBase.chat(self, messages, tools, model):
            yield chunk

    def refused(self, e):
        return Friendly(f"{self.label} no aceptó la petición. Comprueba que el espacio que elegiste al entrar tiene un plan Go activo. {e.detail}".strip(), "sign_in", 409)

    async def _catalogue(self) -> list[dict]:
        r = await request(self.label, "GET", self.catalogue, headers={"User-Agent": AGENT})
        return [m for m in r.json().get("data", []) if m.get("type", "chat") == "chat"]

    async def models(self):
        return [m["id"] for m in await self._catalogue()]

    async def pick(self) -> dict[str, str]:
        """El modelo para conversar y el que ve imágenes."""
        sees = [m["id"] for m in await self._catalogue() if any(str(k).startswith("image") for k in (m.get("modalities") or {}).get("input", []))]
        best = next((m for m in self.preferred if m in sees), sees[0] if sees else "")
        return {"chat": best, "vision": best} if best else {}

    async def _post(self, path: str, body: dict) -> httpx.Response:
        async with client(self.label) as c:
            return await c.post(self.console + path, json={"client_id": config.APP, **body}, headers={"User-Agent": AGENT})

    async def renew(self, held):
        return await self._post("/auth/device/token", {"grant_type": "refresh_token", "refresh_token": held["refresh"]})

    async def revoke(self, held):
        async with client(self.label) as c:
            await c.post(self.console + "/auth/oauth/revoke", data={"token": held["refresh"], "token_type_hint": "refresh_token", "client_id": config.APP})

    embed = Provider.embed
    transcribe = Provider.transcribe
    speak = Provider.speak


@register("chatgpt")
class ChatGPT(Plan):
    """El plan de ChatGPT de la persona, por la vía que OpenAI ofrece a otras apps («Sign in with ChatGPT»)."""
    title = "ChatGPT"
    auth = "https://auth.openai.com/api/accounts"
    api = "https://api.openai.com/v1"
    resource = "https://api.openai.com/v1"
    space = "asistentec"  # esta vía exige agrupar las acciones bajo un nombre

    async def renew(self, held):
        async with client(self.label) as c:
            return await c.post(self.auth + "/oauth/token", data={
                "grant_type": "refresh_token", "refresh_token": held["refresh"], "client_id": held["client"], "resource": self.resource})

    async def revoke(self, held):
        async with client(self.label) as c:
            await c.post(self.auth + "/oauth/revoke", data={"token": held["refresh"], "token_type_hint": "refresh_token", "client_id": held["client"]})

    def _wire(self, messages: list[Message]) -> tuple[str, list[dict]]:
        out = []
        for m in messages:
            if m.role == "tool":
                out.append({"type": "function_call_output", "call_id": m.tool_call_id, "output": m.text})
            elif m.role != "system":
                kind = "output_text" if m.role == "assistant" else "input_text"
                parts = [{"type": kind, "text": m.text}] if m.text else []
                parts += [{"type": "input_image", "image_url": f"data:image/jpeg;base64,{i}"} for i in m.images]
                if parts:
                    out.append({"type": "message", "role": m.role, "content": parts})
                out += [{"type": "function_call", "call_id": c.id, "name": c.name, "namespace": self.space,
                         "arguments": json.dumps(c.args, ensure_ascii=False)} for c in m.tool_calls]
        return "\n\n".join(m.text for m in messages if m.role == "system"), out

    async def ask(self, messages, tools, model, token):
        system, sent = self._wire(messages)
        body: dict = {"model": model, "input": sent, "store": False, "stream": True, "reasoning": {"effort": effort.get()}}
        if system:
            body["instructions"] = system
        if tools:
            body["tools"] = [{"type": "namespace", "name": self.space, "description": "Lo que Asistentec puede hacer en este aparato.", "tools": [
                {"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters, "strict": False} for t in tools]}]
        ended = False
        async for event in stream_sse(self.label, f"{self.api}/responses", {"Authorization": f"Bearer {token}", "User-Agent": AGENT}, body):
            kind = event.get("type")
            if kind == "response.output_text.delta":
                yield event.get("delta", "")
            elif kind == "response.output_item.done" and event["item"].get("type") == "function_call":
                item = event["item"]
                try:
                    args = json.loads(item.get("arguments") or "{}")
                except ValueError:
                    args = {}
                yield ToolCall(item["call_id"], item["name"], args if isinstance(args, dict) else {})
            elif kind in ("response.completed", "response.incomplete"):
                ended = True
            elif kind in ("response.failed", "error"):
                error = (event.get("response") or event).get("error") or event
                raise self.explained(str(error.get("code") or ""), str(error.get("message") or ""))
        if not ended:
            raise Friendly(f"Se cortó la conexión con {self.label}.", "offline", 502)

    def explained(self, code: str, detail: str) -> Friendly:
        if "limit" in code:
            return Friendly("Has llegado al límite de uso de tu plan de ChatGPT, o al que le pusiste a esta app. Míralo en Ajustes, Uso, dentro de ChatGPT.", "limit", 429)
        if "not_eligible" in code:
            return Friendly("Tu cuenta de ChatGPT no permite usar el plan desde otras apps. Usa otra IA.", "sign_in", 409)
        return Friendly(f"{self.label} no pudo contestar. {detail}".strip(), "provider", 502)

    def refused(self, e):
        return self.explained("not_eligible", "") if "not_eligible" in e.detail else self._again()

    async def _catalogue(self) -> list[str]:
        r = await request(self.label, "GET", f"{self.api}/models", headers={"Authorization": f"Bearer {await self.token()}", "User-Agent": AGENT})
        return [m["slug"] for m in r.json().get("models", []) if m.get("visibility") == "list"]

    async def models(self):
        return await self._catalogue()

    async def pick(self):
        found = await self._catalogue()
        return {"chat": found[0], "vision": found[0]} if found else {}
