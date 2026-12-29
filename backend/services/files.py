"""Leer, crear y editar archivos, siempre dentro de las carpetas que la persona permitió."""
import shutil
from datetime import datetime
from pathlib import Path

from .. import config, db
from ..errors import Friendly
from . import docx_lite

TEXT = {".txt", ".md", ".csv", ".json", ".log", ".ini", ".yaml", ".yml", ".xml", ".html", ".css", ".js", ".ts",
        ".py", ".sh", ".tex", ".srt", ".toml", ".conf", ".env", ""}
MAX_READ = 5_000_000


def roots() -> list[Path]:
    return [Path(f).expanduser().resolve() for f in db.settings()["folders"]]


def locate(path: str) -> Path:
    """Convierte lo que se pidió en una ruta real y rechaza todo lo que quede fuera."""
    allowed = roots()
    p = Path(path or ".").expanduser()
    p = (p if p.is_absolute() else allowed[0] / p).resolve()
    if not any(p.is_relative_to(r) for r in allowed):
        raise Friendly("Esa ubicación está fuera de las carpetas permitidas. Puedes añadirla en Archivos.", "outside", 403)
    if p.is_relative_to(config.DATA_DIR.resolve()):
        raise Friendly("Esa es la carpeta interna de la app y no se puede tocar desde aquí.", "outside", 403)
    return p


def listing(path: str = "") -> dict:
    if not path:
        return {"path": "", "parent": None, "entries": [
            {"name": r.name, "path": str(r), "dir": True, "size": 0, "modified": "", "missing": not r.exists()}
            for r in roots()]}
    folder = locate(path)
    if not folder.is_dir():
        raise Friendly("Esa carpeta no existe todavía.", "missing", 404)
    entries = []
    for item in folder.iterdir():
        if item.name.startswith("."):
            continue
        try:
            stat = item.stat()
        except OSError:
            continue
        entries.append({"name": item.name, "path": str(item), "dir": item.is_dir(), "size": stat.st_size,
                        "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")})
    entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return {"path": str(folder), "parent": "" if folder in roots() else str(folder.parent), "entries": entries[:500]}


def find(query: str, limit: int = 30) -> list[str]:
    words, found = query.lower().split(), []
    for root in roots():
        for i, item in enumerate(root.rglob("*") if root.exists() else ()):
            if i > 20000 or len(found) >= limit:
                break
            if item.is_file() and all(w in item.name.lower() for w in words):
                found.append(str(item))
    return found


def kind(p: Path) -> str:
    ext = p.suffix.lower()
    return "text" if ext in TEXT else {".pdf": "pdf", ".docx": "docx"}.get(ext, "other")


def read(path: str) -> dict:
    p = locate(path)
    if not p.is_file():
        raise Friendly(f"No encuentro el archivo {p.name}.", "missing", 404)
    k = kind(p)
    if p.stat().st_size > MAX_READ and k == "text":
        raise Friendly("Ese archivo es demasiado grande para abrirlo aquí.", "big")
    try:
        if k == "pdf":
            from pypdf import PdfReader
            text = "\n\n".join((page.extract_text() or "") for page in PdfReader(p).pages[:200])
            if not text.strip():
                text = "(Este PDF no contiene texto: parece escaneado.)"
        elif k == "docx":
            if config.has("docx"):
                from docx import Document
                text = "\n".join(par.text for par in Document(str(p)).paragraphs)
            else:
                text = docx_lite.read(p)
        elif k == "text":
            text = p.read_text("utf-8")
        else:
            raise Friendly("Todavía no sé abrir ese tipo de archivo.", "type")
    except UnicodeDecodeError as e:
        raise Friendly("Ese archivo no parece de texto.", "type") from e
    except Friendly:
        raise
    except Exception as e:
        raise Friendly(f"No se pudo leer {p.name}: puede estar dañado o protegido.", "read") from e
    return {"path": str(p), "name": p.name, "kind": k, "text": text, "editable": k in ("text", "docx")}


def write(path: str, text: str) -> dict:
    """Guarda el archivo; si ya existía, deja antes una copia."""
    p = locate(path)
    if p.is_dir():
        raise Friendly("Eso es una carpeta, no un archivo.", "type")
    if kind(p) not in ("text", "docx"):
        raise Friendly("Solo puedo crear archivos de texto y documentos .docx.", "type")
    p.parent.mkdir(parents=True, exist_ok=True)
    backup = ""
    if p.exists():
        config.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        copy = config.BACKUPS_DIR / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{p.name}"
        shutil.copy2(p, copy)
        backup = str(copy)
    if kind(p) == "docx" and not config.has("docx"):
        docx_lite.write(p, text)
    elif kind(p) == "docx":
        from docx import Document
        doc = Document()
        for line in text.split("\n"):
            level = len(line) - len(line.lstrip("#"))
            if 0 < level <= 6 and line[level:level + 1] == " ":
                doc.add_heading(line[level + 1:], level)
            elif line.startswith(("- ", "* ")):
                doc.add_paragraph(line[2:], style="List Bullet")
            else:
                doc.add_paragraph(line)
        doc.save(str(p))
    else:
        p.write_text(text, "utf-8")
    return {"path": str(p), "name": p.name, "backup": backup}
