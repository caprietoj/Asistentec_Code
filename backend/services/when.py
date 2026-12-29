"""Entiende fechas dichas en español o inglés: «mañana a las 10», «en 20 minutos», «every day at 8 am»."""
import re
import unicodedata
from datetime import datetime, timedelta

NUMBERS = {w: i for i, w in enumerate(
    "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince".split())}
NUMBERS |= {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
NUMBERS |= {"un": 1, "una": 1, "a": 1, "an": 1, "veinte": 20, "treinta": 30, "media": 0.5, "half an": 0.5,
            "twenty": 20, "thirty": 30}
DAYS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6,
        "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
MONTHS = {m: i + 1 for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split())}
MONTHS |= {m: i + 1 for i, m in enumerate(
    "january february march april may june july august september october november december".split())}

_num = r"(\d{1,3}|" + "|".join(sorted(map(re.escape, NUMBERS), key=len, reverse=True)) + r")"
_day = "|".join(DAYS)
_month = "|".join(MONTHS)

RELATIVE = re.compile(rf"\b(?:en|dentro de|in)\s+{_num}\s*(minutos?|min|horas?|dias?|semanas?|minutes?|hours?|days?|weeks?)"
                      r"(\s+y\s+media)?\b")
REPEAT = re.compile(rf"\b(?:todos\s+los\s+|cada\s+|every\s+)(dias?|day|semana|week|{_day})\b|\b(daily|weekly)\b")
CLOCK = re.compile(rf"\b(?:a\s+las?|sobre\s+las?|at)\s+{_num}(?:[:.h](\d{{2}}))?"
                   r"(\s+y\s+media|\s+y\s+cuarto|\s+menos\s+cuarto)?"
                   r"(?:\s*(?:de|por|in)\s+(?:la|the)\s+(manana|tarde|noche|morning|afternoon|evening)|\s*([ap])\.?\s?m\b\.?)?")
BARE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b\.?|\b(\d{1,2}):(\d{2})\b")
DATE = re.compile(rf"\b(?:el\s+|on\s+)?(?:dia\s+)?(\d{{1,2}})\s+(?:de\s+)?({_month})(?:\s+(?:de\s+)?(\d{{4}}))?\b"
                  rf"|\b(?:on\s+)?({_month})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b")
WEEKDAY = re.compile(rf"\b(?:el\s+|este\s+|proximo\s+|on\s+|next\s+|this\s+)*({_day})(?:\s+que\s+viene)?\b")
NEAR = re.compile(r"\b(pasado\s+manana|day\s+after\s+tomorrow|manana|tomorrow|hoy|today|esta\s+tarde|esta\s+noche|tonight)\b")
PART = re.compile(r"\b(?:por|in)\s+(?:la|the)\s+(manana|tarde|noche|morning|afternoon|evening)\b")

PART_HOUR = {"manana": 9, "morning": 9, "tarde": 17, "afternoon": 16, "noche": 21, "evening": 20}


def fold(text: str) -> str:
    """Minúsculas y sin tildes, conservando la longitud para poder recortar el original."""
    out = []
    for ch in text:
        base = unicodedata.normalize("NFD", ch)[0].lower()
        out.append(base if len(base) == 1 else ch)
    return "".join(out)


def _n(word: str) -> float:
    return float(word) if word.isdigit() else NUMBERS[word]


def parse(text: str, now: datetime | None = None) -> tuple[datetime | None, str, str]:
    """Devuelve (fecha, repetición, texto sin la parte de la fecha)."""
    now = now or datetime.now()
    text = unicodedata.normalize("NFC", text)
    low = fold(text)
    cuts: list[tuple[int, int]] = []

    def find(pattern):
        m = pattern.search(low)
        if m:
            cuts.append(m.span())
        return m

    due, repeat, date, time_of_day = None, "", None, None

    if m := find(RELATIVE):
        amount = _n(m[1]) + (0.5 if m[3] else 0)
        unit = m[2][0] if not m[2].startswith("mi") else "m"
        key = {"m": "minutes", "h": "hours", "d": "days", "s": "weeks", "w": "weeks"}[unit]
        due = now + timedelta(**{key: amount})
    else:
        if m := find(REPEAT):
            word = m[1] or m[2]
            repeat = "daily" if word.startswith(("dia", "day", "daily")) else "weekly"
            if word in DAYS:
                date = _next_day(now, DAYS[word], allow_today=True)
        if m := find(CLOCK):
            hour, minute = int(_n(m[1])), int(m[2] or 0)
            extra = (m[3] or "").split()
            if extra:
                if extra[0] == "menos":
                    hour, minute = hour - 1, 45
                else:
                    minute = 30 if extra[-1] == "media" else 15
            half = m[5] or {"manana": "a", "morning": "a", "tarde": "p", "afternoon": "p",
                            "noche": "p", "evening": "p"}.get(m[4] or "")
            time_of_day = _clock(hour, minute, half)
        elif m := find(BARE):
            time_of_day = _clock(int(m[1] or m[4]), int(m[2] or m[5] or 0), m[3])
        # Lo ya usado como hora no cuenta como fecha («a las 8 de la mañana»).
        for a, b in cuts:
            low = low[:a] + "·" * (b - a) + low[b:]
        if m := find(DATE):
            day, month = int(m[1] or m[5]), MONTHS[m[2] or m[4]]
            try:
                date = datetime(int(m[3] or now.year), month, day)
                if not m[3] and date.date() < now.date():
                    date = date.replace(year=now.year + 1)
            except ValueError:
                cuts.pop()
        elif m := find(NEAR):
            word = re.sub(r"\s+", " ", m[1])
            offset = {"pasado manana": 2, "day after tomorrow": 2, "manana": 1, "tomorrow": 1}.get(word, 0)
            date = datetime(now.year, now.month, now.day) + timedelta(days=offset)
            if time_of_day is None and word in ("esta tarde", "esta noche", "tonight"):
                time_of_day = (18, 0) if word == "esta tarde" else (21, 0)
            elif time_of_day and time_of_day[0] < 12 and word in ("esta tarde", "esta noche", "tonight"):
                time_of_day = (time_of_day[0] + 12, time_of_day[1])
        elif not repeat and (m := find(WEEKDAY)):
            date = _next_day(now, DAYS[m[1]])
        if m := find(PART):
            time_of_day = time_of_day or (PART_HOUR[m[1]], 0)
        if date or time_of_day or repeat:
            hour, minute = time_of_day or (9, 0)
            base = date or now
            due = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if due <= now:
                if repeat == "weekly":
                    due += timedelta(days=7)
                elif date is None:
                    due += timedelta(days=1)

    rest = "".join(ch for i, ch in enumerate(text) if not any(a <= i < b for a, b in cuts))
    rest = re.sub(r"\s+", " ", rest).strip(" ,.;:")
    return (due.replace(microsecond=0) if due else None), repeat, rest


def _clock(hour: int, minute: int, half: str | None) -> tuple[int, int]:
    if half == "p" and hour < 12:
        hour += 12
    elif half == "a" and hour == 12:
        hour = 0
    return (hour % 24, min(minute, 59))


def _next_day(now: datetime, weekday: int, allow_today: bool = False) -> datetime:
    ahead = (weekday - now.weekday()) % 7
    if ahead == 0 and not allow_today:
        ahead = 7
    return datetime(now.year, now.month, now.day) + timedelta(days=ahead)
