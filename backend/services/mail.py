"""Correo de varias cuentas por IMAP y SMTP, siempre cifrado. El HTML se convierte a texto: nunca se ejecuta."""
import email
import email.policy
import imaplib
import re
import smtplib
import socket
import ssl
from contextlib import contextmanager
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parsedate_to_datetime
from html.parser import HTMLParser

from .. import db, vault
from ..errors import Friendly

PRESETS = {
    "gmail.com": ("imap.gmail.com", 993, "smtp.gmail.com", 465),
    "googlemail.com": ("imap.gmail.com", 993, "smtp.gmail.com", 465),
    "yahoo.com": ("imap.mail.yahoo.com", 993, "smtp.mail.yahoo.com", 465),
    "yahoo.es": ("imap.mail.yahoo.com", 993, "smtp.mail.yahoo.com", 465),
    "icloud.com": ("imap.mail.me.com", 993, "smtp.mail.me.com", 587),
    "me.com": ("imap.mail.me.com", 993, "smtp.mail.me.com", 587),
    "zoho.com": ("imap.zoho.com", 993, "smtp.zoho.com", 465),
    "gmx.es": ("imap.gmx.net", 993, "mail.gmx.net", 587),
}
MICROSOFT = {"outlook.com", "hotmail.com", "live.com", "outlook.es", "hotmail.es", "msn.com"}


def suggest(address: str) -> dict:
    domain = address.rsplit("@", 1)[-1].lower()
    known = PRESETS.get(domain)
    hosts = known or (f"imap.{domain}", 993, f"smtp.{domain}", 465)
    note = ""
    if domain in MICROSOFT:
        note = "Microsoft ya no admite contraseñas en este tipo de conexión. Esta cuenta no funcionará en esta versión."
    elif domain in ("gmail.com", "googlemail.com", "yahoo.com", "yahoo.es", "icloud.com", "me.com"):
        note = "Necesitas una «contraseña de aplicación», no tu contraseña normal. Se crea en la seguridad de tu cuenta."
    return dict(zip(("imap_host", "imap_port", "smtp_host", "smtp_port"), hosts), known=bool(known), note=note)


def accounts() -> list[dict]:
    return db.rows("SELECT * FROM mail_accounts ORDER BY id")


def account(ident: str | int | None) -> dict:
    """Busca por id, por dirección o por parte de ella; sin nada, la primera."""
    everything = accounts()
    if not everything:
        raise Friendly("Todavía no hay ninguna cuenta de correo. Añádela en Correo.", "no_mail", 409)
    if ident in (None, ""):
        return everything[0]
    for a in everything:
        if str(a["id"]) == str(ident) or str(ident).lower() in a["email"].lower():
            return a
    raise Friendly(f"No encuentro la cuenta «{ident}».", "missing", 404)


def _online() -> None:
    if db.settings()["offline"]:
        raise Friendly("El modo sin internet está activado, así que no se consulta el correo.", "offline", 409)


@contextmanager
def _friendly(a: dict):
    try:
        yield
    except (imaplib.IMAP4.error, smtplib.SMTPAuthenticationError) as e:
        raise Friendly(f"{a['email']}: el servidor rechazó la petición. Revisa la contraseña de aplicación.", "auth") from e
    except (socket.gaierror, ConnectionError, TimeoutError, ssl.SSLError, smtplib.SMTPException, OSError) as e:
        raise Friendly(f"No se pudo conectar con el correo de {a['email']}. Revisa la conexión y los servidores.",
                       "offline", 502) from e


@contextmanager
def _imap(a: dict, password: str = ""):
    _online()
    with _friendly(a):
        box = imaplib.IMAP4_SSL(a["imap_host"], a["imap_port"], ssl_context=ssl.create_default_context(), timeout=20)
        try:
            box.login(a["email"], password or vault.get(f"mail:{a['id']}"))
            yield box
        finally:
            try:
                box.logout()
            except (imaplib.IMAP4.error, OSError):
                pass


def _smtp(a: dict, password: str) -> smtplib.SMTP:
    context = ssl.create_default_context()
    if a["smtp_port"] == 465:
        server = smtplib.SMTP_SSL(a["smtp_host"], 465, context=context, timeout=20)
    else:
        server = smtplib.SMTP(a["smtp_host"], a["smtp_port"], timeout=20)
        server.starttls(context=context)
    server.login(a["email"], password)
    return server


