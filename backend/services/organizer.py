"""Notas, tareas, recordatorios y reuniones."""
import calendar
import hashlib
import json
import math
import re
from datetime import datetime, timedelta

from .. import db, providers
from ..errors import Friendly
from .when import fold

# --- Notas ---


def add_note(title: str, body: str = "") -> dict:
    title = title.strip() or body.strip().split("\n")[0][:60] or "Nota sin título"
    new = db.run("INSERT INTO notes (title, body, created, updated) VALUES (?, ?, ?, ?)", title, body, db.now(), db.now())
    return db.row("SELECT * FROM notes WHERE id = ?", new)


def notes(query: str = "") -> list[dict]:
    everything = db.rows("SELECT * FROM notes ORDER BY updated DESC, id DESC")
    words = fold(query).split()
    return [n for n in everything if all(w in fold(n["title"] + " " + n["body"]) for w in words)]


async def search_notes(query: str) -> list[dict]:
    """Por palabras y, si hay una IA que lo permita, también por significado."""
    exact = notes(query)
    found = providers.resolve("embed")
    everything = notes()
    if not found or not everything or not query.strip():
        return exact
    provider, model = found
    try:
        vectors = await _vectors(provider, model, [f"{n['title']}\n{n['body']}"[:6000] for n in everything] + [query])
    except Friendly:
        return exact
    target = vectors.pop()
    ranked = sorted(zip(everything, vectors), key=lambda p: _cosine(p[1], target), reverse=True)
    seen = {n["id"] for n in exact}
    return exact + [n for n, v in ranked[:8] if n["id"] not in seen and _cosine(v, target) > 0.45]


async def _vectors(provider, model: str, texts: list[str]) -> list[list[float]]:
    tag = f"{provider.type}:{provider.id}:{model}"
    keys = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
    saved = {k: r["vector"] for k in set(keys)
             if (r := db.row("SELECT vector FROM embeddings WHERE hash = ? AND model = ?", k, tag))}
    missing = [(k, t) for k, t in dict(zip(keys, texts)).items() if k not in saved]
    for i in range(0, len(missing), 50):
        part = missing[i:i + 50]
        for (k, _), v in zip(part, await provider.embed([t for _, t in part], model)):
            saved[k] = json.dumps(v)
            db.run("INSERT OR REPLACE INTO embeddings VALUES (?, ?, ?)", k, tag, saved[k])
    return [json.loads(saved[k]) for k in keys]


def _cosine(a: list[float], b: list[float]) -> float:
    size = math.hypot(*a) * math.hypot(*b)
    return sum(x * y for x, y in zip(a, b)) / size if size else 0.0


# --- Tareas y recordatorios ---

REPEATS = {"", "daily", "weekly", "monthly"}


def clean_due(value: str | None) -> str | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value)
    except ValueError as e:
        raise Friendly("Esa fecha no se entiende.", "date") from e
    if d.tzinfo:
        d = d.astimezone().replace(tzinfo=None)
    return d.isoformat(timespec="seconds")


def add_task(title: str, due: str | None = None, repeat: str = "") -> dict:
    if not title.strip():
        raise Friendly("La tarea necesita un nombre.", "title")
    new = db.run("INSERT INTO tasks (title, due, repeat, created) VALUES (?, ?, ?, ?)",
                 title.strip(), clean_due(due), repeat if repeat in REPEATS else "", db.now())
    return db.row("SELECT * FROM tasks WHERE id = ?", new)


def tasks(pending_only: bool = False) -> list[dict]:
    where = "WHERE done = 0" if pending_only else ""
    return db.rows(f"SELECT * FROM tasks {where} ORDER BY done, due IS NULL, due, id DESC")


def find_task(title: str) -> dict:
    words = fold(title).split()
    for t in tasks(pending_only=True):
        if words and all(w in fold(t["title"]) for w in words):
            return t
    raise Friendly(f"No encuentro una tarea pendiente que diga «{title}».", "missing", 404)


def complete(task_id: int) -> dict:
    """Las repetidas saltan a la siguiente fecha en vez de darse por terminadas."""
    t = db.row("SELECT * FROM tasks WHERE id = ?", task_id)
    if not t:
        raise Friendly("Esa tarea ya no existe.", "missing", 404)
    if t["repeat"] and t["due"]:
        due = advance(datetime.fromisoformat(t["due"]), t["repeat"], datetime.now())
        db.run("UPDATE tasks SET due = ?, notified = 0 WHERE id = ?", due.isoformat(timespec="seconds"), task_id)
    else:
        db.run("UPDATE tasks SET done = 1 WHERE id = ?", task_id)
    return db.row("SELECT * FROM tasks WHERE id = ?", task_id)


