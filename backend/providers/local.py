"""Todo dentro de este ordenador: Whisper para oír, Supertonic o Piper para hablar y llama.cpp para pensar."""
import asyncio
import io
import threading
import wave

from .. import config
from ..errors import Friendly
from ..services import packs
from . import register
from .base import CHAT, TRANSCRIBE, TTS, Audio, Provider
from .openai_compat import OpenAIBase

_whisper = None
_voices: dict = {}
_natural = None
_whisper_lock, _voice_lock = threading.Lock(), threading.Lock()


def _samples(wav: bytes):
    """WAV de 16 bits a muestras mono de 16 kHz, lo que espera Whisper."""
    import numpy as np
    try:
        with wave.open(io.BytesIO(wav)) as w:
            if w.getsampwidth() != 2:
                raise Friendly("El audio debe ser WAV de 16 bits.", "audio")
            rate, channels, raw = w.getframerate(), w.getnchannels(), w.readframes(w.getnframes())
    except (wave.Error, EOFError) as e:
        raise Friendly("El audio llegó dañado.", "audio") from e
    audio = np.frombuffer(raw, "<i2").reshape(-1, channels).mean(axis=1).astype("float32") / 32768
    if rate != 16000 and len(audio):
        audio = np.interp(np.arange(0, len(audio), rate / 16000), np.arange(len(audio)), audio).astype("float32")
    return audio


def _transcribe(wav: bytes, language: str, hint: str) -> str:
    global _whisper
    if config.PLATFORM == "android":
        from java import jclass
        base = next(packs.folder("hearing").glob("runtime/*/model.int8.onnx")).parent
        with _whisper_lock:
            return str(jclass("app.asistentec.Hearing").transcribe(str(base), wav)).strip()
    with _whisper_lock:
        if _whisper is None:
            from faster_whisper import WhisperModel
            _whisper = WhisperModel(str(packs.folder("hearing")), device="cpu", compute_type="int8")
        segments, _ = _whisper.transcribe(_samples(wav), language=language or None, beam_size=2,
                                          hotwords=hint or None, vad_filter=True,
                                          condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.8).strip()


def _speak_natural(text: str, language: str, voice: str) -> bytes:
    global _natural
    import numpy as np
    with _voice_lock:
        if _natural is None:
            from supertonic import TTS as Supertonic
            _natural = Supertonic(model_dir=packs.folder("voice-natural"), auto_download=False)
        _, unknown = _natural.model.text_processor.validate_text(text)
        text = "".join(" " if c in unknown else c for c in text).strip()
        if not any(c.isalnum() for c in text):
            samples = np.zeros(2000, "float32")
        else:
            audio, _ = _natural.synthesize(text, voice_style=_natural.get_voice_style(voice), lang=language)
            samples = audio[0] * min(4.0, 0.85 / max(float(abs(audio).max()), 1e-4))  # todas las voces, al mismo volumen
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(_natural.sample_rate)
            w.writeframes((samples * 32767).astype("<i2").tobytes())
        return out.getvalue()


def _speak(text: str, language: str) -> bytes:
    with _voice_lock:
        if language not in _voices:
            from piper_tts import PiperVoice
            _voices[language] = PiperVoice.load(next(packs.folder(f"voice-{language}").glob("*.onnx")))
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            _voices[language].synthesize_wav(text, w)
        return out.getvalue()


@register("local")
class Local(OpenAIBase):
    title = f"En este {'teléfono' if config.PLATFORM == 'android' else 'ordenador'}"
    capabilities = (CHAT, TRANSCRIBE, TTS)
    defaults = {CHAT: "Qwen2.5 1.5B", TRANSCRIBE: "Whisper small", TTS: "Piper"}

    is_local = True

    # Ordenadas de más aguda a más grave, según el tono medido en español.
    voices = {"F2": "Femenina, muy aguda", "F4": "Femenina, aguda", "F1": "Femenina, media", "F3": "Femenina, media grave", "F5": "Femenina, grave",
              "M1": "Masculina, aguda", "M4": "Masculina, media", "M3": "Masculina, media grave", "M2": "Masculina, grave", "M5": "Masculina, muy grave"}
    cast = {"dino": "F3", "robot": "M3", "fox": "M1", "panda": "M2", "penguin": "F2"}

    async def models(self):
        return [m for cap, m in self.defaults.items() if self.ready(cap)]

    def model(self, capability, chosen=""):
        return "oído propio" if capability == TRANSCRIBE and config.PLATFORM == "android" else super().model(capability, chosen)

    @staticmethod
    def ready(capability: str, language: str = "") -> bool:
        if capability == TTS:
            return packs.installed("voice-natural") or any(packs.installed(f"voice-{x}") for x in ([language] if language else ("es", "en", "hi")))
        return {CHAT: packs.installed("thinking"), TRANSCRIBE: packs.installed("hearing")}.get(capability, False)

    async def chat(self, messages, tools, model):
        port = await asyncio.to_thread(packs.start_llama)
        self.config = {**self.config, "base_url": f"http://127.0.0.1:{port}/v1"}
        async for chunk in super().chat(messages, tools, model):
            yield chunk

    async def transcribe(self, wav, language, model, hint=""):
        if not self.ready(TRANSCRIBE):
            raise Friendly("Falta descargar el paquete de oído.", "no_pack")
        return await asyncio.to_thread(_transcribe, wav, language, hint)

    async def speak(self, text, language, model, voice=""):
        if not self.ready(TTS, language):
            raise Friendly("Falta descargar la voz de ese idioma.", "no_pack")
        if packs.installed("voice-natural"):
            return Audio(await asyncio.to_thread(_speak_natural, text, language, voice if voice in self.voices else "F3"), "audio/wav")
        return Audio(await asyncio.to_thread(_speak, text, language), "audio/wav")

    embed = Provider.embed
