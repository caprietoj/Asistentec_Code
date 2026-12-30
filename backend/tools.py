"""Lo que el asistente puede hacer. Las acciones delicadas no se ejecutan hasta que la persona las aprueba."""
import asyncio
import inspect
import json
import time
import uuid
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass

from . import providers
from .control import control
from .errors import Friendly
from .providers.base import ToolSpec
from .services import desktop, files, mail, organizer, power, safety


@dataclass
class Tool:
    spec: ToolSpec
    run: Callable
    label: str                              # qué se enseña mientras actúa
    confirm: Callable[[dict], dict] | None  # si existe: {title, detail} de la tarjeta de aprobación


TOOLS: dict[str, Tool] = {}
talking: ContextVar[int | None] = ContextVar("talking", default=None)  # la conversación en la que se pidió la acción


def tool(name: str, label: str, description: str, /, confirm=None, required=(), **params):
    def wrap(fn):
        properties = {k: ({"type": "string", "description": v} if isinstance(v, str) else v) for k, v in params.items()}
        spec = ToolSpec(name, description, {"type": "object", "properties": properties, "required": list(required)})
        TOOLS[name] = Tool(spec, fn, label, confirm)
        return fn
    return wrap


@tool("create_note", "Nota guardada", "Guarda una nota.", required=["title"], title="Título breve", body="Contenido")
def _create_note(title, body=""):
    n = organizer.add_note(title, body)
    return {"id": n["id"], "title": n["title"]}


@tool("search_notes", "Notas consultadas", "Busca en las notas de la persona. Sin texto, devuelve las últimas.",
      query="Qué buscar")
async def _search_notes(query=""):
    return [{"title": n["title"], "body": n["body"][:1500], "updated": n["updated"]}
            for n in (await organizer.search_notes(query))[:8]]


@tool("add_task", "Tarea añadida", "Crea una tarea o un recordatorio. Con fecha, avisa a esa hora.", required=["title"],
      title="Qué hay que hacer", due="Fecha y hora local ISO, p. ej. 2026-03-04T10:00. Vacío si no tiene",
      repeat={"type": "string", "enum": ["none", "daily", "weekly", "monthly"], "description": "Repetición"})
def _add_task(title, due="", repeat=""):
    return organizer.add_task(title, due, "" if repeat == "none" else repeat)


@tool("list_tasks", "Tareas consultadas", "Lista las tareas y recordatorios pendientes.")
def _list_tasks():
    return [{k: t[k] for k in ("title", "due", "repeat")} for t in organizer.tasks(pending_only=True)[:40]]


@tool("complete_task", "Tarea completada", "Marca una tarea como hecha.", required=["title"], title="Nombre de la tarea")
def _complete_task(title):
    return {"done": organizer.complete(organizer.find_task(title)["id"])["title"]}


@tool("list_files", "Carpeta consultada", "Muestra el contenido de una carpeta permitida. Sin ruta, las carpetas permitidas.",
      path="Ruta de la carpeta")
def _list_files(path=""):
    return [{k: e[k] for k in ("path", "dir", "size")} for e in files.listing(path)["entries"][:100]]


@tool("find_files", "Archivos buscados", "Busca archivos por nombre en las carpetas permitidas.", required=["query"],
      query="Parte del nombre")
def _find_files(query):
    return files.find(query)


@tool("read_file", "Archivo leído", "Lee un archivo de texto, PDF o DOCX.", required=["path"], path="Ruta del archivo")
def _read_file(path):
    return files.read(path)["text"][:24000]


@tool("write_file", "Archivo guardado", "Crea un archivo o reemplaza todo su contenido (.txt, .md, .csv, .docx...).",
      confirm=lambda a: {"title": f"Guardar el archivo «{a.get('path', '')}»", "detail": a.get("text", "")},
      required=["path", "text"], path="Ruta o nombre; si es solo un nombre va a la carpeta principal", text="Contenido completo")
def _write_file(path, text):
    return files.write(path, text)


@tool("edit_file", "Archivo editado", "Cambia un fragmento de un archivo de texto por otro.",
      confirm=lambda a: {"title": f"Cambiar texto en «{a.get('path', '')}»",
                         "detail": f"Quitar:\n{a.get('find', '')}\n\nPoner:\n{a.get('replace', '')}"},
      required=["path", "find", "replace"], path="Ruta", find="Texto exacto actual", replace="Texto nuevo")
def _edit_file(path, find, replace):
    f = files.read(path)
    if f["kind"] != "text":
        raise Friendly("Solo puedo cambiar fragmentos en archivos de texto.", "type")
    if not find or f["text"].count(find) != 1:
        raise Friendly("Ese fragmento no aparece exactamente una vez en el archivo.", "find")
    return files.write(path, f["text"].replace(find, replace))


