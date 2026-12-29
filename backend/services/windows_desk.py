"""El escritorio de Windows: programas, ventanas, ratón y teclado, con las funciones del propio sistema."""
import ctypes
import os
import time
from ctypes import wintypes as w
from pathlib import Path

from ..errors import Friendly
from . import screen

user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
user.GetForegroundWindow.restype = user.WindowFromPoint.restype = user.GetAncestor.restype = w.HWND
user.WindowFromPoint.argtypes = [w.POINT]
user.GetAncestor.argtypes = [w.HWND, w.UINT]
for _name in ("GetWindowTextLengthW", "IsWindowVisible", "IsIconic", "SetForegroundWindow", "GetKeyState"):
    getattr(user, _name).argtypes = [w.HWND] if _name != "GetKeyState" else [ctypes.c_int]
user.GetWindowTextW.argtypes = user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
user.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
kernel.OpenProcess.restype = w.HANDLE
kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel.CloseHandle.argtypes = [w.HANDLE]
kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]


class _Mouse(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]


class _Key(ctypes.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]


class _Either(ctypes.Union):
    _fields_ = [("mouse", _Mouse), ("key", _Key)]


class _Input(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _Either)]


user.SendInput.argtypes = [w.UINT, ctypes.POINTER(_Input), ctypes.c_int]


def _send(item: _Input) -> None:
    if not user.SendInput(1, ctypes.byref(item), ctypes.sizeof(_Input)):
        raise Friendly("Windows no me deja manejar esa ventana. Suele pasar con programas abiertos como administrador.", "display", 409)


# --- Programas y ventanas ---


def apps() -> list[dict]:
    """Los accesos directos del menú Inicio."""
    found = {}
    for base in (os.environ.get("APPDATA"), os.environ.get("PROGRAMDATA")):
        folder = Path(base or ".") / "Microsoft/Windows/Start Menu/Programs"
        for file in sorted(folder.rglob("*.lnk")) if base and folder.is_dir() else ():
            if not file.stem.lower().startswith(("uninstall", "desinstalar")):
                found.setdefault(file.stem.lower(), {"id": str(file), "name": file.stem, "names": [file.stem], "exec": str(file), "terminal": False})
    for name, exe in (("Bloc de notas", "notepad.exe"), ("Calculadora", "calc.exe"), ("Paint", "mspaint.exe"), ("Explorador de archivos", "explorer.exe")):
        found.setdefault(name.lower(), {"id": exe, "name": name, "names": [name, exe.removesuffix(".exe")], "exec": exe, "terminal": False})
    return sorted(found.values(), key=lambda a: a["name"].lower())


def launch(target: str) -> None:
    try:
        os.startfile(target)  # type: ignore[attr-defined]
    except OSError as e:
        raise Friendly("No se pudo abrir.", "launch", 500) from e


def _text(read, window, size=512) -> str:
    out = ctypes.create_unicode_buffer(size)
    read(window, out, size)
    return out.value


def windows() -> list[dict]:
    out = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(window, _):
        title = _text(user.GetWindowTextW, window)
        if title and user.IsWindowVisible(window) and _text(user.GetClassNameW, window) not in ("Progman", "Shell_TrayWnd"):
            out.append({"id": str(window), "title": title})
        return True
    user.EnumWindows(each, 0)
    return out


def activate(ident) -> None:
    window = int(ident)
    if user.IsIconic(window):
        user.ShowWindow(window, 9)  # SW_RESTORE
    # Windows solo deja cambiar la ventana activa a quien comparte entrada con la que está delante.
    mine, front = kernel.GetCurrentThreadId(), user.GetWindowThreadProcessId(user.GetForegroundWindow(), None)
    joined = bool(front) and front != mine and user.AttachThreadInput(mine, front, True)
    try:
        user.SetForegroundWindow(window)
    finally:
        if joined:
            user.AttachThreadInput(mine, front, False)


def shut(ident) -> None:
    user.PostMessageW(int(ident), 0x0010, 0, 0)  # WM_CLOSE: pregunta antes si hay algo sin guardar


# --- Ratón y teclado ---

VK = {"Return": 0x0D, "Escape": 0x1B, "Tab": 0x09, "space": 0x20, "BackSpace": 0x08, "Delete": 0x2E, "Insert": 0x2D, "Up": 0x26, "Down": 0x28,
      "Left": 0x25, "Right": 0x27, "Home": 0x24, "End": 0x23, "Prior": 0x21, "Next": 0x22, "Control_L": 0xA2, "Alt_L": 0xA4, "Shift_L": 0xA0,
      "Super_L": 0x5B, "Menu": 0x5D, **{f"F{n}": 0x6F + n for n in range(1, 13)}}
