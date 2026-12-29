"""Paquetes para funcionar sin internet: se descargan una vez, se comprueban y se quedan en el ordenador."""
import atexit
import ctypes
import hashlib
import os
import shutil
import signal
import socket
import subprocess
import tarfile
import threading
import time
import zipfile
from pathlib import Path

import httpx

from .. import config, db
from ..errors import Friendly

HF = "https://huggingface.co"
NATURAL = HF + "/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323"
VOICE = HF + "/rhasspy/piper-voices/resolve/main"
WHISPER = HF + "/Systran/faster-whisper-small/resolve/main"

# Versión fijada, con su huella publicada.
LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b13774/llama-b13774-bin-"
LLAMA_URL, LLAMA_SHA = {
    "linux": (LLAMA + "ubuntu-x64.tar.gz", "3f7482989272498f94dd3759f2fd598a26a870082182c38808f1c4467baf80da"),
    "windows": (LLAMA + "win-cpu-x64.zip", "90e0a1b057f81dede63ac31f82303a29510fca85ab6d0c5c428aa600c05405e7"),
}.get(config.PLATFORM, ("", ""))


# El programa oficial de OpenCode, que hace falta para GitHub Copilot. También con versión fijada y huella publicada.
OPENCODE = "https://github.com/anomalyco/opencode/releases/download/v2.7.0/opencode-"
OPENCODE_URL, OPENCODE_SHA = {
    "linux": (OPENCODE + "linux-x64-baseline.tar.gz", "da3079ad0a80fa2c4c751ac5a14e1d6f7877f2529cbc417a039fe563e7171c60"),
    "windows": (OPENCODE + "windows-x64-baseline.zip", "1f908035437f885563af1c1613b9f23d6bb88b10ce758acf3b1bc6666700b469"),
}.get(config.PLATFORM, ("", ""))
# El oído del teléfono, para cuando el suyo no funciona: español e inglés, sin internet.
EAR = "sherpa-onnx-nemo-fast-conformer-ctc-en-de-es-fr-14288-int8"


def _voice(path: str) -> list[tuple[str, str]]:
    return [(f"{VOICE}/{path}.onnx", ""), (f"{VOICE}/{path}.onnx.json", "")]


PACKS = {
    "hearing": {"title": "Oído", "detail": "Entiende lo que dices sin enviar tu voz a nadie (Whisper small).",
                "mb": 487, "files": [(f"{WHISPER}/{f}", "") for f in
                                     ("config.json", "tokenizer.json", "vocabulary.txt", "model.bin")]},
    "voice-natural": {"title": "Voces naturales", "detail": "Diez voces en español, inglés y hindi (Supertonic 3). Las recomendadas.",
                      "mb": 402, "root": NATURAL, "files": [(f"{NATURAL}/{f}", "") for f in (
                          "onnx/tts.json", "onnx/unicode_indexer.json", "onnx/duration_predictor.onnx", "onnx/text_encoder.onnx",
                          "onnx/vector_estimator.onnx", "onnx/vocoder.onnx", *(f"voice_styles/{s}{n}.json" for s in "FM" for n in range(1, 6)))]},
    "voice-es": {"title": "Voz ligera en español", "detail": "Ocupa poco, pero suena más robótica (Piper).",
                 "mb": 63, "files": _voice("es/es_ES/davefx/medium/es_ES-davefx-medium")},
    "voice-en": {"title": "Voz ligera en inglés", "detail": "Ocupa poco, pero suena más robótica (Piper).",
                 "mb": 64, "files": _voice("en/en_US/ljspeech/medium/en_US-ljspeech-medium")},
    "voice-hi": {"title": "Voz ligera en hindi", "detail": "Ocupa poco, pero suena más robótica (Piper).",
                 "mb": 64, "files": _voice("hi/hi_IN/pratham/medium/hi_IN-pratham-medium")},
    "thinking": {"title": "Pensamiento", "detail": "Conversa sin internet con un modelo pequeño (Qwen2.5 1.5B). "
                                                  "Es más limitado que Gemini o ChatGPT.",
                 "mb": 1142, "files": [
                     (LLAMA_URL, LLAMA_SHA),
                     (f"{HF}/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf", "")]},
    "opencode": {"title": "Programa de OpenCode", "detail": "", "mb": 133, "hidden": True, "files": [(OPENCODE_URL, OPENCODE_SHA)]},
}
if config.PLATFORM == "android":
    PACKS = {"hearing": {"title": "Oído propio", "detail": "Te entiende en español y en inglés aunque el reconocimiento de voz del teléfono no funcione, y sin enviar tu voz a nadie.",
                         "mb": 103, "files": [(f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{EAR}.tar.bz2",
                                               "ea7434ecff117272a70b8a60b70cfc2f04b9b07553aa0ecb91065b69c7b91ec5")]}}

# Solo se ofrecen los que tienen con qué funcionar: Piper no va en la versión que se comparte.
NEEDS = {"hearing": "faster_whisper", "voice-natural": "supertonic", "voice-es": "piper_tts", "voice-en": "piper_tts", "voice-hi": "piper_tts"}
PACKS = {k: p for k, p in PACKS.items() if config.PLATFORM == "android" or (config.has(NEEDS[k]) if k in NEEDS else LLAMA_URL)}

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def folder(pack: str) -> Path:
    return config.MODELS_DIR / pack


def installed(pack: str) -> bool:
    return pack in PACKS and (folder(pack) / ".ready").exists()


