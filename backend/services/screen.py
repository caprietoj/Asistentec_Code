"""Los ojos y las manos en el escritorio: capturar la pantalla y manejar ratón y teclado.

En Linux usa la extensión XTEST del propio servidor gráfico (X11), así que no hay que instalar nada en el sistema.
En Windows, windows_desk.py cambia solo las piezas que tocan el sistema. En Android no hay control de la pantalla.
Aquí no se decide nada: quién puede moverlo y cuándo está en control.py.
"""
import base64
import io
import os
import threading
import time

from .. import config
from ..errors import Friendly

KEY_DOWN, KEY_UP, BUTTON_DOWN, BUTTON_UP, MOVE = 2, 3, 4, 5, 6  # los números que usa X11
WIDTH = 1366  # ancho máximo de la imagen que ve la IA: más grande la encogen ellas y las coordenadas bailan

KEYS = {"enter": "Return", "return": "Return", "intro": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab",
        "space": "space", "espacio": "space", "backspace": "BackSpace", "delete": "Delete", "supr": "Delete", "insert": "Insert",
        "up": "Up", "down": "Down", "left": "Left", "right": "Right", "arrowup": "Up", "arrowdown": "Down", "arrowleft": "Left",
        "arrowright": "Right", "home": "Home", "end": "End", "pageup": "Prior", "page_up": "Prior", "pagedown": "Next", "page_down": "Next",
        "ctrl": "Control_L", "control": "Control_L", "alt": "Alt_L", "shift": "Shift_L", "super": "Super_L", "meta": "Super_L",
        "win": "Super_L", "cmd": "Control_L", "menu": "Menu", "print": "Print", **{f"f{n}": f"F{n}" for n in range(1, 13)}}
MODIFIERS = {"Control_L", "Alt_L", "Shift_L", "Super_L"}
BUTTONS = {"left": 1, "middle": 2, "right": 3}
TERMINALS = ("terminal", "xterm", "konsole", "kitty", "alacritty", "tilix", "terminator", "wezterm", "ghostty", "guake", "urxvt", "foot",
             "consolewindow", "cascadia", "mintty", "powershell", "cmd.exe")


class Stopped(Exception):
    """La persona dijo basta a mitad de una acción."""


def available() -> bool:
    if config.PLATFORM != "linux":
        return config.PLATFORM == "windows"
    return bool(os.environ.get("DISPLAY")) and os.environ.get("XDG_SESSION_TYPE", "x11") != "wayland"


def combo(text: str) -> list[str]:
    """«ctrl+shift+t» → nombres de tecla de X11. No deja pasar las que cierran la sesión o quitan el control a la persona."""
    parts = [p for p in text.strip().lower().replace(" ", "").split("+") if p] or (["+"] if "+" in text else [])
    if text.strip().endswith("++"):
        parts.append("+")
    names = [KEYS.get(p, p) for p in parts]
    held = set(names) & MODIFIERS
    rest = [n for n in names if n not in MODIFIERS]
    if not names or len(rest) > 1 or any(len(n) > 1 and n not in KEYS.values() for n in rest):
        raise Friendly(f"No conozco la tecla «{text}».", "key")
    if {"Control_L", "Alt_L"} <= held or "Print" in rest or (held == {"Super_L"} and rest in (["l"], ["r"], ["x"])) or (held == {"Alt_L"} and rest == ["F2"]):
        raise Friendly("Esa combinación está reservada para la persona.", "key")
    return [n for n in names if n in MODIFIERS] + rest