EXTENDED = {0x2E, 0x2D, 0x26, 0x28, 0x25, 0x27, 0x24, 0x23, 0x21, 0x22, 0x5B, 0x5D}
MOUSE = {(screen.BUTTON_DOWN, 1): (2, 0), (screen.BUTTON_UP, 1): (4, 0), (screen.BUTTON_DOWN, 3): (8, 0), (screen.BUTTON_UP, 3): (16, 0),
         (screen.BUTTON_DOWN, 2): (32, 0), (screen.BUTTON_UP, 2): (64, 0), (screen.BUTTON_DOWN, 4): (0x800, 120), (screen.BUTTON_DOWN, 5): (0x800, -120),
         (screen.BUTTON_DOWN, 6): (0x1000, -120), (screen.BUTTON_DOWN, 7): (0x1000, 120)}


class Desk(screen.Desk):
    def _open(self) -> None:
        user.SetProcessDPIAware()  # sin esto, con la pantalla ampliada los puntos no coinciden

    def close(self) -> None:
        pass

    def _monitor(self) -> tuple[int, int, int, int]:
        return 0, 0, user.GetSystemMetrics(0), user.GetSystemMetrics(1)  # la pantalla principal

    def _grab(self):
        from PIL import ImageGrab
        try:
            return ImageGrab.grab()
        except OSError as e:
            raise Friendly("Windows no permitió capturar la pantalla.", "display", 500) from e

    def pointer(self) -> tuple[int, int]:
        p = w.POINT()
        user.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def _describe(self, window) -> dict:
        if not window:
            return {"id": 0, "title": "", "kind": "", "pid": 0, "center": (0, 0)}
        pid, box, exe, size = w.DWORD(), w.RECT(), ctypes.create_unicode_buffer(512), w.DWORD(512)
        user.GetWindowThreadProcessId(window, ctypes.byref(pid))
        user.GetWindowRect(window, ctypes.byref(box))
        process = kernel.OpenProcess(0x1000, False, pid.value)
        if process:
            kernel.QueryFullProcessImageNameW(process, 0, exe, ctypes.byref(size))
            kernel.CloseHandle(process)
        kind = f"{_text(user.GetClassNameW, window)} {exe.value.replace('/', chr(92)).rsplit(chr(92), 1)[-1]}"
        return {"id": int(window), "title": _text(user.GetWindowTextW, window), "kind": kind.lower(), "pid": pid.value,
                "center": ((box.left + box.right) // 2, (box.top + box.bottom) // 2)}

    def active(self) -> dict:
        return self._describe(user.GetForegroundWindow())

    def under(self, x: int, y: int) -> dict:
        window = user.WindowFromPoint(w.POINT(x, y))
        return self._describe(user.GetAncestor(window, 2) if window else None)

    def raise_window(self, ident: int) -> None:
        activate(ident)
        time.sleep(0.25)

    def _fake(self, kind: int, detail: int = 0, x: int = 0, y: int = 0) -> None:
        if kind == screen.MOVE:
            user.SetCursorPos(x, y)
        elif kind in (screen.KEY_DOWN, screen.KEY_UP):
            flags = (2 if kind == screen.KEY_UP else 0) | (1 if detail in EXTENDED else 0)
            _send(_Input(1, _Either(key=_Key(detail, user.MapVirtualKeyW(detail, 0), flags, 0, 0))))
        elif (kind, detail) in MOUSE:
            flags, data = MOUSE[kind, detail]
            _send(_Input(0, _Either(mouse=_Mouse(0, 0, data & 0xFFFFFFFF, flags, 0, 0))))

    def _code(self, name: str) -> int:
        if name not in VK:
            raise Friendly("Tu teclado no tiene esa tecla.", "key")
        return VK[name]

    def _write(self, text: str, held: bool = False) -> None:
        for c in text.replace("\r\n", "\n"):
            if self.stop.is_set():
                raise screen.Stopped
            if c in "\n\t":
                self._tap(VK["Return" if c == "\n" else "Tab"])
            elif held:  # en un atajo cuenta la tecla, no el carácter
                self._tap(user.VkKeyScanW(ord(c)) & 0xFF)
            else:
                data = c.encode("utf-16-le")
                units = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
                for flags in (4, 6):  # KEYEVENTF_UNICODE: escribe el carácter sea cual sea el teclado
                    for unit in units:
                        _send(_Input(1, _Either(key=_Key(0, unit, flags, 0, 0))))
            time.sleep(0.012)