@tool("list_mail", "Correo consultado", "Lista los correos recientes de la bandeja de entrada.",
      account="Cuenta (dirección o parte). Vacío: todas", unread_only={"type": "boolean", "description": "Solo sin leer"})
def _list_mail(account="", unread_only=False):
    chosen = [mail.account(account)] if account else mail.accounts() or [mail.account(None)]
    return [{k: m[k] for k in ("uid", "email", "from", "subject", "date", "unread")}
            for a in chosen for m in mail.inbox(a["id"], 15, bool(unread_only))]


@tool("read_mail", "Correo leído", "Lee un correo completo.", required=["account", "uid"],
      account="Dirección de la cuenta", uid="uid que dio list_mail")
def _read_mail(account, uid):
    m = mail.read(account, uid)
    return {k: m[k] for k in ("from", "subject", "date", "attachments")} | {"text": m["text"][:12000]}


@tool("send_mail", "Correo enviado", "Envía un correo.",
      confirm=lambda a: {"title": f"Enviar un correo a {a.get('to', '')}",
                         "detail": f"Desde: {a.get('account') or 'la cuenta principal'}\nAsunto: {a.get('subject', '')}\n\n{a.get('body', '')}"},
      required=["to", "subject", "body"], to="Destinatario", subject="Asunto", body="Texto",
      account="Cuenta desde la que se envía")
def _send_mail(to, subject, body, account=""):
    return mail.send(account, to, subject, body)


@tool("open_app", "Aplicación abierta", "Abre una aplicación instalada.", required=["name"], name="Nombre")
def _open_app(name):
    power.show_session()
    return {"opened": desktop.open_app(name)}


@tool("open_url", "Página abierta", "Abre una página web en el navegador.",
      confirm=lambda a: {"title": "Abrir esta página", "detail": a.get("url", "")}, required=["url"], url="Dirección https")
def _open_url(url):
    power.show_session()
    return {"opened": desktop.open_url(url)}


@tool("list_windows", "Ventanas consultadas", "Lista las ventanas abiertas.")
def _list_windows():
    return [w["title"] for w in desktop.windows()]


@tool("focus_window", "Ventana al frente", "Trae una ventana al frente.", required=["name"], name="Parte del título")
def _focus_window(name):
    power.show_session()
    return {"focused": desktop.focus(name)}


@tool("close_window", "Ventana cerrada", "Cierra una ventana.",
      confirm=lambda a: {"title": f"Cerrar la ventana «{a.get('name', '')}»", "detail": "Podrías perder lo que no esté guardado en ella."},
      required=["name"], name="Parte del título")
def _close_window(name):
    return {"closed": desktop.close(name)}


@tool("type_text", "Texto escrito", "Escribe texto en una ventana abierta.",
      confirm=lambda a: {"title": f"Escribir en la ventana «{a.get('window', '')}»", "detail": a.get("text", "")},
      required=["window", "text"], window="Parte del título de la ventana", text="Texto")
def _type_text(window, text):
    power.need_session()
    return {"typed_in": desktop.type_text(text, window)}


@tool("safety_status", "Seguridad consultada", "Consulta las alertas de seguridad guardadas.")
def _safety_status():
    s = safety.status()
    return {"antivirus_installed": s["antivirus"], "alerts": s["alerts"][:20]}


@tool("unlock_session", "Sesión abierta", "Desbloquea la sesión de este ordenador y enciende su pantalla. Úsala si la persona pide desbloquearlo, abrir o iniciar la sesión.")
def _unlock_session():
    if not power.from_phone.get():
        raise Friendly("Desde aquí la sesión la abre la persona con su contraseña.", "locked", 409)
    power.open_session()
    return {"open": True}


@tool("wake_computer", "Ordenador encendido", "Enciende o despierta el ordenador unido a este teléfono y abre su sesión si la persona lo permitió. Puede tardar un par de minutos.")
async def _wake_computer():
    from . import remote  # remote usa el resto del motor
    said = await remote.wake()
    return {"on": said["pc"], "session": "bloqueada" if said.get("locked") else "abierta"}


@tool("look", "Imagen pedida", "Mira por la cámara o captura la pantalla para responder sobre lo que se ve.",
      required=["source"], source={"type": "string", "enum": ["camera", "screen"], "description": "De dónde"})
def _look(source):
    raise Friendly("La imagen la captura la ventana, no el servidor.")


HOW_TO_STOP = "Para pararme, mueve el ratón o pulsa Ctrl + Alt + P."


