"""El cable entre el teléfono y el ordenador: TLS con una llave que solo conocen los dos.

No hay servidor en medio ni certificados: cada teléfono unido tiene su propia llave de 32 bytes y con ella se cifra la
conexión y se demuestra a la vez quién llama y quién contesta (TLS-PSK con intercambio efímero, así que ni robando la
llave después se puede leer lo ya hablado). Para unirse por primera vez, la llave sale del código que enseña el ordenador.

Cada conexión lleva una sola petición: una línea JSON de ida y una o varias de vuelta.

Da igual cuál de los dos abra la conexión. Muchos ordenadores tienen un cortafuegos que descarta lo que llega de fuera pero
deja salir, así que el teléfono llama y, a la vez, pide que le llamen a él. La llave y quién la demuestra no cambian.
"""
import asyncio
import hashlib
import json
import re
import secrets
import ssl
import struct

from .errors import Friendly

PORT = 47624
PORTS = range(PORT, PORT + 10)  # por si otro programa ya usa el primero
GREETING = b"asistentec?"
KNOCK = b"asistentec!"  # el ordenador avisa de que está ahí; al salir de él, el cortafuegos deja pasar la respuesta
MEET = ("224.0.0.251", 5353)  # donde se buscan las impresoras y los televisores: los cortafuegos lo suelen dejar pasar
SERVICE = b"\x0b_asistentec\x04_tcp\x05local\x00"
LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # sin las que se confunden: I, L, O, U
CODE = 12  # letras: 60 bits, imposibles de adivinar en los minutos que vale
LONGEST = 256 * 1024  # lo máximo que puede ocupar una petición
PAIR = "unir"


def new_code() -> str:
    return "".join(secrets.choice(LETTERS) for _ in range(CODE))


def spaced(code: str) -> str:
    return "-".join(code[i:i + 4] for i in range(0, len(code), 4))


def clean_code(text: str) -> str:
    """Lo que escribe la persona, con guiones, espacios o letras parecidas."""
    text = re.sub(r"[\s-]", "", text.upper()).replace("O", "0").replace("I", "1").replace("L", "1")
    if len(text) != CODE or any(c not in LETTERS for c in text):
        raise Friendly("Ese código no es correcto. Son 12 letras y números, tal como salen en el ordenador.", "code")
    return text


def code_key(code: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", code.encode(), b"asistentec unir", 200_000)


def label(code: str, port: int, addresses: list[str]) -> str:
    """Lo que va dentro del dibujo que se escanea."""
    return f"ASISTENTEC:1:{code}:{port}:{','.join(addresses)}"


def read_label(text: str) -> tuple[str, list[tuple[str, int]]]:
    """Del dibujo escaneado, o de un código escrito a mano (que no trae dirección)."""
    if not text.strip().upper().startswith("ASISTENTEC:"):
        return clean_code(text), []
    try:
        _, version, code, port, places = text.strip().split(":", 4)
        found = [(a, int(port)) for a in places.split(",")[:6] if re.fullmatch(r"[0-9.]{7,15}", a)]
    except ValueError:
        raise Friendly("Ese dibujo no es el de Asistentec.", "code") from None
    if version != "1":
        raise Friendly("El teléfono y el ordenador tienen versiones distintas de Asistentec. Actualiza los dos.", "version")
    return clean_code(code), found


def request(want: str, port: int, once: str) -> bytes:
    """«Llámame a este puerto», con la forma de una pregunta mDNS corriente para no confundir a los demás aparatos."""
    name = f"{port}-{once}-{want}".encode()
    return struct.pack(">6H", 0, 0, 1, 0, 0, 0) + bytes([len(name)]) + name + SERVICE + struct.pack(">2H", 12, 1)


def requested(data: bytes) -> tuple[str, int, str] | None:
    """A quién busca, en qué puerto espera y la marca de esa petición. None si es otra cosa."""
    if len(data) > 120 or SERVICE not in data:
        return None
    m = re.fullmatch(rb"(\d{4,5})-([0-9a-f]{8})-([0-9a-z]{4,32})", data[13:13 + data[12]])
    return (m[3].decode(), int(m[1]), m[2].decode()) if m and 1024 <= int(m[1]) < 65536 else None


def _context(side: int) -> ssl.SSLContext:
    c = ssl.SSLContext(side)
    if side == ssl.PROTOCOL_TLS_CLIENT:
        # No hay certificados que mirar: quien contesta sin conocer la llave no completa la conexión.
        c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
    c.minimum_version = c.maximum_version = ssl.TLSVersion.TLSv1_2
    c.options |= ssl.OP_NO_TICKET | ssl.OP_NO_RENEGOTIATION
    c.set_ciphers("ECDHE-PSK-CHACHA20-POLY1305")
    return c


def server_context(key_of, who: list[str]) -> ssl.SSLContext:
    """Un contexto por conexión: `who` acaba con el nombre que ha demostrado tener quien llama."""
    def find(identity: str | None) -> bytes:
        who[:] = [identity or ""]
        return key_of(identity or "") or b""  # sin llave, la conexión se rechaza
    c = _context(ssl.PROTOCOL_TLS_SERVER)
    c.set_psk_server_callback(find, "asistentec")
    return c


def client_context(identity: str, key: bytes) -> ssl.SSLContext:
    c = _context(ssl.PROTOCOL_TLS_CLIENT)
    c.set_psk_client_callback(lambda _: (identity, key))
    return c


async def put(writer: asyncio.StreamWriter, message: dict) -> None:
    writer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
    await asyncio.wait_for(writer.drain(), 20)
