"""Lo que el teléfono deja hacer con otras aplicaciones: verlas y abrirlas."""
from java import jclass  # lo aporta Android al arrancar el motor dentro de la app

from ..errors import Friendly

Intent, Uri = jclass("android.content.Intent"), jclass("android.net.Uri")


def _context():
    return jclass("com.chaquo.python.Python").getPlatform().getApplication()


def apps() -> list[dict]:
    manager = _context().getPackageManager()
    wanted = Intent(Intent.ACTION_MAIN)
    wanted.addCategory(Intent.CATEGORY_LAUNCHER)
    found = []
    for item in manager.queryIntentActivities(wanted, 0).toArray():
        name, package = str(item.loadLabel(manager)), str(item.activityInfo.packageName)
        found.append({"id": package, "name": name, "names": [name], "exec": package, "terminal": False})
    return sorted(found, key=lambda a: a["name"].lower())


def _start(intent) -> None:
    intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    try:
        _context().startActivity(intent)
    except Exception as e:  # llega como excepción de Java
        raise Friendly("No se pudo abrir.", "launch", 500) from e


def launch(target: str) -> None:
    if target.startswith(("https://", "http://")):
        return _start(Intent(Intent.ACTION_VIEW, Uri.parse(target)))
    intent = _context().getPackageManager().getLaunchIntentForPackage(target)
    if intent is None:
        raise Friendly("Esa aplicación no se puede abrir desde aquí.", "launch", 409)
    _start(intent)
