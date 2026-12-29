import { Check, Circle, CircleArrowRight, Cloud, Minus, MonitorCheck } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ApiError, missing, type Step } from "./api";
import { useStore, type Phase, type Turn } from "./store";
import { level } from "./voice";

const MARK = { pending: Circle, doing: CircleArrowRight, done: Check, skipped: Minus };
const SAID = { pending: "Por hacer", doing: "En marcha", done: "Hecho", skipped: "No se pudo" };

/** Los pasos de un encargo largo y por cuál va. */
export function Steps({ plan }: { plan: Step[] }) {
  return (
    <ol className="steps">
      {plan.map((s, n) => {
        const Icon = MARK[s.state];
        return <li key={n} className={s.state}><Icon size={18} aria-label={SAID[s.state]} /><span>{s.step}</span></li>;
      })}
    </ol>
  );
}

/** Lo que acompaña a una respuesta: qué hizo, permisos que pide, fallos y quién contestó. */
export function Extras({ turn, live }: { turn: Turn; live: boolean }) {
  const { decide, look, go, ask, busy } = useStore();
  const stuck = !live && (turn.unfinished || (!!turn.error && missing(turn.plan).length > 0));
  const setup = ["no_vision", "no_chat", "auth", "model", "no_pack", "sign_in", "limit", "no_program"].includes(turn.code ?? "");
  return (
    <>
      {turn.plan && (live || stuck) && <Steps plan={turn.plan} />}
      {stuck && <button className="primary" disabled={busy} onClick={() => ask("Sigue con lo que falta.")}>Seguir con lo que falta</button>}
      {turn.look && (
        <div className="card">
          <strong>{turn.look.source === "camera" ? "¿Me dejas mirar por la cámara?" : "¿Me dejas ver tu pantalla?"}</strong>
          <p className="quiet">Se enviará una sola imagen a la IA que ve imágenes.</p>
          {turn.look.state === "open" ? (
            <div className="row">
              <button className="primary" onClick={() => look(turn.key, true)}>Permitir una vez</button>
              <button onClick={() => look(turn.key, false)}>No permitir</button>
            </div>
          ) : <p className="quiet">{turn.look.state === "done" ? "Imagen enviada" : "No permitido"}</p>}
        </div>
      )}
      {turn.cards.map((c) => (
        <div className="card" key={c.id}>
          <strong>{c.title}</strong>
          {c.detail && <pre>{c.detail}</pre>}
          {c.hint && c.state === "open" && <p className="quiet">{c.hint}</p>}
          {c.state === "open" || c.state === "busy" ? (
            <div className="row">
              <button className="primary" disabled={c.state === "busy"} onClick={() => decide(turn.key, c, true)}>{c.state === "busy" && c.note ? c.note : c.tool === "control_screen" ? "Permitir esta tarea" : "Aprobar"}</button>
              <button disabled={c.state === "busy"} onClick={() => decide(turn.key, c, false)}>{c.tool === "control_screen" ? "No permitir" : "Descartar"}</button>
            </div>
          ) : <p className={c.state === "failed" ? "error" : "quiet"}>{c.state === "rejected" ? "Descartado" : c.note}</p>}
        </div>
      ))}
      {turn.asked?.map((a) => <p className="quiet" key={a}>Pidió permiso: {a}</p>)}
      {turn.error && (
        <div className="card">
          <p className="error">{turn.error}</p>
          {setup && turn.far && <p className="quiet">Se arregla en el ordenador, en la sección IA.</p>}
          {turn.code === "unpaired" && <button onClick={() => go("link")}>Abrir Mi PC</button>}
          {setup && !turn.far && <button onClick={() => go("providers")}>Abrir Proveedores de IA</button>}
        </div>
      )}
      {turn.by && !live && (
        <p className="by" title={turn.local ? "Sin salir de tu ordenador" : "Por internet"}>
          {turn.local ? <MonitorCheck size={14} /> : <Cloud size={14} />}
          {[...new Set(turn.actions), turn.by, ...(turn.far ? ["en tu PC"] : [])].join(" · ")}
        </p>
      )}
    </>
  );
}

