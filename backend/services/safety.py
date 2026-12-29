"""Alertas: archivos peligrosos, claves a la vista y filtraciones de datos."""
import hashlib
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

import httpx

from .. import db
from ..errors import Friendly
from . import files

DOUBLE = re.compile(r"\.(pdf|docx?|xlsx?|jpe?g|png|mp[34]|txt|zip)\s*\.(exe|scr|bat|cmd|com|js|vbs|jar|sh|desktop|msi|apk)$", re.I)
SECRETS = {
    "Clave privada": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY"),
    "Clave de Google": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "Clave de OpenAI": re.compile(r"\bsk-[A-Za-z0-9_\-]{32,}\b"),
    "Clave de Amazon Web Services": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "Clave de GitHub": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "Contraseña escrita": re.compile(r"(?i)\b(?:contraseña|password|passwd|clave)\s*[:=]\s*\S{6,}"),
}

_scan: dict = {"state": "idle"}


def status() -> dict:
    engine = shutil.which("clamscan")
    return {"antivirus": bool(engine), "scan": _scan, "alerts": db.rows("SELECT * FROM alerts WHERE notified < 2 ORDER BY id DESC"),
            "watch": db.settings()["watch_emails"]}


def start_scan(path: str) -> None:
    global _scan
    folder = files.locate(path)
    if not folder.is_dir():
        raise Friendly("Esa carpeta no existe.", "missing", 404)
    if _scan["state"] == "running":
        raise Friendly("Ya hay una revisión en marcha.", "busy", 409)
    _scan = {"state": "running", "folder": str(folder), "checked": 0, "found": [], "truncated": False,
             "antivirus": bool(shutil.which("clamscan")), "error": ""}
    threading.Thread(target=_work, args=(folder, _scan), daemon=True).start()


def inspect(file: Path) -> list[dict]:
    """Señales de aviso de un archivo. Son indicios, no un veredicto de antivirus."""
    out = []
    if DOUBLE.search(file.name):
        out.append({"level": "warn", "what": "Nombre engañoso: parece un documento, pero es un programa", "path": str(file)})
    if files.kind(file) == "text" and file.stat().st_size < 1_000_000:
        text = file.read_text("utf-8", "ignore")
        for label, pattern in SECRETS.items():
            if pattern.search(text):
                out.append({"level": "leak", "what": f"{label} sin proteger dentro del archivo", "path": str(file)})
    return out


def _work(folder: Path, scan: dict) -> None:
    try:
        for base, dirs, names in os.walk(folder):
            dirs[:] = [d for d in dirs if d not in {"node_modules", ".git", ".venv", "__pycache__"}]
            for name in names:
                if scan["checked"] >= 20000:
                    scan["truncated"] = True
                    break
                file = Path(base, name)
                scan["checked"] += 1
                try:
                    if file.is_file() and not file.is_symlink():
                        scan["found"] += inspect(file)
                except OSError:
                    continue
        if scan["antivirus"]:
            r = subprocess.run(["clamscan", "-r", "-i", "--no-summary", "--", str(folder)],
                               capture_output=True, text=True, timeout=3600)
            for line in r.stdout.splitlines():
                if line.endswith(" FOUND"):
                    path, name = line[:-6].rsplit(": ", 1)
                    scan["found"].append({"level": "virus", "what": f"Virus detectado: {name}", "path": path})
            if r.returncode == 2:
                scan["error"] = "ClamAV no pudo terminar. Puede que le falte descargar su lista de virus."
        for item in scan["found"]:
            if item["level"] == "virus":
                alert("virus", item["path"], item["what"])
        scan["state"] = "done"
    except Exception as e:
        scan.update(state="failed", error=str(e))


def alert(kind: str, title: str, detail: str) -> None:
    db.run("INSERT OR IGNORE INTO alerts (kind, title, detail, created) VALUES (?, ?, ?, ?)",
           kind, title, detail, db.now())


def _online() -> None:
    if db.settings()["offline"]:
        raise Friendly("Esta comprobación necesita internet y el modo sin internet está activado.", "offline", 409)


def check_password(password: str) -> int:
    """Cuántas veces aparece en filtraciones. Solo salen 5 caracteres de su huella, nunca la contraseña."""
    _online()
    digest = hashlib.sha1(password.encode()).hexdigest().upper()
    try:
        r = httpx.get(f"https://api.pwnedpasswords.com/range/{digest[:5]}", headers={"Add-Padding": "true"}, timeout=15)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise Friendly("No se pudo consultar el servicio de filtraciones.", "offline", 502) from e
    for line in r.text.splitlines():
        suffix, _, count = line.partition(":")
        if suffix == digest[5:]:
            return int(count)
    return 0


def check_email(address: str) -> list[str]:
    """Filtraciones públicas en las que aparece una dirección (servicio XposedOrNot)."""
    _online()
    if not re.fullmatch(r"[^@\s/]+@[^@\s/]+\.[^@\s/]+", address):
        raise Friendly("Esa dirección de correo no parece correcta.", "address")
    try:
        r = httpx.get(f"https://api.xposedornot.com/v1/check-email/{address}", timeout=20)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        found = r.json().get("breaches") or []
    except (httpx.HTTPError, ValueError) as e:
        raise Friendly("No se pudo consultar el servicio de filtraciones.", "offline", 502) from e
    names = found[0] if found and isinstance(found[0], list) else found
    return [str(n) for n in names]


def watch_round() -> None:
    """Revisión periódica de las direcciones vigiladas: cada filtración nueva crea una alerta."""
    s = db.settings()
    if s["offline"]:
        return
    for address in s["watch_emails"]:
        try:
            for name in check_email(address):
                alert("breach", f"{address} · {name}", "Tu dirección aparece en esta filtración. "
                                                      "Cambia la contraseña que usaras en ese servicio.")
        except Friendly:
            continue
