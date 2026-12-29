"""Las plataformas que se conectan con una suscripción: qué hay instalado, si hay sesión y cómo iniciarla."""
import asyncio
import json
import os
import subprocess
from dataclasses import dataclass

from .. import config, db, providers
from ..errors import Friendly
from ..providers.base import Message
from ..providers.subscription import environment, find

# Modelos rápidos que además ven imágenes, por orden de preferencia.
PREFERRED = ("kimi-k3.2-flash", "glm-5.3-flash", "kimi-k3")


@dataclass
class Way:
    """Una forma de entrar en una plataforma: qué programa hace falta y cómo abre su inicio de sesión."""
    type: str
    program: str
    login: list[str]
    source: str = ""  # la parte de OpenCode que corresponde a esta plataforma


PLATFORMS: dict[str, tuple[str, str, list[Way]]] = {
    "opencode-go": ("OpenCode Go", "https://opencode.ai/docs/", [
        Way("opencode", "opencode", ["auth", "login", "opencode", "--method", "device"], "opencode-go")]),
    "chatgpt": ("ChatGPT", "https://developers.openai.com/codex/cli", [
        Way("codex", "codex", ["login"]),
        Way("opencode", "opencode", ["auth", "login", "openai", "--method", "chatgpt-browser"], "openai")]),
    "claude": ("Claude", "https://code.claude.com/docs/en/setup", [Way("claude", "claude", ["auth", "login"])]),
    "grok": ("Grok", "https://docs.x.ai/build/overview", [Way("grok", "grok", ["login", "--oauth"])]),
    "copilot": ("GitHub Copilot", "https://opencode.ai/docs/", [
        Way("opencode", "opencode", ["auth", "login", "github-copilot", "--method", "device"], "github-copilot")]),
}

TERMINALS = (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"), ("xfce4-terminal", "-x"), ("xterm", "-e"))
# La ventana espera al terminar para que se pueda leer si algo salió mal.
WAIT = '"$@"; printf "\\nYa puedes cerrar esta ventana y volver a la app. "; read -r _'


def _platform(ident: str) -> tuple[str, str, list[Way]]:
    if ident not in PLATFORMS:
        raise Friendly("Esa plataforma no existe.", "missing", 404)
    return PLATFORMS[ident]


def _way(ways: list[Way]) -> Way | None:
    return next((w for w in ways if find(w.program)), None)


def _connected(ident: str) -> str:
    for row in db.rows("SELECT id, config FROM providers ORDER BY id"):
        if json.loads(row["config"]).get("platform") == ident:
            return str(row["id"])
    return ""


def _provider(ident: str, name: str, way: Way):
    return providers.TYPES[way.type]("", name, {"platform": ident, **({"source": way.source} if way.source else {})})


def _online() -> None:
    if db.settings()["offline"]:
        raise Friendly("El modo sin internet está activado. Desactívalo para usar tus suscripciones.", "offline", 409)


async def status(ident: str) -> dict:
    name, install, ways = _platform(ident)
    way, connected = _way(ways), _connected(ident)
    if connected:
        state = "connected"
    elif not way:
        state = "missing"
    elif db.settings()["offline"]:
        state = "offline"
    else:
        state = "ready" if await _provider(ident, name, way).signed_in() else "signed_out"
    return {"id": ident, "name": name, "state": state, "provider": connected, "install": install,
            "through": "OpenCode" if way and way.type == "opencode" and ident != "opencode-go" else ""}


async def everything() -> list[dict]:
    if config.PLATFORM == "android":
        return []  # esos programas solo existen para ordenador
    # Anthropic no permite que una app repartida a otras personas ofrezca entrar con la cuenta de Claude:
    # en la versión para compartir solo aparece si ya estaba conectada.
    offered = [i for i in PLATFORMS if not (i == "claude" and config.PUBLIC and not _connected(i))]
    return list(await asyncio.gather(*(status(i) for i in offered)))


def login(ident: str) -> None:
    """Abre el inicio de sesión del propio programa en su ventana. Asistentec no ve la contraseña ni la sesión."""
    _online()
    name, _, ways = _platform(ident)
    way = _way(ways)
    if not way:
        raise Friendly(f"Antes hay que instalar el programa de {name}.", "no_program", 409)
    if os.name == "nt":
        subprocess.Popen(["cmd", "/k", find(way.program), *way.login], env=environment(), creationflags=0x10)  # en su propia ventana
        return
    terminal = next(((t, flag) for t, flag in TERMINALS if find(t)), None)
    if not terminal:
        raise Friendly(f"No encuentro una ventana de terminal. Abre una y escribe: {way.program} {' '.join(way.login)}", "no_terminal", 409)
    subprocess.Popen([find(terminal[0]), terminal[1], "sh", "-c", WAIT, "sh", find(way.program), *way.login],
                     env=environment(), start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def connect(ident: str) -> str:
    """Hace una pregunta mínima de verdad y solo guarda la conexión si contesta."""
    _online()
    if already := _connected(ident):
        return already
    name, _, ways = _platform(ident)
    way = _way(ways)
    if not way:
        raise Friendly(f"Antes hay que instalar el programa de {name}.", "no_program", 409)
    p = _provider(ident, name, way)
    model = p.model("chat")
    if not model:
        found = await p.models()
        if not found:
            raise Friendly(f"Tu cuenta no muestra ningún modelo de {name}. Inicia sesión y comprueba que la suscripción esté activa.", "sign_in", 409)
        model = next((m for want in PREFERRED for m in found if m == p.prefix + want), found[0])
        p.config["models"] = {"chat": model, "vision": model}
    async for _ in p.chat([Message("user", "Responde solo con la palabra: listo")], [], model):
        pass
    # Mientras contestaba pudo pulsarse dos veces.
    return _connected(ident) or str(db.run("INSERT INTO providers (type, label, config) VALUES (?, ?, ?)", way.type, name, json.dumps(p.config)))
