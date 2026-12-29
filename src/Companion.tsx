// La presencia del asistente: el personaje, lo último que ha dicho y cómo hablarle. Está en todas las secciones.
import { ArrowUp, Keyboard, Mic, Monitor, MonitorSmartphone, RotateCcw, Smartphone, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, progress, type Task } from "./api";
import { Figure } from "./Figure";
import { Packs } from "./pages/Providers";
import { useData, useStore, type Phase } from "./store";
import { isPhone } from "./phone";
import { Extras, Text, when } from "./ui";

const STATUS: Record<Phase, string> = {
  idle: "", waiting: "Dormido. Di su nombre", listening: "Te escucho", hearing: "A ver…", thinking: "Pensando", speaking: "Hablando",
};
const EXAMPLES = ["Recuérdame llamar a Ana mañana a las 10", "Apunta comprar pan y café", "¿Qué tengo pendiente?", isPhone ? "Abre la calculadora" : "Usa mi navegador para buscar una receta de lentejas"];

function greeting(me: string, name: string): string {
  const h = new Date().getHours();
  const hello = h < 6 ? "Buenas noches" : h < 13 ? "Buenos días" : h < 21 ? "Buenas tardes" : "Buenas noches";
  return `${hello}${me ? `, ${me}` : ""}. Soy ${name}.`;
}

