// En Android no hay Electron: aquí se monta el mismo puente (window.asistentec) sobre lo que ofrece MainActivity.
import type { Alert, Bridge, Task } from "./api";
import { level } from "./voice";

interface Phone { call(id: number, name: string, args: string): void }

declare global {
  interface Window {
    Phone?: Phone;
    phoneReply(id: number, value: unknown): void;
    phoneLevel(value: number): void;
    phoneBack(): boolean;
  }
}

const phone = window.Phone;

if (phone) {
  document.documentElement.classList.add("phone");
  let last = 0;
  const waiting = new Map<number, (value: any) => void>();
  window.phoneReply = (id, value) => {
    waiting.get(id)?.(value);
    waiting.delete(id);
  };
  window.phoneLevel = (value) => (level.value = Number.isFinite(value) ? value : 0); // algún reconocedor manda valores sin sentido
  // El botón Atrás cierra la sección abierta; en el inicio, sale de la app.
  window.phoneBack = () => {
    if (document.querySelector(".app.home") || !document.querySelector(".app")) return false;
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    return true;
  };
  const call = <T>(name: string, ...args: unknown[]) => new Promise<T>((done) => {
    waiting.set(++last, done);
    phone.call(last, name, JSON.stringify(args));
  });

  const due = new Set<(d: { tasks: Task[]; alerts: Alert[] }) => void>();
  let engine: Promise<{ port: number; token: string } | { error: string }> | null = null;
  const ask = async (method: string, path: string) => {
    const e = await engine;
    if (!e || "error" in e) throw new Error("sin motor");
    return (await fetch(`http://127.0.0.1:${e.port}${path}`, { method, headers: { Authorization: `Bearer ${e.token}` } })).json();
  };
  // Con la app cerrada avisa el propio teléfono: se le pasan las fechas pendientes.
  const schedule = async () => {
    const tasks: Task[] = await ask("GET", "/tasks");
    const now = Date.now();
    const list = tasks.filter((t) => !t.done && t.due && new Date(t.due).getTime() > now).slice(0, 100).map((t) => ({ id: t.id, title: t.title, at: new Date(t.due!).getTime() }));
    await call("schedule", list);
  };
  const check = async () => {
    try {
      const d = await ask("POST", "/due");
      if (d.tasks.length || d.alerts.length) due.forEach((fn) => fn(d));
    } catch {
      // Se vuelve a intentar en la siguiente vuelta.
    }
  };

  const bridge: Bridge = {
    platform: "android",
    backend: () => {
      engine ??= call<{ port: number; token: string } | { error: string }>("backend").then(async (e) => {
        if ("error" in e) return e;
        // El puerto se anuncia justo antes de aceptar conexiones.
        for (let i = 0; i < 80; i++) {
          try {
            await fetch(`http://127.0.0.1:${e.port}/state`, { headers: { Authorization: `Bearer ${e.token}` } });
            setInterval(check, 15000);
            setTimeout(() => { check(); schedule().catch(() => {}); }, 500);
            return e;
          } catch {
            await new Promise((r) => setTimeout(r, 200));
          }
        }
        return { error: "El motor interno tardó demasiado en arrancar." };
      });
      return engine;
    },
    captureScreen: async () => null,
    pickFolder: async () => null,
    openLink: (url) => call("openLink", url),
    settingsChanged: (s) => call("settings", { character: s.character }),
    tasksChanged: () => schedule().catch(() => {}),
    hear: (language, follow) => call("hear", language, follow),
    unhear: () => call("unhear"),
    say: (text, language) => call("say", text, language),
    unsay: () => call("unsay"),
    hold: (why, on) => call("hold", why, on),
    openSettings: () => call("openSettings"),
    control: async () => {},
    placePanel: async () => {},
    showApp: async () => {},
    onDue: (fn) => {
      due.add(fn);
      return () => due.delete(fn);
    },
    onTalk: () => () => {},
    onChanged: () => () => {},
    onBackendDown: () => () => {},
  };
  window.asistentec = bridge;
}

export const isPhone = !!phone;
/** Cómo llamar al aparato en los textos. */
export const device = phone ? "teléfono" : "ordenador";
