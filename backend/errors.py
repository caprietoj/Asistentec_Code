TRANSIENT = ("offline", "timeout", "provider")  # fallos de una IA que se pasan solos: merece la pena insistir


class Friendly(Exception):
    """Error que se puede enseñar tal cual a la persona."""

    def __init__(self, message: str, code: str = "error", status: int = 400):
        super().__init__(message)
        self.message, self.code, self.status = message, code, status
        self.detail = ""  # lo que dijo la plataforma, tal cual
