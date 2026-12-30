"""Motor básico: órdenes frecuentes sin ninguna IA ni conexión. Entiende español, inglés y algo de hindi."""
import re
from datetime import datetime

from . import config, tools
from .services import power
from .services.when import fold, parse

DAYS = {"es": "lunes martes miércoles jueves viernes sábado domingo".split(),
        "en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
        "hi": "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार".split()}
MONTHS = {"es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(),
          "en": "January February March April May June July August September October November December".split(),
          "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()}

SAY = {
    "time": {"es": "Son las {0}.", "en": "It's {0}.", "hi": "अभी {0} बजे हैं।"},
    "date": {"es": "Hoy es {0}.", "en": "Today is {0}.", "hi": "आज {0} है।"},
    "note": {"es": "Guardé la nota «{0}».", "en": "I saved the note “{0}”.", "hi": "नोट सहेज लिया: “{0}”।"},
    "task": {"es": "Añadí la tarea «{0}».", "en": "I added the task “{0}”.", "hi": "काम जोड़ दिया: “{0}”।"},
    "remind": {"es": "Te recordaré «{0}» {1}.", "en": "I'll remind you: “{0}”, {1}.", "hi": "मैं याद दिलाऊँगा: “{0}”, {1}।"},
    "none": {"es": "No tienes tareas pendientes.", "en": "You have no pending tasks.", "hi": "कोई काम बाकी नहीं है।"},
    "list": {"es": "Tienes {0} pendientes: {1}.", "en": "You have {0} pending: {1}.", "hi": "{0} काम बाकी हैं: {1}।"},
    "one": {"es": "Tienes una pendiente: {1}.", "en": "You have one pending: {1}.", "hi": "एक काम बाकी है: {1}।"},
    "done": {"es": "Hecho: «{0}».", "en": "Done: “{0}”.", "hi": "हो गया: “{0}”।"},
    "open": {"es": "Abriendo {0}.", "en": "Opening {0}.", "hi": "{0} खोल रहा हूँ।"},
    "awake": {"es": "Tu ordenador ya está encendido.", "en": "Your computer is on.", "hi": "आपका कंप्यूटर चालू है।"},
    "unlocked": {"es": "Tu ordenador está encendido y con la sesión abierta.", "en": "Your computer is on and unlocked.", "hi": "आपका कंप्यूटर चालू और खुला है।"},
    "shut": {"es": "Tu ordenador está encendido, pero con la sesión bloqueada. Para que pueda abrirla, actívalo en él, en la sección Teléfono.",
             "en": "Your computer is on but locked. To let me unlock it, turn that on there, under Teléfono.", "hi": "आपका कंप्यूटर चालू है, पर लॉक है।"},
    "nonotes": {"es": "No encontré ninguna nota.", "en": "I found no notes.", "hi": "कोई नोट नहीं मिला।"},
    "notes": {"es": "Encontré esto: {0}.", "en": "I found: {0}.", "hi": "यह मिला: {0}।"},
    "nomail": {"es": "No tienes correos sin leer.", "en": "You have no unread mail.", "hi": "कोई नया ईमेल नहीं है।"},
    "mail": {"es": "Tienes {0} sin leer: {1}.", "en": "You have {0} unread: {1}.", "hi": "{0} नए ईमेल: {1}।"},
    "hello": {"es": "Hola, te escucho.", "en": "Hi, I'm listening.", "hi": "नमस्ते, मैं सुन रहा हूँ।"},
    "what": {"es": "¿Qué quieres que apunte?", "en": "What should I write down?", "hi": "क्या लिखूँ?"},
    "help": {
        "es": "Sin una IA conectada entiendo órdenes concretas. Prueba con «recuérdame llamar a Ana mañana a las 10», "
              "«apunta comprar pan», «qué tengo pendiente», «abre Firefox» o «qué hora es». "
              "Para conversar libremente, conecta una IA o descarga el modelo local.",
        "en": "Without an AI connected I understand specific commands. Try “remind me to call Ana tomorrow at 10 am”, "
              "“take a note: buy bread”, “what's pending”, “open Firefox” or “what time is it”. "
              "To chat freely, connect an AI or download the local model.",
        "hi": "बिना AI के मैं कुछ ही आदेश समझता हूँ: “समय क्या है”, “नोट: …”, “मेरे काम”। खुलकर बात करने के लिए AI जोड़ें।"},
}

REMIND = re.compile(r"^(?:por favor\s+)?(?:recuerda\s?me|recordarme|acuerdame|avisame|remind me|ponme un recordatorio|crea un recordatorio)"
                    r"\s*(?:que|de que|de|para|to|about)?\b[\s,:]*")
TASK = re.compile(r"^(?:anade|agrega|crea|nueva|pon|add|new|create)\s+(?:una\s+|la\s+|a\s+)?(?:tarea|task)\s*(?:de|para|to)?\b[\s,:]*")
NOTE = re.compile(r"^(?:(?:toma|crea|anade|guarda|haz|nueva)\s+(?:una\s+)?nota|apunta(?:me)?|anota(?:me)?|nota|take a note|note|write down|नोट)"
                  r"\s*(?:que|de que|de|that)?(?![a-z])[\s,:]*")
DONE = re.compile(r"^(?:completa|marca(?:\s+como\s+hech[oa])?|ya hice|termine|complete|i finished|mark)\s+(?:la\s+tarea\s+|the\s+task\s+)?(?:de\s+)?")
OPEN = re.compile(r"^(?:abre|abreme|abrir|inicia|lanza|open|launch|start)\s+(?:el\s+|la\s+|the\s+)?(?:programa\s+|aplicacion\s+|app\s+)?")
WAKE = re.compile(r"^(?:por favor\s+)?(?:enciende|encender|prende|prender|despierta|activa|turn on|wake(?: up)?|start)\s+(?:el\s+|la\s+|mi\s+|the\s+|my\s+)?(?:pc|ordenador|computador|computadora|equipo|portatil|computer|laptop)\b")
UNLOCK = re.compile(r"^(?:por favor\s+)?(?:desbloquea|desbloquear|unlock|(?:inicia|iniciar|abre|abrir)\s+(?:la\s+)?sesion)\b(?:\s+(?:en|del|de|el|la|mi|the|my|pc|ordenador|computador|computadora|equipo|portatil|sesion|pantalla|computer|laptop|screen|session))*\W*$")
FIND = re.compile(r"^(?:busca|encuentra|find|search)\s+(?:en\s+)?(?:mis\s+|las\s+|my\s+|for\s+)?(?:notas?|notes?)\s*(?:sobre|de|con|about|for)?\s*")
ASK_NOTES = re.compile(r"\b(que notas|mis notas|ultimas notas|my notes|what notes)\b")
ASK_TASKS = re.compile(r"\b(pendientes?|mis tareas|que tareas|tengo que hacer|my tasks|pending|to-?do list|(?:have|need) to do)\b|मेरे काम|काम बाकी")
ASK_TIME = re.compile(r"\b(que hora|dime la hora|what time|the time)\b|समय|कितने बजे")
ASK_DATE = re.compile(r"\b(que dia|que fecha|what day|what date|today's date)\b|तारीख")
ASK_MAIL = re.compile(r"\b(correos?|emails?|mail)\b.*\b(nuevos?|sin leer|tengo|new|unread)\b|\b(tengo|leer?|lee|check|read)\b.*\b(correos?|emails?|mail)\b")
HELLO = re.compile(r"^(hola|buenas|buenos dias|hello|hi|hey|नमस्ते)\b")


def spoken_date(d: datetime, lang: str) -> str:
    day, month = DAYS[lang][d.weekday()], MONTHS[lang][d.month - 1]
    return {"es": f"{day}, {d.day} de {month}", "en": f"{day}, {month} {d.day}", "hi": f"{day}, {d.day} {month}"}[lang]


def spoken_when(iso: str, lang: str) -> str:
    d, now = datetime.fromisoformat(iso), datetime.now()
    days = (d.date() - now.date()).days
    near = {0: {"es": "hoy", "en": "today", "hi": "आज"}, 1: {"es": "mañana", "en": "tomorrow", "hi": "कल"}}
    day = near[days][lang] if days in near else {"es": "el ", "en": "", "hi": ""}[lang] + spoken_date(d, lang)
    joint = {"es": "a la" if d.hour in (1,) else "a las", "en": "at", "hi": ""}[lang]
    return f"{day} {joint} {d.hour}:{d.minute:02d}".replace("  ", " ")


def _tidy(text: str) -> str:
    text = text.strip(" ,.;:¿?¡!")
    return text[:1].upper() + text[1:]


async def answer(text: str, lang: str) -> tuple[str, str | None, bool]:
    """Devuelve (respuesta, acción usada, si entendió la orden)."""
    def say(key, *args):
        return SAY[key][lang].format(*args)

    text = text.strip().lstrip("¿¡ ")
    low = fold(text)

    if (m := REMIND.match(low)) or (t := TASK.match(low)):
        due, repeat, rest = parse(text[(m or t).end():])
        if not rest:
            return say("what"), None, True
        task = await tools.execute("add_task", {"title": _tidy(rest), "due": due.isoformat() if due else "", "repeat": repeat})
        if task["due"]:
            return say("remind", task["title"], spoken_when(task["due"], lang)), "add_task", True
        return say("task", task["title"]), "add_task", True
    phone = config.PLATFORM == "android"
    if (phone or power.from_phone.get()) and (m := UNLOCK.match(low) or WAKE.match(low)):
        if m.re is WAKE and not phone:  # si lo está leyendo, ya se despertó
            return say("awake"), None, True
        tool = "wake_computer" if phone else "unlock_session"
        done = await tools.execute(tool, {})
        if m.re is UNLOCK and done.get("session") == "bloqueada":
            return say("shut"), tool, True
        return say("awake" if m.re is WAKE else "unlocked"), tool, True
    if m := FIND.match(low):
        found = await tools.execute("search_notes", {"query": text[m.end():].strip(" ?.")})
        names = "; ".join(n["title"] for n in found[:5])
        return (say("notes", names) if found else say("nonotes")), "search_notes", True
    if m := NOTE.match(low):
        body = _tidy(text[m.end():])
        if not body:
            return say("what"), None, True
        note = await tools.execute("create_note", {"title": body[:60], "body": body if len(body) > 60 else ""})
        return say("note", note["title"]), "create_note", True
    if ASK_NOTES.search(low):
        found = await tools.execute("search_notes", {})
        return (say("notes", "; ".join(n["title"] for n in found[:5])) if found else say("nonotes")), "search_notes", True
    if ASK_MAIL.search(low):
        found = await tools.execute("list_mail", {"unread_only": True})
        names = "; ".join(f"{x['from'].split('<')[0].strip()}, {x['subject']}" for x in found[:5])
        return (say("mail", len(found), names) if found else say("nomail")), "list_mail", True
    if ASK_TASKS.search(low):
        found = await tools.execute("list_tasks", {})
        names = "; ".join(x["title"] + (f" ({spoken_when(x['due'], lang)})" if x["due"] else "") for x in found[:8])
        return (say("one" if len(found) == 1 else "list", len(found), names) if found else say("none")), "list_tasks", True
    if ASK_TIME.search(low):
        return say("time", f"{datetime.now().hour}:{datetime.now():%M}"), None, True
    if ASK_DATE.search(low):
        return say("date", spoken_date(datetime.now(), lang)), None, True
    if m := DONE.match(low):
        return say("done", (await tools.execute("complete_task", {"title": text[m.end():].strip(" .")}))["done"]), "complete_task", True
    if m := OPEN.match(low):
        return say("open", (await tools.execute("open_app", {"name": text[m.end():].strip(" .")}))["opened"]), "open_app", True
    if HELLO.match(low) and len(low.split()) < 4:
        return say("hello"), None, True
    return say("help"), None, False
