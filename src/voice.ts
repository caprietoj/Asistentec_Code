// Micrófono, detección de frases y reproducción. No sabe nada de IA: entrega audio y lo reproduce.

const RATE = 16000;
const WORKLET = `registerProcessor("tap", class extends AudioWorkletProcessor {
  process([input]) { if (input[0]) this.port.postMessage(input[0].slice()); return true; }
});`;

export function wav(chunks: Float32Array[]): Blob {
  const size = chunks.reduce((n, c) => n + c.length, 0);
  const view = new DataView(new ArrayBuffer(44 + size * 2));
  const text = (at: number, s: string) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + size * 2, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, RATE, true);
  view.setUint32(28, RATE * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, size * 2, true);
  let at = 44;
  for (const c of chunks) for (const s of c) {
    view.setInt16(at, Math.max(-1, Math.min(1, s)) * 32767, true);
    at += 2;
  }
  return new Blob([view.buffer], { type: "audio/wav" });
}

export const level = { value: 0 }; // lo que dibuja el hilo de voz: 0 en silencio, 1 a pleno volumen

export interface EarOptions {
  onPhrase(audio: Blob): void;
  silence?: number; // segundos de silencio que cierran una frase
  longest?: number; // segundos máximos por frase
}

/** Escucha y corta por frases según el volumen, adaptándose al ruido de la habitación. */
export class Ear {
  private context?: AudioContext;
  private stream?: MediaStream;
  private closed = false;
  private phrase: Float32Array[] = [];
  private before: Float32Array[] = [];
  private noise = 0.004;
  private loud = 0;
  private quiet = 0;
  private length = 0;
  muted = false;

  constructor(private options: EarOptions) {}

  async start(): Promise<void> {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    if (this.closed) return this.stop();
    this.context = new AudioContext({ sampleRate: RATE });
    const url = URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" }));
    await this.context.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);
    if (this.closed) return this.stop();
    const node = new AudioWorkletNode(this.context, "tap", { numberOfOutputs: 0 });
    node.port.onmessage = (e) => this.hear(e.data);
    this.context.createMediaStreamSource(this.stream).connect(node);
  }

  /** Cierra el micrófono. Con flush, entrega lo que se estaba diciendo. */
  stop(flush = false): void {
    this.closed = true;
    if (flush && this.phrase.length && this.loud > 0.2) this.emit();
    this.stream?.getTracks().forEach((t) => t.stop());
    if (this.context?.state !== "closed") this.context?.close();
    level.value = 0;
  }

  get midPhrase(): boolean {
    return this.phrase.length > 0;
  }

  private hear(chunk: Float32Array): void {
    if (this.closed) return;
    if (this.muted) {
      this.phrase = [];
      this.before = [];
      return;
    }
    const seconds = chunk.length / RATE;
    const rms = Math.sqrt(chunk.reduce((n, s) => n + s * s, 0) / chunk.length);
    const speaking = rms > Math.max(0.01, this.noise * 3);
    level.value = Math.max(level.value * 0.9, Math.min(1, rms * 9));
    if (!speaking) this.noise = this.noise * 0.995 + rms * 0.005;

    if (!this.phrase.length) {
      this.before.push(chunk);
      if (this.before.length * seconds > 0.4) this.before.shift();
      if (!speaking) return;
      this.phrase = this.before;
      this.before = [];
      this.loud = this.quiet = 0;
      this.length = 0;
    } else {
      this.phrase.push(chunk);
    }
    this.length += seconds;
    if (speaking) {
      this.loud += seconds;
      this.quiet = 0;
    } else {
      this.quiet += seconds;
    }
    if (this.quiet > (this.options.silence ?? 0.9) || this.length > (this.options.longest ?? 28)) {
      if (this.loud > 0.2) this.emit();
      else this.phrase = [];
    }
  }

  private emit(): void {
    const audio = wav(this.phrase);
    this.phrase = [];
    this.options.onPhrase(audio);
  }
}

let playing: { stop(): void } | null = null;

export function hush(): void {
  playing?.stop();
}

