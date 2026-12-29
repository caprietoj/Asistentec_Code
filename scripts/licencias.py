"""Escribe docs/LICENCIAS.md con las piezas de otros que van dentro de los instaladores.

Uso: build/runtime/builder/bin/python3 scripts/licencias.py
"""
import importlib.metadata as metadata
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
found = {}
for site in (*root.glob("build/runtime/linux/lib/python3*/site-packages"), root / "build/runtime/windows/Lib/site-packages"):
    for d in metadata.distributions(path=[str(site)]):
        m = d.metadata
        text = m.get("License-Expression") or next((c.split(" :: ")[-1] for c in m.get_all("Classifier", []) if c.startswith("License ::")), "") \
            or (m.get("License") or "").split("\n")[0][:60] or "Ver su página"
        found[m["Name"].lower()] = (m["Name"], d.version, text.replace("|", "/"))

web = []
for name in json.loads((root / "package.json").read_text("utf-8"))["dependencies"]:
    p = json.loads((root / "node_modules" / name / "package.json").read_text("utf-8"))
    web.append((p["name"], p["version"], p.get("license", "Ver su página")))
electron = json.loads((root / "node_modules/electron/package.json").read_text("utf-8"))
web.append(("electron", electron["version"], "MIT; incluye Chromium (ver LICENSES.chromium.html)"))


def table(rows):
    return "\n".join(["| Pieza | Versión | Licencia |", "| --- | --- | --- |", *(f"| {a} | {b} | {c} |" for a, b, c in sorted(rows, key=lambda r: r[0].lower()))])


(root / "docs/LICENCIAS.md").write_text(f"""# Piezas de otros proyectos

Asistentec usa estas piezas. Cada una conserva su licencia y sus avisos. En los instaladores, los textos completos están en la carpeta
de cada biblioteca (`runtime/…/site-packages/*.dist-info`).

## Motor

{table(found.values())}

Python 3.14, con licencia PSF, en la compilación de python-build-standalone.

## Ventana

{table(web)}

## Android

| Pieza | Licencia |
| --- | --- |
| Chaquopy | MIT |
| AndroidX WebKit, Activity | Apache-2.0 |
| sherpa-onnx (con onnxruntime) | Apache-2.0; onnxruntime, MIT |

## Se descargan aparte, solo si la persona lo pide

| Pieza | Licencia |
| --- | --- |
| Whisper small (modelo) | MIT |
| Oído propio del teléfono (modelo NeMo FastConformer CTC en-de-es-fr, de NVIDIA, convertido por sherpa-onnx) | CC-BY-4.0 |
| Programa de OpenCode | MIT |
| Supertonic 3 (modelo) | OpenRAIL-M: permite uso comercial, con usos prohibidos |
| Qwen2.5 1.5B Instruct (modelo) | Apache-2.0 |
| llama.cpp | MIT |
""", "utf-8")
print(len(found), "bibliotecas y", len(web), "de la ventana")
print("Con copyleft:", [r for r in found.values() if "GPL" in r[2].upper()])