def _control_card(a: dict) -> dict:
    found = providers.resolve("vision")
    where = f"enviaré capturas de ella a {found[0].label}" if found and not found[0].is_local else "la miraré sin que salga de tu ordenador"
    return {"title": "¿Me dejas usar tu ratón y tu teclado?",
            "detail": str(a.get("task", "")),
            "hint": f"Miraré tu pantalla y {where}: cierra antes lo que no quieras que se vea. "
                    + HOW_TO_STOP}


@tool("control_screen", "Pantalla manejada",
      "Haz una tarea usando el ratón y el teclado de la persona en sus programas y páginas web: ves la pantalla, pulsas, escribes y navegas "
      "tú, paso a paso. Úsala siempre que pidan hacer algo dentro de un programa o una web que las demás acciones no puedan hacer; ella sola "
      "abre lo que necesite y mira la pantalla, así que no pidas antes open_app ni look. Dale de una vez todo lo que haya que hacer en la pantalla, en orden: cada llamada pide un permiso nuevo. Para solo abrir un programa usa open_app.", confirm=_control_card, required=["task"],
      task="La tarea completa: qué hay que conseguir, los pasos en orden y todos los datos que ha dado la persona")
async def _control_screen(task):
    return await control.start(task, talking.get())


# El dato que mejor cuenta qué se hizo, para las acciones que no pasaron por una tarjeta.
_ABOUT = {"write_file": "path", "edit_file": "path", "send_mail": "to", "open_url": "url", "close_window": "name", "type_text": "window"}


def did(name: str, args: dict) -> str:
    about = str(args.get(_ABOUT.get(name, ""), ""))[:120]
    return f"{TOOLS[name].label}: {about}" if about else TOOLS[name].label


def check(name: str, args: dict) -> dict:
    """Los datos que valen para la acción. Protesta si falta alguno, antes de molestar a la persona."""
    t = TOOLS.get(name)
    if not t:
        raise Friendly(f"No existe la acción «{name}».", "missing")
    known = {k: v for k, v in args.items() if k in t.spec.parameters["properties"] and v is not None}
    for k in t.spec.parameters["required"]:
        if k not in known:
            raise Friendly(f"Falta el dato «{k}».", "args")
    return known


async def execute(name: str, args: dict):
    known, t = check(name, args), TOOLS[name]
    if inspect.iscoroutinefunction(t.run):
        return await t.run(**known)
    return await asyncio.to_thread(t.run, **known)


# --- Aprobaciones pendientes ---

_pending: dict[str, tuple[float, str, dict, int | None]] = {}
LIFETIME = 3600
_expected: dict[str, asyncio.Future] = {}  # encargos parados a la espera de cada permiso


def expect(ident: str) -> asyncio.Future:
    """Se cumple cuando la persona contesta: («ok», resultado) o («no», motivo)."""
    waiter = _expected[ident] = asyncio.get_running_loop().create_future()
    waiter.add_done_callback(lambda _: _expected.pop(ident, None))  # también si se cansó de esperar
    return waiter


def _settle(waiter: asyncio.Future | None, verdict: str, value) -> None:
    if waiter:  # la respuesta puede llegar desde otro hilo
        waiter.get_loop().call_soon_threadsafe(lambda: waiter.done() or waiter.set_result((verdict, value)))


def ask(name: str, args: dict, conversation: int | None = None) -> dict:
    """Guarda la acción tal cual se enseña, para ejecutar exactamente eso y nada más."""
    ident = uuid.uuid4().hex
    _pending[ident] = (time.time(), name, json.loads(json.dumps(args)), conversation)
    card = TOOLS[name].confirm(args)
    return {"id": ident, "tool": name, "title": str(card["title"]), "detail": str(card["detail"]), "hint": card.get("hint", "")}


async def approve(ident: str) -> dict:
    created, name, args, conversation = _pending.pop(ident, (0, "", {}, None))
    if time.time() - created > LIFETIME:
        raise Friendly("Esa petición ya caducó. Vuelve a pedirla.", "expired", 410)
    waiter = _expected.pop(ident, None)
    waiter = None if waiter and waiter.done() else waiter
    talking.set(None if waiter else conversation)  # si el encargo sigue, es él quien lo cuenta en el historial
    try:
        result = await execute(name, args)
    except Exception as e:
        _settle(waiter, "no", f"ERROR: {e.message if isinstance(e, Friendly) else 'no se pudo hacer.'}")
        raise
    _settle(waiter, "ok", result)
    return {"label": TOOLS[name].label, "result": result}


def reject(ident: str) -> None:
    _pending.pop(ident, None)
    _settle(_expected.pop(ident, None), "no", "La persona no lo permitió. No lo pidas otra vez; sigue con lo demás si tiene sentido.")
