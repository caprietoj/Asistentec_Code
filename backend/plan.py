"""El plan de un encargo largo: lo escribe la IA, lo ve la persona y sirve para no dejar nada a medias."""
from .providers.base import ToolSpec

STATES = {"pending": "por hacer", "doing": "en marcha", "done": "hecho", "skipped": "no se pudo"}
STEPS = {"type": "array", "description": "Todos los pasos, en el orden en que se hacen", "items": {"type": "object", "properties": {
    "step": {"type": "string", "description": "El paso, en pocas palabras"},
    "state": {"type": "string", "enum": list(STATES), "description": "Cómo va"}}, "required": ["step", "state"]}}


def spec(description: str, **more) -> ToolSpec:
    return ToolSpec("plan", description, {"type": "object", "properties": {"steps": STEPS, **more}, "required": ["steps"]})


def clean(steps) -> list[dict]:
    """Lo que mandó la IA, con forma segura. Vacío si no se entiende."""
    out = []
    for s in steps if isinstance(steps, list) else []:
        name, state = (s.get("step"), s.get("state")) if isinstance(s, dict) else (s, "pending")
        if isinstance(name, str) and name.strip():
            out.append({"step": " ".join(name.split())[:160], "state": state if state in STATES else "pending"})
    return out[:25]


def left(plan: list[dict]) -> list[str]:
    return [s["step"] for s in plan if s["state"] in ("pending", "doing")]


def text(plan: list[dict]) -> str:
    return "\n".join(f"{n}. [{STATES[s['state']]}] {s['step']}" for n, s in enumerate(plan, 1))
