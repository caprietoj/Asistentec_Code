// La presencia del asistente: el personaje, lo último que ha dicho y cómo hablarle. Está en todas las secciones.
import { ArrowUp, Keyboard, Mic, RotateCcw, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Task } from "./api";
import { Figure } from "./Figure";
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
  const { state, turns, busy, ask, open, phase, talk, stopVoice, go } = useStore();
  const { settings, ready } = state;
  const [typing, setTyping] = useState(!ready.transcribe && !isPhone);
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const caption = useRef<HTMLDivElement>(null);
  const reply = turns.findLast((t) => t.role === "assistant");
  const asked = turns.findLast((t) => t.role === "user");
  const long = (reply?.text.length ?? 0) > 150;
  const asking = !!reply?.cards.some((c) => c.state === "open") || reply?.look?.state === "open";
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
  }, [busy, asking, reply?.key, busy && reply?.text]);

  const submit = () => {
    if (!text.trim() || busy) return;
    ask(text);
    setText("");
  };

  return (
    <section className={`companion ${phase}`} aria-label={settings.assistant_name}>
      {home && <Next />}
      <div className="center">
        <button className="figure" onClick={active ? stopVoice : talk} disabled={phase === "thinking"} aria-label={active ? "Detener" : `Hablar con ${settings.assistant_name}`} tabIndex={-1}>
          <Figure who={settings.character} phase={phase} />
        </button>
        <p className="status" role="status">{STATUS[phase]}</p>
        <div className={`caption${long ? " long" : ""}${asking ? " asking" : ""}`} ref={caption} aria-live="polite">
          {asked && <p className="asked">{asked.text}</p>}
          {reply?.text ? <Text>{reply.text}</Text> : !turns.length && <p className="greeting">{greeting(settings.person_name, settings.assistant_name)}</p>}
          {reply && <Extras turn={reply} live={busy} />}
        </div>
        <div className="controls">
          <button className="round" aria-label="Escribir" title="Escribir" aria-pressed={typing} onClick={() => { setTyping(!typing); requestAnimationFrame(() => field.current?.focus()); }}><Keyboard size={20} /></button>
          <button className={active ? "mic on" : "mic"} disabled={phase === "thinking"} onClick={active ? stopVoice : talk} aria-label={active ? "Detener" : "Hablar"} title={active ? "Detener" : "Hablar (Ctrl+Alt+Espacio)"}>
            {active ? <Square size={26} /> : <Mic size={32} />}
          </button>
          <button className="round" aria-label="Empezar de nuevo" title="Empezar de nuevo" disabled={busy || !turns.length} onClick={() => open(null)}><RotateCcw size={19} /></button>
        </div>
        {typing && (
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
