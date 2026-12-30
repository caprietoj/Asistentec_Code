export type Capability = "chat" | "vision" | "transcribe" | "tts" | "embed";
export type Language = "es" | "en" | "hi";
export type Character = "dino" | "robot" | "fox" | "panda" | "penguin";
export type Theme = "noche" | "dia" | "volcan" | "grafito";

export interface Settings {
  assistant_name: string;
  person_name: string;
  character: Character;
  voices: Record<string, string>;
  theme: Theme;
  language: Language;
  speak_replies: boolean;
  keep_listening: boolean;
  wake_word: boolean;
  offline: boolean;
  screen_control: boolean;
  /** Hace lo delicado sin preguntar cada vez. */
  trust: boolean;
  /** Abre la sesión bloqueada para una orden del teléfono. */
  unlock: boolean;
  run_in_background: boolean;
  remote: boolean;
  folders: string[];
  routes: Partial<Record<Capability, { provider: string; model: string }>>;
  watch_emails: string[];
  onboarded: boolean;
}

export interface State {
  settings: Settings;
  ready: Record<Capability, { by: string; model: string; local: boolean } | null>;
  desktop: { platform: string; session: string; windows: boolean; typing: boolean; x11: boolean };
  keys: "keyring" | "file";
  natural_voice: boolean;
  /** Versión empaquetada para compartir: no enseña el plan de trabajo. */
  shared: boolean;
  data: string;
}

export interface Task { id: number; title: string; due: string | null; repeat: string; done: number }
export interface Note { id: number; title: string; body: string; updated: string }
export interface Card { id: string; tool: string; title: string; detail: string; hint?: string }
export interface Alert { id: number; kind: string; title: string; detail: string; created: string }

/** Los pasos de un encargo largo. */
export interface Step { step: string; state: "pending" | "doing" | "done" | "skipped" }
export const missing = (plan?: Step[]) => plan?.filter((s) => s.state === "pending" || s.state === "doing") ?? [];
/** «Paso 2 de 5», o vacío si no hay plan o ya está todo. */
export function progress(plan?: Step[]): string {
  const next = missing(plan)[0];
  return next ? `Paso ${plan!.indexOf(next) + 1} de ${plan!.length}` : "";
}

/** Una tarea en la que maneja el ratón y el teclado. */
export interface Job {
  ident: number;
  task: string;
  by: string;
  state: "starting" | "running" | "confirm" | "ask" | "paused" | "done" | "failed" | "stopped";
  doing: string;
  question: string;
  detail: string;
  summary: string;
  side: "left" | "right";
  step: number;
  log: string[];
  plan?: Step[];
}
/** La misma tarea vista desde el teléfono, con la última captura si es nueva. */
export type FarJob = Job & { frame: number; view: string };

/** El ordenador, visto desde el teléfono unido. */
export interface MyPc { pc: string; address: string; /** Se puede encender desde aquí. */ wakes: boolean }
export interface Hello { pc: string; assistant: string; character: Character; ai: boolean; screen: boolean; job: Job | null; wakes?: boolean; locked?: boolean; opens?: boolean; /** Sabe descansar sin dejar de atender. */ rests?: boolean }
/** Si este ordenador se puede encender a distancia, y si sabe abrir su sesión. */
export interface Power { wake: "on" | "off" | "wifi" | "none"; opens: boolean; /** Si la BIOS ofrece encenderlo por la red estando apagado; vacío, no se sabe. */ bios: "yes" | "no" | ""; locked: boolean }

/** Los teléfonos, vistos desde el ordenador. */
export interface LinkState {
  on: boolean;
  port: number;
  default_port: boolean;
  addresses: string[];
  devices: { id: string; name: string; created: string; seen: string; /** Ya sabe encender este ordenador. */ wakes: boolean }[];
  pairing: { code: string; label: string; seconds: number } | null;
}

export const over = (j: Job) => ["done", "failed", "stopped"].includes(j.state);