export async function play(audio: Blob): Promise<void> {
  hush();
  const context = new AudioContext();
  try {
    const buffer = await context.decodeAudioData(await audio.arrayBuffer());
    const source = context.createBufferSource();
    const meter = context.createAnalyser();
    source.buffer = buffer;
    source.connect(meter).connect(context.destination);
    const samples = new Float32Array(meter.fftSize);
    let frame = 0;
    const measure = () => {
      meter.getFloatTimeDomainData(samples);
      level.value = Math.min(1, Math.sqrt(samples.reduce((n, s) => n + s * s, 0) / samples.length) * 5);
      frame = requestAnimationFrame(measure);
    };
    await new Promise<void>((done) => {
      const me = { stop: () => { source.stop(); done(); } };
      playing = me;
      source.onended = () => done();
      source.start();
      measure();
    });
    cancelAnimationFrame(frame);
  } finally {
    playing = null;
    level.value = 0;
    context.close();
  }
}

/** Voz del propio sistema, si la hay para ese idioma. Devuelve false cuando no existe. */
export function systemVoice(text: string, language: string): Promise<boolean> {
  const { say, unsay } = window.asistentec;
  if (say) {
    playing = { stop: () => { unsay?.(); } };
    return say(text, language).finally(() => (playing = null));
  }
  const voice = speechSynthesis.getVoices().find((v) => v.lang.toLowerCase().startsWith(language));
  if (!voice) return Promise.resolve(false);
  return new Promise((done) => {
    const said = new SpeechSynthesisUtterance(text);
    said.voice = voice;
    said.lang = voice.lang;
    const end = () => { playing = null; done(true); };
    said.onend = said.onerror = end;
    playing = { stop: () => { speechSynthesis.cancel(); end(); } };
    speechSynthesis.speak(said);
  });
}

/** Quita el formato para que no se lean asteriscos ni direcciones. */
export function speakable(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, " ")
    .replace(/^#+\s*|^\s*[-*]\s+/gm, "")
    .replace(/[*_`#>|]/g, "")
    .replace(/[\u{1F000}-\u{1FFFF}\u2600-\u27BF]/gu, "")
    .replace(/\s+/g, " ")
    .trim();
}

const fold = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

function distance(a: string, b: string): number {
  let row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const next = [i];
    for (let j = 1; j <= b.length; j++)
      next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    row = next;
  }
  return row[b.length];
}

/** Si la frase empieza llamando al asistente, devuelve lo que viene después; si no, null. */
export function afterName(phrase: string, name: string): string | null {
  const words = phrase.trim().split(/\s+/);
  const parts = name.trim().split(/\s+/).length;
  const target = fold(name).replace(/[^\p{L}\p{N}]/gu, "");
  for (let i = 0; i < Math.min(3, words.length); i++) {
    const heard = fold(words.slice(i, i + parts).join("")).replace(/[^\p{L}\p{N}]/gu, "");
    if (heard && distance(heard, target) <= (target.length > 4 ? 1 : 0))
      return words.slice(i + parts).join(" ").replace(/^[\s,.:;!¡¿?-]+(?=\p{L})/u, "");
  }
  return null;
}

export function micError(e: unknown): string {
  const name = e instanceof DOMException ? e.name : "";
  if (name === "NotFoundError") return "No encuentro ningún micrófono conectado.";
  if (name === "NotReadableError") return "Otra aplicación está usando el micrófono.";
  return "No se pudo abrir el micrófono.";
}

export async function cameraFrame(video: HTMLVideoElement): Promise<string> {
  const scale = Math.min(1, 1280 / video.videoWidth);
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth * scale;
  canvas.height = video.videoHeight * scale;
  canvas.getContext("2d")!.drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.85).split(",")[1];
}

/** Abre la cámara un instante, toma una imagen y la cierra. */
export async function snapshot(): Promise<string> {
  const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 1280 } });
  try {
    const video = document.createElement("video");
    video.srcObject = stream;
    video.muted = true;
    await video.play();
    await new Promise((r) => setTimeout(r, 600)); // la exposición tarda un poco en ajustarse
    return await cameraFrame(video);
  } finally {
    stream.getTracks().forEach((t) => t.stop());
  }
}