def status() -> list[dict]:
    return [{"id": k, "title": p["title"], "detail": p["detail"], "mb": p["mb"], "installed": installed(k),
             "job": _jobs.get(k)} for k, p in PACKS.items() if not p.get("hidden")]


def install(pack: str) -> None:
    if pack not in PACKS:
        raise Friendly("Ese paquete no existe.", "missing", 404)
    if db.settings()["offline"]:
        raise Friendly("El modo sin internet está activado. Apágalo un momento para descargar.", "offline")
    if shutil.disk_usage(config.DATA_DIR).free < PACKS[pack]["mb"] * 2_000_000:
        raise Friendly("No hay espacio libre suficiente en el disco para esta descarga.", "disk")
    with _jobs_lock:
        if installed(pack) or (_jobs.get(pack) or {}).get("state") == "running":
            return
        _jobs[pack] = {"state": "running", "done": 0, "error": ""}
    threading.Thread(target=_work, args=(pack,), daemon=True).start()


def job(pack: str) -> dict | None:
    return _jobs.get(pack)


def cancel(pack: str) -> None:
    job = _jobs.get(pack)
    if job and job["state"] == "running":
        job["state"] = "cancelling"


class _Cancelled(Exception):
    pass


def _work(pack: str) -> None:
    job, target = _jobs[pack], folder(pack)
    try:
        target.mkdir(parents=True, exist_ok=True)
        for url, sha in PACKS[pack]["files"]:
            root = PACKS[pack].get("root")
            file = target / (url.removeprefix(root + "/") if root else url.rsplit("/", 1)[1])
            file.parent.mkdir(exist_ok=True)
            if not file.exists():
                _download(url, sha, file, job)
            else:
                job["done"] += file.stat().st_size
            if ".tar." in file.name and not (target / "runtime").exists():
                with tarfile.open(file) as tar:
                    tar.extractall(target / "runtime", filter="data")
            if file.suffix == ".zip" and not (target / "runtime").exists():
                with zipfile.ZipFile(file) as z:
                    z.extractall(target / "runtime")
            if PACKS[pack].get("hidden") or ".tar.bz2" in file.name:
                file.unlink()  # ya está desplegado: ocuparía el doble
        (target / ".ready").touch()
        job["state"] = "done"
    except _Cancelled:
        _jobs.pop(pack, None)
    except httpx.HTTPError:
        job.update(state="failed", error="Se cortó la conexión. Vuelve a intentarlo: continuará donde se quedó.")
    except Exception as e:
        job.update(state="failed", error=str(e))


def _download(url: str, sha: str, file: Path, job: dict) -> None:
    part = file.with_name(file.name + ".part")
    digest, have = hashlib.sha256(), 0
    if part.exists():
        with part.open("rb") as f:
            while block := f.read(1 << 20):
                digest.update(block)
                have += len(block)
    if not sha and "huggingface.co" in url:
        # Los archivos grandes publican su SHA-256 en esta cabecera.
        etag = httpx.head(url, timeout=30, follow_redirects=False).headers.get("x-linked-etag", "").strip('"')
        sha = etag if len(etag) == 64 else ""
    headers = {"Range": f"bytes={have}-"} if have else {}
    with httpx.stream("GET", url, headers=headers, timeout=60, follow_redirects=True) as r:
        if r.status_code == 200 and have:
            digest, have = hashlib.sha256(), 0
        elif r.status_code != 416:
            r.raise_for_status()
        job["done"] += have
        if r.status_code != 416:
            with part.open("ab" if have else "wb") as f:
                for block in r.iter_bytes(1 << 18):
                    if job["state"] == "cancelling":
                        raise _Cancelled
                    f.write(block)
                    digest.update(block)
                    job["done"] += len(block)
    if sha and digest.hexdigest() != sha:
        part.unlink()
        raise RuntimeError("La descarga llegó dañada y se descartó. Vuelve a intentarlo.")
    part.rename(file)


# --- Servidor de llama.cpp, encendido solo cuando hace falta ---

_llama: subprocess.Popen | None = None
_llama_port = 0
_llama_lock = threading.Lock()


def _die_with_parent() -> None:
    ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


def start_llama() -> int:
    global _llama, _llama_port
    with _llama_lock:
        if _llama and _llama.poll() is None:
            return _llama_port
        if not installed("thinking"):
            raise Friendly("Falta descargar el paquete de pensamiento.", "no_pack")
        base = folder("thinking")
        server = next(f for f in base.glob("runtime/**/llama-server*") if f.stem == "llama-server" and f.suffix in ("", ".exe"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            _llama_port = s.getsockname()[1]
        env = {**os.environ, "LD_LIBRARY_PATH": str(server.parent)}
        with (config.DATA_DIR / "llama.log").open("w") as log:
            _llama = subprocess.Popen(
                [str(server), "-m", str(next(base.glob("*.gguf"))), "--host", "127.0.0.1",
                 "--port", str(_llama_port), "--jinja", "-c", "8192", "-np", "1"],
                env=env, stdout=log, stderr=log, preexec_fn=None if os.name == "nt" else _die_with_parent)
        for _ in range(240):
            if _llama.poll() is not None:
                break
            try:
                if httpx.get(f"http://127.0.0.1:{_llama_port}/health", timeout=2).status_code == 200:
                    return _llama_port
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        stop_llama()
        raise Friendly("El modelo incluido no pudo arrancar en este ordenador.", "llama", 500)


def stop_llama() -> None:
    global _llama
    if _llama and _llama.poll() is None:
        _llama.terminate()
    _llama = None


atexit.register(stop_llama)
