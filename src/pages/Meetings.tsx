import { Mic, Plus, Square, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { isPhone } from "../phone";
import { useData, useStore } from "../store";
import { Empty, Text, Thread, when } from "../ui";
import { Ear, micError } from "../voice";

interface Proposed { title: string; who: string; due: string | null }
interface Meeting { id: number; title: string; transcript: string; minutes: string; proposed: Proposed[]; created: string }

export default function Meetings() {
  const { fail, say, state, phase, go, save } = useStore();
  const [list, reload, loading] = useData<{ id: number; title: string; created: string; written: number }[]>("/meetings", []);
  const [open, setOpen] = useState<Meeting | null>(null);
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [pending, setPending] = useState(0);
  const [writing, setWriting] = useState(false);
  const [added, setAdded] = useState<number[]>([]);
  const ear = useRef<Ear | null>(null);
  const queue = useRef(Promise.resolve());

  useEffect(() => () => ear.current?.stop(true), []);
  useEffect(() => {
    if (!recording) return;
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [recording]);

  const choose = async (id: number) => {
    try {
      setOpen(await api.get<Meeting>(`/meetings/${id}`));
      setAdded([]);
    } catch (e) {
      fail(e);
    }
  };
  const add = async () => {
    try {
      const m = await api.post<Meeting>("/meetings");
      setOpen(m);
      setAdded([]);
      await reload();
    } catch (e) {
      fail(e);
    }
  };

  const record = async () => {
    if (!open) return;
    if (!state.ready.transcribe) {
      go("providers");
      say(isPhone ? "Para transcribir reuniones, descarga el «Oído propio» o conecta una IA que escuche, como Gemini." : "Para transcribir, descarga el paquete «Oído» o conecta una IA que escuche.");
      return;
    }
    if (state.settings.wake_word) await save({ wake_word: false }); // un solo oído a la vez
    const id = open.id;
    ear.current = new Ear({
      silence: 1.2,
      onPhrase: (audio) => {
        setPending((n) => n + 1);
        // En orden: cada fragmento espera al anterior.
        queue.current = queue.current.then(async () => {
          try {
            const { text } = await api.post<{ text: string }>(`/meetings/${id}/segment`, audio);
            if (text) setOpen((m) => (m?.id === id ? { ...m, transcript: `${m.transcript}${text}\n` } : m));
          } catch (e) {
            fail(e);
          } finally {
            setPending((n) => n - 1);
          }
        });
      },
    });
    try {
      await ear.current.start();
      setSeconds(0);
      setRecording(true);
    } catch (e) {
      say(micError(e), "bad");
    }
  };
  const finish = () => {
    ear.current?.stop(true);
    ear.current = null;
    setRecording(false);
  };

  const store = (changes: Partial<Meeting>) => open && api.put(`/meetings/${open.id}`, changes).then(reload).catch(fail);

  const write = async () => {
    if (!open) return;
    setWriting(true);
    try {
      await queue.current;
      await api.put(`/meetings/${open.id}`, { transcript: open.transcript });
      setOpen(await api.post<Meeting>(`/meetings/${open.id}/minutes`));
      setAdded([]);
      await reload();
    } catch (e) {
      fail(e);
    } finally {
      setWriting(false);
    }
  };
  const remove = async () => {
    if (!open || !confirm(`¿Borrar «${open.title}» con su transcripción y su acta?`)) return;
    await api.del(`/meetings/${open.id}`).then(reload).catch(fail);
    setOpen(null);
  };

  return (
    <div className="split">
      <section className="list">
        <header>
          <h1>Reuniones</h1>
          <button className="primary" disabled={recording} onClick={add}><Plus size={16} />Nueva</button>
        </header>
        {!loading && list.length === 0 && <Empty title="Todavía no hay reuniones">Graba una y obtén su acta con acuerdos y tareas.</Empty>}
        <ul>
          {list.map((m) => (
            <li key={m.id}>
              <button disabled={recording} aria-current={open?.id === m.id ? "true" : undefined} onClick={() => choose(m.id)}>
                <b>{m.title}</b>
                <small>{when(m.created)}{m.written ? ", con acta" : ""}</small>
              </button>
            </li>
          ))}
        </ul>
      </section>
      <section className="detail">
        {open ? (
          <>
            <div className="detail-head">
              <input className="title" value={open.title} aria-label="Título" onChange={(e) => setOpen({ ...open, title: e.target.value })} onBlur={() => store({ title: open.title })} />
              <button className="icon" aria-label="Borrar reunión" title="Borrar" disabled={recording} onClick={remove}><Trash2 size={18} /></button>
            </div>
            <div className="recorder">
              {recording ? (
                <button className="danger" onClick={finish}><Square size={16} />Terminar</button>
              ) : (
                <button onClick={record} disabled={writing}><Mic size={16} />{open.transcript ? "Seguir grabando" : "Grabar"}</button>
              )}
              <Thread phase={recording ? "listening" : phase === "listening" ? "idle" : phase} />
              <span className="quiet">
                {recording && `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`}
                {pending > 0 && " Transcribiendo…"}
              </span>
              <button className="primary" disabled={recording || pending > 0 || writing || !open.transcript.trim()} onClick={write}>
                {writing ? "Redactando…" : open.minutes ? "Rehacer acta" : "Redactar acta"}
              </button>
            </div>
            <p className="quiet">
              Avisa a los asistentes antes de grabar. El audio no se guarda, solo el texto
              {state.ready.transcribe && !state.ready.transcribe.local ? `; se envía a ${state.ready.transcribe.by} para transcribirlo.` : "."}
            </p>
            {open.minutes && (
              <article className="minutes">
                <Text>{open.minutes}</Text>
                {open.proposed.length > 0 && (
                  <ul className="proposed">
                    {open.proposed.map((t, i) => (
                      <li key={i}>
                        <span>{t.title}{t.who && ` (${t.who})`}{t.due && <small>{when(t.due)}</small>}</span>
                        <button className="small" disabled={added.includes(i)} onClick={() =>
                          api.post("/tasks", { title: t.who ? `${t.title} (${t.who})` : t.title, due: t.due }).then(() => setAdded((a) => [...a, i])).catch(fail)}>
                          {added.includes(i) ? "Añadida" : "Añadir a mis tareas"}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </article>
            )}
            <h2>Transcripción</h2>
            <textarea className="paper" value={open.transcript} readOnly={recording || pending > 0} aria-label="Transcripción" placeholder="Graba la reunión, o pega aquí el texto si ya lo tienes."
              onChange={(e) => setOpen({ ...open, transcript: e.target.value })} onBlur={() => !recording && !pending && store({ transcript: open.transcript })} />
          </>
        ) : <Empty title="Elige una reunión o empieza una nueva" />}
      </section>
    </div>
  );
}