class Desk:
    """Una conexión con la pantalla. `stop` corta incluso a mitad de un texto largo."""

    def __init__(self, stop: threading.Event | None = None):
        self._open()
        self.stop = stop or threading.Event()
        self.lock = threading.RLock()
        self.area = self._monitor()
        self.scale = 1.0

    def _open(self) -> None:
        from Xlib import display, error
        if not available():
            raise Friendly("Tu escritorio usa Wayland, que no permite a una app manejar las demás. Al iniciar sesión puedes elegir «X11» o «Xorg».",
                           "wayland", 409)
        try:
            self.d = display.Display()
        except (error.DisplayError, OSError) as e:
            raise Friendly("No puedo conectar con tu pantalla.", "display", 500) from e
        if not self.d.query_extension("XTEST"):
            raise Friendly("Tu escritorio no permite manejar el ratón y el teclado.", "display", 500)
        self.root = self.d.screen().root

    def close(self) -> None:
        self.d.close()

    def _atom(self, name: str) -> int:
        return self.d.intern_atom(name)

    def _prop(self, window, name: str):
        from Xlib import X, error
        try:
            found = window.get_full_property(self._atom(name), X.AnyPropertyType)
        except error.XError:
            return None
        return found.value if found else None

    # --- Ver ---

    def _monitor(self) -> tuple[int, int, int, int]:
        """La pantalla donde está la ventana activa; con una sola, esa."""
        geometry = self.root.get_geometry()
        whole = (0, 0, geometry.width, geometry.height)
        try:
            from Xlib.ext import randr  # noqa: F401
            monitors = self.root.xrandr_get_monitors().monitors
        except Exception:  # sin RandR 1.5 se trata todo como una pantalla
            return whole
        areas = [(m.x, m.y, m.width_in_pixels, m.height_in_pixels) for m in sorted(monitors, key=lambda m: -m.primary)]
        areas = [a for a in areas if a[2] and a[3]]
        if len(areas) < 2:
            return areas[0] if areas else whole
        window = self.active()
        if window["id"]:
            cx, cy = window["center"]
            for a in areas:
                if a[0] <= cx < a[0] + a[2] and a[1] <= cy < a[1] + a[3]:
                    return a
        return areas[0]

    def _grab(self):
        from PIL import ImageGrab
        try:
            image = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
        except OSError as e:
            raise Friendly("Tu escritorio no permitió capturar la pantalla.", "display", 500) from e
        x, y, w, h = self.area
        return image if image.size == (w, h) else image.crop((x, y, x + w, y + h))

    def picture(self, settle: float = 0) -> tuple:
        """(JPEG en base64, tamaño, huella pequeña para saber si algo cambió). Espera a que la pantalla se calme."""
        from PIL import ImageDraw
        with self.lock:
            self.area = self._monitor()
            image, end = self._grab(), time.monotonic() + settle
            mark = self._mark(image)
            while time.monotonic() < end and not self.stop.wait(0.25):
                image = self._grab()
                before, mark = mark, self._mark(image)
                if not differs(before, mark):
                    break
            self.scale = min(1.0, WIDTH / image.width)
            size = (round(image.width * self.scale), round(image.height * self.scale))
            image = image.resize(size, 1) if size != image.size else image.copy()
            # Las capturas no traen el puntero: se dibuja para que la IA sepa dónde está.
            px, py = self.pointer()
            x, y = (px - self.area[0]) * self.scale, (py - self.area[1]) * self.scale
            ImageDraw.Draw(image).polygon([(x, y), (x, y + 17), (x + 4, y + 13), (x + 11, y + 12)], fill="black", outline="white")
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=80)
            return base64.b64encode(out.getvalue()).decode(), size, mark

    @staticmethod
    def _mark(image):
        return image.convert("L").resize((480, 270), 4)

    def real(self, x: float, y: float) -> tuple[int, int]:
        """De un punto de la imagen al punto de la pantalla."""
        ax, ay, w, h = self.area
        rx, ry = round(float(x) / self.scale), round(float(y) / self.scale)
        if not (0 <= rx <= w and 0 <= ry <= h):
            raise Friendly("Ese punto queda fuera de la pantalla.", "point")
        return ax + min(rx, w - 1), ay + min(ry, h - 1)

    def pointer(self) -> tuple[int, int]:
        p = self.root.query_pointer()
        return p.root_x, p.root_y

    # --- Ventanas ---

    def _describe(self, window) -> dict:
        from Xlib import error
        try:
            kind = window.get_wm_class() or ("", "")
            title = self._prop(window, "_NET_WM_NAME") or window.get_wm_name() or b""
            pid = self._prop(window, "_NET_WM_PID")
            g, at = window.get_geometry(), window.translate_coords(self.root, 0, 0)
        except error.XError:
            return {"id": 0, "title": "", "kind": "", "pid": 0, "center": (0, 0)}
        return {"id": window.id, "title": title.decode(errors="replace") if isinstance(title, bytes) else str(title),
                "kind": " ".join(kind).lower(), "pid": int(pid[0]) if pid is not None and len(pid) else 0,
                "center": (-at.x + g.width // 2, -at.y + g.height // 2)}

    def active(self) -> dict:
        found = self._prop(self.root, "_NET_ACTIVE_WINDOW")
        ident = int(found[0]) if found is not None and len(found) else 0
        if not ident:
            return {"id": 0, "title": "", "kind": "", "pid": 0, "center": (0, 0)}
        return self._describe(self.d.create_resource_object("window", ident))

    def under(self, x: int, y: int) -> dict:
        """La ventana de programa que hay en ese punto."""
        from Xlib import error
        window, found = self.root, {"id": 0, "title": "", "kind": "", "pid": 0, "center": (0, 0)}
        for _ in range(12):
            try:
                child = window.translate_coords(self.root, x, y).child
            except error.XError:
                break
            if not child:
                break
            window = child
            here = self._describe(window)
            if here["pid"] or here["kind"]:
                found = here
                if here["pid"]:
                    break
        return found

    def raise_window(self, ident: int) -> None:
        from Xlib import X
        from Xlib.protocol import event
        window = self.d.create_resource_object("window", ident)
        message = event.ClientMessage(window=window, client_type=self._atom("_NET_ACTIVE_WINDOW"), data=(32, [2, X.CurrentTime, 0, 0, 0]))
        self.root.send_event(message, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        self.d.sync()
        time.sleep(0.25)

    # --- Ratón ---

    def _fake(self, kind: int, detail: int = 0, x: int = 0, y: int = 0) -> None:
        from Xlib.ext import xtest
        xtest.fake_input(self.d, kind, detail, x=x, y=y)
        self.d.sync()

    def _pause(self, seconds: float) -> None:
        if self.stop.wait(seconds):
            raise Stopped

    def move(self, x: int, y: int) -> None:
        """Se desliza en vez de saltar: la persona ve adónde va y los menús reaccionan bien."""
        with self.lock:
            sx, sy = self.pointer()
            steps = max(1, min(14, int(max(abs(x - sx), abs(y - sy)) / 40)))
            for n in range(1, steps + 1):
                t = n / steps
                t = t * t * (3 - 2 * t)
                self._fake(MOVE, 0, round(sx + (x - sx) * t), round(sy + (y - sy) * t))
                self._pause(0.012)

    def click(self, x: int, y: int, button: str = "left", times: int = 1) -> None:
        with self.lock:
            self.move(x, y)
            self._pause(0.06)
            for _ in range(times):
                self._fake(BUTTON_DOWN, BUTTONS[button])
                time.sleep(0.04)
                self._fake(BUTTON_UP, BUTTONS[button])
                time.sleep(0.05)

    def drag(self, x1: int, y1: int, x2: int, y2: int) -> None:
        with self.lock:
            self.move(x1, y1)
            self._fake(BUTTON_DOWN, 1)
            try:
                self._pause(0.15)
                self.move(x2, y2)
                self._pause(0.15)
            finally:
                self._fake(BUTTON_UP, 1)

    def scroll(self, x: int, y: int, direction: str, amount: int) -> None:
        wheel = {"up": 4, "down": 5, "left": 6, "right": 7}[direction]
        with self.lock:
            self.move(x, y)
            for _ in range(max(1, min(20, amount))):
                self._fake(BUTTON_DOWN, wheel)
                self._fake(BUTTON_UP, wheel)
                self._pause(0.03)

    # --- Teclado ---

    def _table(self) -> tuple[int, list]:
        first = self.d.display.info.min_keycode
        return first, self.d.get_keyboard_mapping(first, self.d.display.info.max_keycode - first + 1)

    def _code(self, name: str) -> int:
        from Xlib import XK
        code = self.d.keysym_to_keycode(XK.string_to_keysym(name))
        if not code:
            raise Friendly("Tu teclado no tiene esa tecla.", "key")
        return code

    def _tap(self, code: int, shift: int = 0) -> None:
        if shift:
            self._fake(KEY_DOWN, shift)
        try:
            self._fake(KEY_DOWN, code)
            self._fake(KEY_UP, code)
        finally:
            if shift:
                self._fake(KEY_UP, shift)

    def press(self, names: list[str]) -> None:
        with self.lock:
            held = [self._code(n) for n in names if n in MODIFIERS]
            rest = [n for n in names if n not in MODIFIERS]
            down = []
            try:
                for code in held:
                    self._fake(KEY_DOWN, code)
                    down.append(code)
                for n in rest:
                    if len(n) == 1:
                        self._write(n, bool(held))
                    else:
                        self._tap(self._code(n))
            finally:
                for code in reversed(down):
                    self._fake(KEY_UP, code)

    def write(self, text: str) -> None:
        with self.lock:
            self._write(text)

    def _write(self, text: str, held: bool = False) -> None:
        """Teclea con la distribución que esté puesta. Lo que no tenga tecla directa (á, €, ह…) usa por un momento
        teclas que el teclado no emplea."""
        mask = self.root.query_pointer().mask
        group, caps = (mask >> 13) & 3, bool(mask & 2)
        first, table = self._table()
        shift = self._code("Shift_L")
        known: dict[int, tuple[int, int]] = {}
        spare = []
        for n, syms in enumerate(table):
            syms = list(syms)
            if not any(syms):
                spare.append(first + n)
                continue
            pair = syms[group * 2:group * 2 + 2]
            if not any(pair):
                pair = syms[:2]  # teclas que no cambian con la distribución
            for level, sym in enumerate(pair):
                if sym and sym not in known:
                    known[sym] = (first + n, level)
            # Una tecla con una sola letra da la mayúscula con Mayús.
            if len(pair) == 2 and pair[0] and not pair[1] and 0x61 <= pair[0] <= 0x7a:
                known.setdefault(pair[0] - 32, (first + n, 1))

        def symbol(c: str) -> int:
            if c in "\n\r":
                return 0xFF0D
            if c == "\t":
                return 0xFF09
            return ord(c) if 0x20 <= ord(c) <= 0xFF else 0x1000000 | ord(c)

        def direct(c: str) -> bool:
            # Una letra acentuada con tecla propia vale; con bloqueo de mayúsculas solo se confía en a-z.
            return symbol(c) in known and not (caps and c.isalpha() and not c.isascii())

        text = text.replace("\r\n", "\n")
        borrowed: list[int] = []
        try:
            start = 0
            while start < len(text):
                # Un tramo: hasta donde alcancen las teclas libres.
                extra: dict[str, int] = {}
                end = start
                while end < len(text):
                    c = text[end]
                    if not direct(c) and c not in extra:
                        if len(extra) == min(len(spare), 24):
                            break
                        extra[c] = spare[len(extra)]
                    end += 1
                if end == start:
                    raise Friendly("Tu teclado no deja escribir algunos de esos caracteres.", "key")
                for c, code in extra.items():
                    self.d.change_keyboard_mapping(code, [(symbol(c),) * 2])
                    if code not in borrowed:
                        borrowed.append(code)
                if extra:
                    self.d.sync()
                    self._pause(0.2)  # los programas tienen que enterarse del cambio
                for c in text[start:end]:
                    if self.stop.is_set():
                        raise Stopped
                    if c in extra:
                        self._tap(extra[c])
                    else:
                        code, level = known[symbol(c)]
                        if caps and c.isascii() and c.isalpha():
                            level = 1 - level
                        self._tap(code, shift if level and not held else 0)
                    time.sleep(0.012)
                if extra:
                    time.sleep(0.25)
                start = end
        finally:
            for code in borrowed:
                self.d.change_keyboard_mapping(code, [(0,) * 2])
            self.d.sync()


def differs(a, b) -> bool:
    """True si entre dos huellas cambió algo más que un cursor parpadeando."""
    from PIL import ImageChops
    return sum(ImageChops.difference(a, b).histogram()[24:]) > 14


def desk(stop: threading.Event | None = None) -> Desk:
    if config.PLATFORM == "windows":
        from .windows_desk import Desk as WindowsDesk
        return WindowsDesk(stop)
    return Desk(stop)
