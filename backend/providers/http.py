"""Peticiones HTTP comunes, con errores que se entienden."""
import ipaddress
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlparse

import httpx

from ..errors import Friendly

TIMEOUT = httpx.Timeout(180, connect=10)


def is_loopback(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def explain(label: str, status: int, body: str) -> Friendly:
    try:
        data = json.loads(body)
        data = data[0] if isinstance(data, list) else data
        error = data.get("error", data)
        detail = error.get("message", "") if isinstance(error, dict) else str(error)
        if not detail and isinstance(data, dict):
            detail = str(data.get("detail") or data.get("message") or "")
    except (ValueError, AttributeError, IndexError):
        error, detail = "", body[:200]
    if status in (401, 403):
        e = Friendly(f"{label} rechazó la clave. Revísala en Proveedores de IA. {detail}".strip(), "auth")
    elif status in (402, 429):
        e = Friendly(f"{label} dice que se alcanzó el límite de uso o falta saldo. {detail}".strip(), "limit")
    elif status == 404:
        e = Friendly(f"{label} no encuentra ese modelo. Elige otro en Proveedores de IA. {detail}".strip(), "model")
    else:
        e = Friendly(f"{label} respondió con un error ({status}). {detail}".strip(), "provider", 502)
    code = error.get("code") or error.get("type") if isinstance(error, dict) else ""
    e.detail = " ".join(str(x) for x in (code, detail) if x)
    return e


@asynccontextmanager
async def client(label: str):
    # Sin redirecciones: así una clave nunca se reenvía a otra dirección.
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as c:
            yield c
    except (httpx.InvalidURL, httpx.UnsupportedProtocol) as e:
        raise Friendly(f"La dirección de {label} no es válida. Debe empezar por http:// o https://.", "url") from e
    except httpx.ConnectError as e:
        raise Friendly(f"No se pudo conectar con {label}. ¿Está encendido y hay conexión?", "offline", 502) from e
    except httpx.TimeoutException as e:
        raise Friendly(f"{label} tardó demasiado en responder.", "timeout", 504) from e
    except httpx.HTTPError as e:
        raise Friendly(f"Se cortó la conexión con {label}.", "offline", 502) from e


async def request(label: str, method: str, url: str, **kwargs) -> httpx.Response:
    async with client(label) as c:
        r = await c.request(method, url, **kwargs)
    if r.status_code >= 300:
        raise explain(label, r.status_code, r.text)
    return r


async def stream_lines(label: str, url: str, headers: dict, body: dict) -> AsyncIterator[str]:
    async with client(label) as c:
        async with c.stream("POST", url, headers=headers, json=body) as r:
            if r.status_code >= 300:
                raise explain(label, r.status_code, (await r.aread()).decode("utf-8", "replace"))
            async for line in r.aiter_lines():
                if line.strip():
                    yield line


async def stream_sse(label: str, url: str, headers: dict, body: dict) -> AsyncIterator[dict]:
    async for line in stream_lines(label, url, headers, body):
        if line.startswith("data:"):
            data = line[5:].strip()
            if data == "[DONE]":
                return
            yield json.loads(data)
