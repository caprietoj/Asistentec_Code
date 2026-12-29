import { Trash2 } from "lucide-react";
import { api } from "../api";
import { useData, useStore } from "../store";
import { Empty, Extras, Text, when } from "../ui";

export default function History() {
  const { turns, conversation, busy, open, fail, state } = useStore();
  const [past, reload] = useData<{ id: number; title: string; created: string }[]>("/conversations", []);
  const remove = async () => {
    if (conversation === null || !confirm("¿Borrar esta conversación?")) return;
    await api.del(`/conversations/${conversation}`).catch(fail);
    await open(null);
    reload();
  };
  return (
    <div className="split">
      <section className="list">
        <header><h1>Historial</h1></header>
        {past.length === 0 && <Empty title="Todavía no hay nada">Aquí queda lo que habléis.</Empty>}
        <ul>
          {past.map((c) => (
            <li key={c.id}>
              <button disabled={busy} aria-current={c.id === conversation ? "true" : undefined} onClick={() => open(c.id)}>
                <b>{c.title}</b>
                <small>{when(c.created)}</small>
              </button>
            </li>
          ))}
        </ul>
      </section>
      <section className="detail">
        {turns.length ? (
          <>
            <ol className="script">
              {turns.map((t) => (
                <li key={t.key} className={t.role}>
                  <b>{t.role === "user" ? state.settings.person_name || "Tú" : state.settings.assistant_name}</b>
                  <div>
                    {t.images.map((i, n) => <img key={n} src={`data:image/jpeg;base64,${i}`} alt="Imagen enviada" />)}
                    {t.role === "user" ? <p>{t.text}</p> : <>{t.text && <Text>{t.text}</Text>}<Extras turn={t} live={busy && t === turns[turns.length - 1]} /></>}
                  </div>
                </li>
              ))}
            </ol>
            <button className="danger small" disabled={busy || conversation === null} onClick={remove}><Trash2 size={15} />Borrar conversación</button>
          </>
        ) : <Empty title="Elige una conversación para releerla">Podrás seguirla donde la dejaste.</Empty>}
      </section>
    </div>
  );
}