export interface Bridge {
  platform: "linux" | "windows" | "android";
  backend(): Promise<{ port: number; token: string } | { error: string }>;
  captureScreen(): Promise<string | null>;
  pickFolder(): Promise<string | null>;
  openLink(url: string): Promise<void>;
  settingsChanged(s: Settings): Promise<void>;
  /** Solo en el móvil: la voz y los avisos los pone el propio teléfono. */
  hear?(language: string, follow: boolean): Promise<{ text: string; error: "" | "silence" | "permission" | "network" | "deaf" }>;
  unhear?(): Promise<void>;
  say?(text: string, language: string): Promise<boolean>;
  unsay?(): Promise<void>;
  tasksChanged?(): Promise<void>;
  /** Mientras dure, Android no duerme la app aunque se cambie a otra. */
  hold?(why: "login" | "task", on: boolean): Promise<void>;
  /** Los ajustes de la app en Android, donde se dan los permisos. */
  openSettings?(): Promise<void>;
  control(): Promise<void>;
  placePanel(place: { height: number; side: "left" | "right" }): Promise<void>;
  showApp(): Promise<void>;
  /** Abrirse al encender el ordenador. Sin dato, dice cómo está. */
  autostart?(on?: boolean): Promise<boolean>;
  onDue(fn: (due: { tasks: Task[]; alerts: Alert[] }) => void): () => void;
  onTalk(fn: () => void): () => void;
  /** Un teléfono unido ha cambiado algo en este ordenador. */
  onChanged(fn: () => void): () => void;
  onBackendDown(fn: () => void): () => void;
}

declare global {
  interface Window { asistentec: Bridge }
}

export class ApiError extends Error {
  constructor(message: string, public code = "error") {
    super(message);
  }
}

let base = "";
let token = "";

export async function connect(): Promise<void> {
  const info = await window.asistentec.backend();
  if ("error" in info) throw new ApiError(info.error);
  base = `http://127.0.0.1:${info.port}`;
  token = info.token;
}

async function send(method: string, path: string, body?: unknown): Promise<Response> {
  const raw = body instanceof Blob;
  let r: Response;
  try {
    r = await fetch(base + path, {
      method,
      cache: "no-store", // si no, dos preguntas iguales a la vez se ponen en fila
      headers: { Authorization: `Bearer ${token}`, ...(raw || body === undefined ? {} : { "Content-Type": "application/json" }) },
      body: raw ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("El motor interno no responde. Cierra la app y vuelve a abrirla.", "down");
  }
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    throw new ApiError(e.message || "Algo falló dentro de la app. Vuelve a intentarlo.", e.code);
  }
  return r;
}

const json = async <T>(method: string, path: string, body?: unknown) => (await send(method, path, body)).json() as Promise<T>;

export const api = {
  get: <T>(path: string, query: Record<string, string> = {}) => {
    const q = new URLSearchParams(query).toString();
    return json<T>("GET", path + (q ? `?${q}` : ""));
  },
  post: <T>(path: string, body?: unknown) => json<T>("POST", path, body),
  put: <T>(path: string, body?: unknown) => json<T>("PUT", path, body),
  del: (path: string) => json<null>("DELETE", path),
  audio: async (text: string, language = "", voice = "") => (await send("POST", "/speak", { text, language, voice })).blob(),
};

export type ChatEvent =
  | { type: "start"; conversation: number }
  | { type: "text"; text: string }
  | { type: "action"; label: string }
  | { type: "confirm"; card: Card }
  | { type: "capture"; source: "camera" | "screen" }
  | { type: "error"; message: string; code: string }
  | { type: "plan"; steps: Step[] }
  | { type: "alive" }
  | { type: "waking" }
  | { type: "screen"; job: Job }
  | { type: "done"; by: string; local: boolean; unfinished?: boolean };

export async function* chat(path: "/chat" | "/remote/chat", body: { conversation: number | null; text: string; images?: string[]; look?: boolean }): AsyncGenerator<ChatEvent> {
  const reader = (await send("POST", path, body)).body!.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    rest += value ?? "";
    const lines = rest.split("\n");
    rest = lines.pop()!;
    for (const line of lines) if (line) yield JSON.parse(line);
    if (done) return;
  }
}