def add(data: dict, password: str) -> dict:
    """Comprueba que se puede leer y enviar antes de guardar nada."""
    a = {"id": 0, **data}
    with _imap(a, password):
        pass
    with _friendly(a):
        _smtp(a, password).quit()
    new = db.run("INSERT INTO mail_accounts (email, name, imap_host, imap_port, smtp_host, smtp_port) "
                 "VALUES (?, ?, ?, ?, ?, ?)", a["email"], a.get("name", ""), a["imap_host"], a["imap_port"],
                 a["smtp_host"], a["smtp_port"])
    vault.put(f"mail:{new}", password)
    return account(new)


def _header(msg, name: str) -> str:
    return re.sub(r"\s+", " ", str(msg.get(name, ""))).strip()


def _date(msg) -> str:
    try:
        return parsedate_to_datetime(msg["Date"]).astimezone().isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return ""


def inbox(ident=None, limit: int = 30, unread_only: bool = False) -> list[dict]:
    a = account(ident)
    out = []
    with _imap(a) as box:
        box.select("INBOX", readonly=True)
        _, data = box.uid("search", None, "UNSEEN" if unread_only else "ALL")
        uids = data[0].split()[-limit:]
        if not uids:
            return []
        _, parts = box.uid("fetch", b",".join(uids),
                           "(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
        for part in parts:
            if isinstance(part, tuple):
                info = part[0].decode("ascii", "replace")
                msg = email.message_from_bytes(part[1], policy=email.policy.default)
                out.append({"uid": re.search(r"UID (\d+)", info)[1], "account": a["id"], "email": a["email"],
                            "from": _header(msg, "From"), "subject": _header(msg, "Subject") or "(sin asunto)",
                            "date": _date(msg), "unread": "\\Seen" not in info})
    return sorted(out, key=lambda m: int(m["uid"]), reverse=True)


class _Text(HTMLParser):
    BREAK = {"p", "br", "div", "tr", "li", "h1", "h2", "h3", "h4", "table"}
    PARAGRAPH = {"p", "h1", "h2", "h3", "h4"}
    SKIP = {"style", "script", "head", "title"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in self.SKIP
        if tag in self.BREAK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag in self.PARAGRAPH:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", data))


def plain(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    return re.sub(r"\n\s*\n\s*", "\n\n", "".join(parser.out)).strip()


def read(ident, uid: str) -> dict:
    a = account(ident)
    if not str(uid).isdigit():
        raise Friendly("Ese mensaje no existe.", "missing", 404)
    with _imap(a) as box:
        box.select("INBOX", readonly=True)
        _, data = box.uid("fetch", str(uid), "(BODY.PEEK[])")
    if not data or not isinstance(data[0], tuple):
        raise Friendly("Ese mensaje ya no está en la bandeja de entrada.", "missing", 404)
    msg = email.message_from_bytes(data[0][1], policy=email.policy.default)
    body = msg.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        try:
            text = body.get_content()
        except (LookupError, UnicodeError):
            text = (body.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if body.get_content_type() == "text/html":
            text = plain(text)
    return {"uid": str(uid), "account": a["id"], "email": a["email"], "from": _header(msg, "From"),
            "reply_to": _header(msg, "Reply-To") or _header(msg, "From"), "to": _header(msg, "To"),
            "subject": _header(msg, "Subject"), "date": _date(msg), "message_id": _header(msg, "Message-ID"),
            "text": text.strip()[:60000], "attachments": [p.get_filename() or "adjunto" for p in msg.iter_attachments()]}


def send(ident, to: str, subject: str, body: str, reply_id: str = "") -> dict:
    a = account(ident)
    _online()
    if not re.search(r"[^@\s]+@[^@\s]+\.[^@\s]+", to):
        raise Friendly("La dirección del destinatario no parece correcta.", "address")
    msg = EmailMessage()
    try:
        msg["From"] = formataddr((a["name"], a["email"]))
        msg["To"] = to
        msg["Subject"] = subject
        msg["Message-ID"] = make_msgid(domain=a["email"].rsplit("@", 1)[-1])
        if reply_id:
            msg["In-Reply-To"] = msg["References"] = reply_id
    except ValueError as e:
        raise Friendly("El destinatario o el asunto contienen caracteres no permitidos.", "address") from e
    msg.set_content(body)
    with _friendly(a):
        server = _smtp(a, vault.get(f"mail:{a['id']}"))
        try:
            server.send_message(msg)
        finally:
            server.close()
    return {"sent": True, "to": to, "from": a["email"]}
