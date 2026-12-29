import { Plus, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Note } from "../api";
import { useData, useStore } from "../store";
import { Empty, when } from "../ui";

export default function Notes() {
  const { fail, say, state } = useStore();
  const [query, setQuery] = useState("");
  const [asked, setAsked] = useState("");
  const [notes, reload, loading] = useData<Note[]>(`/notes?q=${encodeURIComponent(asked)}&meaning=${!!asked}`, []);
  const [open, setOpen] = useState<Note | null>(null);
  const saving = useRef(0);
  const unsaved = useRef<Note | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setAsked(query.trim()), 350);
    return () => clearTimeout(t);
  }, [query]);

  const flush = async () => {
    clearTimeout(saving.current);
    const n = unsaved.current;
    unsaved.current = null;
    if (n) await api.put(`/notes/${n.id}`, { title: n.title, body: n.body }).then(reload).catch(fail);
  };
  useEffect(() => () => void flush(), []); // guarda lo pendiente al salir de la página

  const edit = (changes: Partial<Note>) => {
    const next = { ...open!, ...changes };
    setOpen(next);
    unsaved.current = next;
    clearTimeout(saving.current);
    saving.current = window.setTimeout(flush, 600);
  };
  const choose = async (n: Note) => {
    await flush();
    setOpen(n);
  };
  const add = async () => {
    try {
      await flush();
      setQuery("");
      setOpen(await api.post<Note>("/notes", { title: "Nota nueva" }));
      await reload();
    } catch (e) {
      fail(e);
    }
  };
  const remove = async () => {
    if (!open || !confirm(`¿Borrar la nota «${open.title}»?`)) return;
    clearTimeout(saving.current);
    unsaved.current = null;
    await api.del(`/notes/${open.id}`).then(reload).catch(fail);
    setOpen(null);
    say("Nota borrada");
  };

  return (
    <div className="split">
      <section className="list">
        <header>
          <h1>Notas</h1>
          <button className="primary" onClick={add}><Plus size={16} />Nueva</button>
        </header>
        <input type="search" placeholder={state.ready.embed ? "Buscar por palabras o por significado" : "Buscar"} aria-label="Buscar notas" value={query} onChange={(e) => setQuery(e.target.value)} />
        {!loading && notes.length === 0 && (
          asked ? <Empty title="Ninguna nota coincide" /> : <Empty title="Todavía no hay notas">Crea una o di «apunta comprar pan».</Empty>
        )}
        <ul>
          {notes.map((n) => (
            <li key={n.id}>
              <button aria-current={open?.id === n.id ? "true" : undefined} onClick={() => choose(n)}>
                <b>{open?.id === n.id ? open.title : n.title}</b>
                <span>{n.body.slice(0, 90) || "Sin más texto"}</span>
                <small>{when(n.updated)}</small>
              </button>
            </li>
          ))}
        </ul>
      </section>
      <section className="detail">
        {open ? (
          <>
            <div className="detail-head">
              <input className="title" value={open.title} aria-label="Título" onChange={(e) => edit({ title: e.target.value })} />
              <button className="icon" aria-label="Borrar nota" title="Borrar" onClick={remove}><Trash2 size={18} /></button>
            </div>
            <textarea className="paper" value={open.body} aria-label="Contenido" placeholder="Escribe aquí. Se guarda solo." onChange={(e) => edit({ body: e.target.value })} />
          </>
        ) : <Empty title="Elige una nota para leerla o cambiarla" />}
      </section>
    </div>
  );
}