/** El hilo de voz: plano en reposo, vibra con lo que se oye y con lo que se dice. */
export function Thread({ phase }: { phase: Phase }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!;
    const g = canvas.getContext("2d")!;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const active = phase !== "idle";
    let frame = 0;
    let swell = 0;
    const draw = (time: number) => {
      const { clientWidth: w, clientHeight: h } = canvas;
      const ratio = devicePixelRatio;
      if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
        canvas.width = Math.round(w * ratio);
        canvas.height = Math.round(h * ratio);
      }
      const goal = phase === "thinking" || phase === "hearing" ? 0.12 : phase === "idle" ? 0 : Math.max(level.value, 0.03);
      swell += (goal - swell) * 0.25;
      g.setTransform(ratio, 0, 0, ratio, 0, 0);
      g.clearRect(0, 0, w, h);
      g.lineWidth = active ? 2 : 1;
      g.strokeStyle = getComputedStyle(canvas).color;
      g.beginPath();
      const t = still ? 0 : time / 1000;
      for (let x = 0; x <= w; x += 2) {
        const u = x / w;
        const envelope = Math.sin(Math.PI * u) ** 3;
        const y = envelope * swell * (h / 2 - 2) * (0.62 * Math.sin(u * 46 - t * 9) + 0.38 * Math.sin(u * 83 + t * 13));
        g.lineTo(x, Math.floor(h / 2) + (active ? 0 : 0.5) + y);
      }
      g.stroke();
      if (active || swell > 0.002) frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    const redraw = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(draw);
    });
    redraw.observe(canvas);
    return () => {
      cancelAnimationFrame(frame);
      redraw.disconnect();
    };
  }, [phase]);
  return <canvas ref={ref} className={phase === "idle" ? "thread" : "thread on"} aria-hidden="true" />;
}

export function Page({ title, intro, actions, children, wide }: {
  title: string; intro?: ReactNode; actions?: ReactNode; children: ReactNode; wide?: boolean;
}) {
  return (
    <div className={wide ? "page wide" : "page"}>
      <header className="page-head">
        <div>
          <h1>{title}</h1>
          {intro && <p>{intro}</p>}
        </div>
        {actions && <div className="row">{actions}</div>}
      </header>
      {children}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <strong>{title}</strong>
      {children && <div>{children}</div>}
    </div>
  );
}

export function Switch({ checked, onChange, label, hint, disabled }: {
  checked: boolean; onChange(v: boolean): void; label: string; hint?: ReactNode; disabled?: boolean;
}) {
  return (
    <label className="switch">
      <span>
        <b>{label}</b>
        {hint && <small>{hint}</small>}
      </span>
      <input type="checkbox" role="switch" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
    </label>
  );
}

/** Si la app se abre sola al encender el ordenador, y cómo cambiarlo. */
export function useAutostart(): [boolean, (on: boolean) => Promise<void>] {
  const { fail } = useStore();
  const [on, setOn] = useState(false);
  useEffect(() => { window.asistentec.autostart?.().then(setOn).catch(() => {}); }, []);
  return [on, async (next) => {
    try {
      setOn(await window.asistentec.autostart!(next));
    } catch {
      fail(new ApiError("El sistema no dejó guardar el cambio."));
    }
  }];
}

export function Text({ children }: { children: string }) {
  return (
    <div className="prose">
      <Markdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => (
            <a href={href} onClick={(e) => { e.preventDefault(); if (href) window.asistentec.openLink(href); }}>{children}</a>
          ),
          img: ({ alt }) => <em>{alt}</em>, // nunca se cargan imágenes de fuera
          table: ({ children }) => <div className="scroll"><table>{children}</table></div>,
        }}
      >
        {children}
      </Markdown>
    </div>
  );
}

const day = new Intl.DateTimeFormat("es", { weekday: "short", day: "numeric", month: "short" });
const hour = new Intl.DateTimeFormat("es", { hour: "numeric", minute: "2-digit" });

export function when(iso: string): string {
  const d = new Date(iso);
  const start = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((start(d) - start(new Date())) / 86400000);
  const name = days === 0 ? "hoy" : days === 1 ? "mañana" : days === -1 ? "ayer" : day.format(d);
  return `${name}, ${hour.format(d)}`;
}

export const size = (bytes: number) =>
  bytes < 1000 ? `${bytes} B` : bytes < 1e6 ? `${Math.round(bytes / 1000)} kB` : `${(bytes / 1e6).toFixed(1).replace(".", ",")} MB`;
