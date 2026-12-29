import { CalendarClock, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, type Task } from "../api";
import { isPhone } from "../phone";
import { useData, useStore } from "../store";
import { Empty, Page, when } from "../ui";

const REPEAT: Record<string, string> = { "": "No se repite", daily: "Cada día", weekly: "Cada semana", monthly: "Cada mes" };

export default function Tasks() {
  const { fail } = useStore();
  const [tasks, reload, loading] = useData<Task[]>("/tasks", []);
  const [said, setSaid] = useState("");
  const [editing, setEditing] = useState<Task | null>(null);
  const run = (p: Promise<unknown>) => p.then(reload).catch(fail);

  const now = new Date();
  const tonight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const open = tasks.filter((t) => !t.done);
  const groups: [string, Task[]][] = [
    ["Atrasadas", open.filter((t) => t.due && new Date(t.due) < now)],
    ["Hoy", open.filter((t) => t.due && new Date(t.due) >= now && new Date(t.due) < tonight)],
    ["Más adelante", open.filter((t) => t.due && new Date(t.due) >= tonight)],
    ["Sin fecha", open.filter((t) => !t.due)],
    ["Hechas", tasks.filter((t) => t.done).slice(0, 30)],
  ];

  const add = async () => {
    if (!said.trim()) return;
    await run(api.post("/tasks/said", { value: said }));
    setSaid("");
  };

  return (
    <Page title="Tareas" intro={`Escribe la fecha con tus palabras: «pagar la luz el viernes a las 6 de la tarde». Con fecha, te aviso a esa hora${isPhone ? ", aunque cierres la app" : " mientras la app esté abierta"}.`}>
      <form className="row grow" onSubmit={(e) => { e.preventDefault(); add(); }}>
        <input value={said} onChange={(e) => setSaid(e.target.value)} placeholder="Llamar a Ana mañana a las 10" aria-label="Tarea nueva" />
        <button className="primary" disabled={!said.trim()}>Añadir</button>
      </form>
      {!loading && tasks.length === 0 && <Empty title="Nada pendiente">Añade una tarea arriba o pídela hablando.</Empty>}
      {groups.map(([name, items]) => items.length > 0 && (
        <section key={name} className="group">
          <h2>{name}</h2>
          <ul className="tasks">
            {items.map((t) => editing?.id === t.id ? (
              <li key={t.id}>
                <form className="edit" onSubmit={(e) => { e.preventDefault(); run(api.put(`/tasks/${t.id}`, editing)); setEditing(null); }}>
                  <input value={editing.title} aria-label="Nombre" onChange={(e) => setEditing({ ...editing, title: e.target.value })} />
                  <input type="datetime-local" aria-label="Fecha" value={editing.due?.slice(0, 16) ?? ""} onChange={(e) => setEditing({ ...editing, due: e.target.value || null })} />
                  <select aria-label="Repetición" value={editing.repeat} onChange={(e) => setEditing({ ...editing, repeat: e.target.value })}>
                    {Object.entries(REPEAT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                  <button className="primary" disabled={!editing.title.trim()}>Guardar</button>
                  <button type="button" onClick={() => setEditing(null)}>Cancelar</button>
                </form>
              </li>
            ) : (
              <li key={t.id} className={t.done ? "done" : ""}>
                <input type="checkbox" checked={!!t.done} aria-label={t.done ? `Reabrir ${t.title}` : `Completar ${t.title}`} onChange={() => run(api.post(`/tasks/${t.id}/${t.done ? "undo" : "done"}`))} />
                <button className="what" onClick={() => setEditing(t)}>
                  {t.title}
                  {t.due && <small className={name === "Atrasadas" ? "late" : ""}><CalendarClock size={13} />{when(t.due)}{t.repeat && `, ${REPEAT[t.repeat].toLowerCase()}`}</small>}
                </button>
                <button className="icon" aria-label={`Borrar ${t.title}`} title="Borrar" onClick={() => run(api.del(`/tasks/${t.id}`))}><Trash2 size={16} /></button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </Page>
  );
}