export default function Companion({ home }: { home: boolean }) {
  const { state, turns, busy, ask, open, phase, mute, talk, stopVoice, halt, go, pc, target, setTarget, far, waking } = useStore();
  const { settings, ready } = state;
  const [typing, setTyping] = useState(!ready.transcribe && !isPhone);
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const caption = useRef<HTMLDivElement>(null);
  const reply = turns.findLast((t) => t.role === "assistant");
  const asked = turns.findLast((t) => t.role === "user");
  const long = (reply?.text.length ?? 0) > 150;
  const asking = !!reply?.cards.some((c) => c.state === "open") || reply?.look?.state === "open" || !!far || !!mute;
  const waits = busy && !!reply?.cards.some((c) => c.state === "open");
  const active = phase === "listening" || phase === "hearing" || phase === "speaking";

  // Basta con empezar a teclear: aparece el campo de texto con lo escrito.
  useEffect(() => {
    if (!home) return;
    const key = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.key.length !== 1 || e.key === " ") return;
      if ((e.target as HTMLElement).closest("input, textarea, select")) return;
      e.preventDefault();
      setTyping(true);
      setText((t) => t + e.key);
      requestAnimationFrame(() => field.current?.focus());
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [home]);

  useEffect(() => {
    // Con un permiso pendiente, lo que tiene que verse son sus botones.
    caption.current?.scrollTo({ top: busy || asking ? caption.current.scrollHeight : 0 });
  }, [busy, asking, reply?.key, busy && reply?.text, busy && reply?.plan, far?.job.state, !far?.view]);

  const submit = () => {
    if (!text.trim() || busy) return;
    ask(text);
    setText("");
    if (isPhone) field.current?.blur(); // guarda el teclado para que se vea la respuesta
  };

  return (
    <section className={`companion ${phase}`} aria-label={settings.assistant_name}>
      {home && <Next />}
      <div className={far ? "center distant" : "center"}>
        {home && pc && (
          <div className="target" role="group" aria-label="A quién le hablas">
            <button aria-pressed={target === "here"} disabled={busy} onClick={() => setTarget("here")}><Smartphone size={18} />Este teléfono</button>
            <button aria-pressed={target === "pc"} disabled={busy} onClick={() => setTarget("pc")}><Monitor size={18} />Mi PC</button>
          </div>
        )}
        <button className="figure" onClick={active ? stopVoice : talk} disabled={phase === "thinking"} aria-label={active ? "Detener" : `Hablar con ${settings.assistant_name}`} tabIndex={-1}>
          <Figure who={settings.character} phase={phase} />
        </button>
        <p className="status" role="status">{waking ? "Encendiendo tu PC…" : far ? ["Trabajando en tu PC", progress(far.job.plan)].filter(Boolean).join(". ") : waits ? "Esperando tu permiso" : (busy && progress(reply?.plan)) || STATUS[phase]}</p>
        <div className={`caption${long ? " long" : ""}${asking ? " asking" : ""}`} ref={caption} aria-live="polite">
          {far ? <FarTask /> : mute ? <Mute why={mute} /> : <>
          {asked && <p className="asked">{asked.text}</p>}
          {reply?.text ? <Text>{reply.text}</Text> : !turns.length && <p className="greeting">{target === "pc" ? "¿Qué hago en tu PC?" : greeting(settings.person_name, settings.assistant_name)}</p>}
          {isPhone && home && !pc && !turns.length && <button onClick={() => go("link")}><MonitorSmartphone size={19} />Dar órdenes a mi ordenador</button>}
          {reply && <Extras turn={reply} live={busy} />}
          </>}
        </div>
        {!far && <div className="controls">
          <button className="round" aria-label="Escribir" title="Escribir" aria-pressed={typing} onClick={() => { setTyping(!typing); requestAnimationFrame(() => field.current?.focus()); }}><Keyboard size={20} /></button>
          <button className={active || busy ? "mic on" : "mic"} onClick={busy ? halt : active ? stopVoice : talk} aria-label={busy ? "Parar" : active ? "Detener" : "Hablar"} title={busy ? "Parar" : active ? "Detener" : "Hablar (Ctrl+Alt+Espacio)"}>
            {active || busy ? <Square size={26} /> : <Mic size={32} />}
          </button>
          <button className="round" aria-label="Empezar de nuevo" title="Empezar de nuevo" disabled={busy || !turns.length} onClick={() => open(null)}><RotateCcw size={19} /></button>
        </div>}
        {typing && !far && (
          <form className="write" onSubmit={(e) => { e.preventDefault(); submit(); }}>
            <input ref={field} value={text} onChange={(e) => setText(e.target.value)} placeholder="O escríbelo aquí" aria-label="Escribir una orden" />
            <button aria-label="Enviar" disabled={!text.trim() || busy}><ArrowUp size={18} /></button>
          </form>
        )}
      </div>
      {home && (
        <div className="side try">
          <h2>Prueba a decir</h2>
          <ul>{EXAMPLES.map((e) => <li key={e}><button disabled={busy} onClick={() => ask(e)}>{e}</button></li>)}</ul>
          {!isPhone && !state.natural_voice && (!ready.tts || ready.tts.local) && (
            <div className="tip">
              <p>Ya puedo hablar con una voz mucho más natural.</p>
              <button onClick={() => go("settings")}>Descargar las voces</button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

/** El micrófono no va y la persona puede arreglarlo aquí mismo. */
function Mute({ why }: { why: "deaf" | "permission" }) {
  const { state, say, clearMute } = useStore();
  if (why === "permission") return (
    <div className="card">
      <strong>Para oírte necesito permiso para usar el micrófono</strong>
      <p>En los ajustes de la app, entra en Permisos, Micrófono, y elige Permitir.</p>
      <div className="row">
        <button className="primary" onClick={() => { clearMute(); window.asistentec.openSettings?.(); }}>Abrir los ajustes</button>
        <button onClick={clearMute}>Ahora no</button>
      </div>
    </div>
  );
  return (
    <div className="card">
      <strong>El reconocimiento de voz de este teléfono no responde</strong>
      {state.settings.language === "hi"
        ? <p>Para hablarme en hindi, activa «Servicios de voz de Google» en el teléfono o conecta Gemini.</p>
        : <><p>Puedo escucharte con mi propio oído. Se descarga una vez y funciona sin internet, en español y en inglés.</p>
          <Packs only="hearing" after={() => { clearMute(); say("Ya puedo oírte. Toca el micrófono y háblame."); }} /></>}
      <button onClick={clearMute}>Ahora no</button>
    </div>
  );
}

/** Lo que el ordenador está haciendo en su pantalla, con sus permisos y el botón de parar. */
function FarTask() {
  const { far, answerFar, stopFar } = useStore();
  const [text, setText] = useState("");
  const { job, view, lost } = far!;
  const waiting = ["confirm", "ask", "paused"].includes(job.state);
  const answer = (yes: boolean) => {
    answerFar(yes, text);
    setText("");
  };
  return (
    <div className="card far">
      {view && <img src={`data:image/jpeg;base64,${view}`} alt="La pantalla de tu ordenador" />}
      <strong>{lost ? "Sin conexión con tu PC. Reintentando…" : waiting ? job.question : job.doing}</strong>
      {waiting && job.detail && <pre>{job.detail}</pre>}
      {job.state === "ask" && (
        <form onSubmit={(e) => { e.preventDefault(); answer(true); }}>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Tu respuesta" aria-label="Tu respuesta" />
        </form>
      )}
      <div className="row">
        {job.state === "confirm" && <button className="primary" onClick={() => answer(true)}>Permitir</button>}
        {job.state === "confirm" && <button onClick={() => answer(false)}>No</button>}
        {job.state === "ask" && <button className="primary" onClick={() => answer(true)}>{text.trim() ? "Responder" : "Ya está"}</button>}
        {job.state === "paused" && <button className="primary" onClick={() => answer(true)}>Seguir</button>}
        <button className="danger" onClick={stopFar}><Square size={16} />Parar</button>
      </div>
    </div>
  );
}

function Next() {
  const { go, fail } = useStore();
  const [tasks, reload] = useData<Task[]>("/tasks", []);
  const next = tasks.filter((t) => !t.done).slice(0, 5);
  return (
    <div className="side next">
      <h2>Lo próximo</h2>
      {next.length === 0 && <p className="quiet">Nada pendiente.</p>}
      <ul>
        {next.map((t) => (
          <li key={t.id}>
            <input type="checkbox" checked={false} aria-label={`Completar ${t.title}`} onChange={() => api.post(`/tasks/${t.id}/done`).then(reload).catch(fail)} />
            <button onClick={() => go("tasks")}>
              {t.title}
              {t.due && <small className={new Date(t.due) < new Date() ? "late" : ""}>{when(t.due)}</small>}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