def advance(due: datetime, repeat: str, now: datetime) -> datetime:
    start, step = due, 0
    while step == 0 or due <= now:
        step += 1
        if repeat == "monthly":
            years, month = divmod(start.month - 1 + step, 12)
            year = start.year + years
            due = start.replace(year=year, month=month + 1, day=min(start.day, calendar.monthrange(year, month + 1)[1]))
        else:
            due = start + timedelta(days=step * (7 if repeat == "weekly" else 1))
    return due


def due_now() -> list[dict]:
    """Recordatorios que acaban de vencer. Cada uno se entrega una sola vez."""
    out = db.rows("SELECT * FROM tasks WHERE done = 0 AND notified = 0 AND due IS NOT NULL AND due <= ?", db.now())
    for t in out:
        db.run("UPDATE tasks SET notified = 1 WHERE id = ?", t["id"])
    return out


# --- Reuniones ---

MINUTES_PROMPT = """Redacta el acta de esta reunión a partir de la transcripción, en {language}.
Usa solo lo que aparece en ella: no inventes nombres, cifras ni fechas. Hoy es {today}.
Responde con un único objeto JSON, sin nada más:
{{"title": "título breve", "summary": "resumen de 2 a 5 frases", "points": ["temas tratados"],
"decisions": ["acuerdos"], "tasks": [{{"title": "tarea", "who": "responsable o vacío", "due": "AAAA-MM-DDTHH:MM o vacío"}}]}}

Transcripción:
{transcript}"""

AGREED = re.compile(r"\b(acordamos|acordado|decidimos|se decide|queda aprobado|aprobamos|quedamos en|we agreed|we decided)\b")
TODO = re.compile(r"\b(hay que|tenemos que|tiene que|tienes que|te encargas|me encargo|se encarga|debemos|pendiente de|"
                  r"need to|have to|will take care|action item)\b")


def meeting(meeting_id: int) -> dict:
    m = db.row("SELECT * FROM meetings WHERE id = ?", meeting_id)
    if not m:
        raise Friendly("Esa reunión ya no existe.", "missing", 404)
    return {**m, "proposed": json.loads(m["proposed"])}


async def write_minutes(meeting_id: int) -> dict:
    from ..providers.base import Message
    m = meeting(meeting_id)
    if not m["transcript"].strip():
        raise Friendly("Todavía no hay nada transcrito en esta reunión.", "empty")
    found, data, used = providers.resolve("chat"), None, ""
    if found:
        provider, model = found
        language = {"es": "español", "en": "inglés", "hi": "hindi"}[db.settings()["language"]]
        prompt = MINUTES_PROMPT.format(language=language, today=f"{datetime.now():%Y-%m-%d}", transcript=m["transcript"][:120000])
        text = ""
        async for chunk in provider.chat([Message("user", prompt)], [], model):
            text += chunk if isinstance(chunk, str) else ""
        data, used = _json(text), provider.label
    if data is None:
        data, used = _by_hand(m["transcript"]), ""
    proposed = []
    for t in data.get("tasks") or []:
        t = t if isinstance(t, dict) else {"title": str(t)}
        if t.get("title"):
            try:
                due = clean_due(str(t.get("due") or ""))
            except Friendly:
                due = None
            proposed.append({"title": str(t["title"]), "who": str(t.get("who") or ""), "due": due})
    title = str(data.get("title") or "").strip()[:120]
    db.run("UPDATE meetings SET minutes = ?, proposed = ?, title = ? WHERE id = ?", _markdown(data, proposed, used),
           json.dumps(proposed), title if title and m["title"].startswith("Reunión del") else m["title"], meeting_id)
    return meeting(meeting_id)


def _json(text: str) -> dict | None:
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1])
        return data if isinstance(data, dict) and data.get("summary") else None
    except ValueError:
        return None


def _by_hand(transcript: str) -> dict:
    """Sin IA: separa las frases que suenan a acuerdo o a tarea. No resume."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", transcript) if s.strip()]
    return {"summary": "", "points": [], "decisions": [s for s in sentences if AGREED.search(fold(s))],
            "tasks": [{"title": s} for s in sentences if TODO.search(fold(s)) and not AGREED.search(fold(s))]}


def _markdown(data: dict, proposed: list[dict], used: str) -> str:
    out = []
    if data.get("summary"):
        out += ["## Resumen", str(data["summary"]), ""]
    for key, heading in (("points", "Temas tratados"), ("decisions", "Acuerdos")):
        if data.get(key):
            out += [f"## {heading}", *(f"- {x}" for x in data[key]), ""]
    if proposed:
        out += ["## Tareas"]
        out += [f"- {t['title']}" + (f" ({t['who']})" if t["who"] else "") for t in proposed] + [""]
    if not used:
        out.append("_Sin una IA para conversar, solo se han separado las frases que suenan a acuerdo o a tarea._"
                   if out else "_No se encontraron acuerdos ni tareas. Con una IA conectada podrás obtener un resumen._")
    return "\n".join(out).strip()
