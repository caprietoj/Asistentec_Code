import { PenLine, Plus, RefreshCw, Reply, Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { useData, useStore } from "../store";
import { Empty, when } from "../ui";

interface Account { id: number; email: string; name: string }
interface Head { uid: string; account: number; email: string; from: string; subject: string; date: string; unread: boolean }
interface Message extends Head { reply_to: string; to: string; message_id: string; text: string; attachments: string[] }
interface Draft { account: number; to: string; subject: string; body: string; reply_id: string; uid?: string }

const person = (from: string) => from.replace(/<.*>/, "").replace(/"/g, "").trim() || from;

export default function MailPage() {
  const { fail, say, state, go } = useStore();
  const [accounts, reloadAccounts, loading] = useData<Account[]>("/mail/accounts", []);
  const [heads, setHeads] = useState<Head[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const [fetching, setFetching] = useState(false);
  const [open, setOpen] = useState<Message | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState("");
  const [wish, setWish] = useState("");

  const load = useCallback(async () => {
    if (!accounts.length) return setHeads([]);
    setFetching(true);
    const results = await Promise.allSettled(accounts.map((a) => api.get<Head[]>(`/mail/${a.id}/inbox`)));
    setHeads(results.flatMap((r) => (r.status === "fulfilled" ? r.value : [])).sort((a, b) => b.date.localeCompare(a.date)));
    setProblems([...new Set(results.flatMap((r) => (r.status === "rejected" ? [r.reason instanceof ApiError ? r.reason.message : "No se pudo leer el correo."] : [])))]);
    setFetching(false);
  }, [accounts]);
  useEffect(() => {
    load();
  }, [load]);

  const read = async (h: Head) => {
    setBusy(`${h.account}:${h.uid}`);
    try {
      setOpen(await api.get<Message>(`/mail/${h.account}/message/${h.uid}`));
      setDraft(null);
      setAdding(false);
    } catch (e) {
      fail(e);
    }
    setBusy("");
  };
  const reply = () => open && setDraft({
    account: open.account, to: open.reply_to, body: "", reply_id: open.message_id, uid: open.uid,
    subject: /^re:/i.test(open.subject) ? open.subject : `Re: ${open.subject}`,
  });
  const suggest = async () => {
    if (!draft?.uid) return;
    setBusy("draft");
    try {
      const { text } = await api.post<{ text: string }>("/mail/draft", { account: draft.account, uid: draft.uid, wish });
      setDraft((d) => d && { ...d, body: text });
    } catch (e) {
      fail(e);
    }
    setBusy("");
  };
  const send = async () => {
    if (!draft) return;
    setBusy("send");
    try {
      await api.post("/mail/send", draft);
      setDraft(null);
      say("Correo enviado");
    } catch (e) {
      fail(e);
    }
    setBusy("");
  };
  const forget = async (a: Account) => {
    if (!confirm(`¿Quitar ${a.email} de la app? Los correos siguen en tu cuenta.`)) return;
    await api.del(`/mail/accounts/${a.id}`).then(reloadAccounts).catch(fail);
    setOpen(null);
  };

  return (
    <div className="split">
      <section className="list">
        <header>
          <h1>Correo</h1>
          <button className="icon" aria-label="Actualizar" title="Actualizar" disabled={fetching || !accounts.length} onClick={load}><RefreshCw size={16} /></button>
          <button className="primary" disabled={!accounts.length} onClick={() => { setAdding(false); setDraft({ account: accounts[0].id, to: "", subject: "", body: "", reply_id: "" }); }}><PenLine size={16} />Escribir</button>
        </header>
        <div className="accounts">
          {accounts.map((a) => <button key={a.id} className="chip" title="Quitar esta cuenta" onClick={() => forget(a)}>{a.email}</button>)}
          <button className="chip add" onClick={() => { setAdding(true); setOpen(null); setDraft(null); }}><Plus size={14} />Añadir cuenta</button>
        </div>
        {problems.map((p) => <p key={p} className="error">{p}</p>)}
        {!loading && !accounts.length && <Empty title="Conecta tu primera cuenta">Puedes añadir varias y verlas juntas.</Empty>}
        {fetching && !heads.length && <p className="quiet">Consultando el correo…</p>}
        <ul>
          {heads.map((h) => (
            <li key={`${h.account}:${h.uid}`}>
              <button className={h.unread ? "unread" : ""} aria-current={open?.uid === h.uid && open.account === h.account ? "true" : undefined} aria-busy={busy === `${h.account}:${h.uid}`} onClick={() => read(h)}>
                <b>{person(h.from)}</b>
                <span>{h.subject}</span>
                <small>{h.date && when(h.date)}{accounts.length > 1 && ` · ${h.email}`}</small>
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section className="detail">
        {adding || (!loading && !accounts.length) ? (
          <AddAccount done={() => { setAdding(false); reloadAccounts(); }} />
        ) : draft ? (
          <form className="fields" onSubmit={(e) => { e.preventDefault(); send(); }}>
            <h2>{draft.reply_id ? "Responder" : "Correo nuevo"}</h2>
            <label>Desde
              <select value={draft.account} disabled={!!draft.reply_id} onChange={(e) => setDraft({ ...draft, account: +e.target.value })}>
                {accounts.map((a) => <option key={a.id} value={a.id}>{a.email}</option>)}
              </select>
            </label>
            <label>Para<input required value={draft.to} onChange={(e) => setDraft({ ...draft, to: e.target.value })} /></label>
            <label>Asunto<input value={draft.subject} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} /></label>
            {draft.uid && (state.ready.chat ? (
              <div className="row grow">
                <input value={wish} onChange={(e) => setWish(e.target.value)} placeholder="Qué quieres decir: acepta y propón el jueves" aria-label="Indicaciones para el borrador" />
                <button type="button" disabled={busy === "draft"} onClick={suggest}><Sparkles size={16} />{busy === "draft" ? "Escribiendo…" : "Proponer texto"}</button>
              </div>
            ) : <p className="quiet">Con una IA conectada puedo proponerte la respuesta. <button type="button" className="link" onClick={() => go("providers")}>Conectar</button></p>)}
            <textarea className="paper" required value={draft.body} aria-label="Texto del correo" onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
            <div className="row">
              <button className="primary" disabled={busy === "send"}>{busy === "send" ? "Enviando…" : "Enviar"}</button>
              <button type="button" onClick={() => setDraft(null)}>Descartar</button>
            </div>
          </form>
        ) : open ? (
          <article className="message">
            <h2>{open.subject || "(sin asunto)"}</h2>
            <p className="quiet">{open.from}<br />{open.date && when(open.date)}, para {open.to}</p>
            <button onClick={reply}><Reply size={16} />Responder</button>
            <div className="body">{open.text || "Este correo no tiene texto."}</div>
            {open.attachments.length > 0 && <p className="quiet">Adjuntos (ábrelos en tu correo habitual): {open.attachments.join(", ")}</p>}
          </article>
        ) : <Empty title="Elige un correo para leerlo">Leerlo aquí no lo marca como leído en tu cuenta.</Empty>}
      </section>
    </div>
  );
}

function AddAccount({ done }: { done(): void }) {
  const { fail, say } = useStore();
  const [f, setF] = useState({ email: "", name: "", password: "", imap_host: "", imap_port: 993, smtp_host: "", smtp_port: 465 });
  const [hint, setHint] = useState<{ note: string; known: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: k.endsWith("port") ? +e.target.value : e.target.value });

  const suggest = async () => {
    if (!/@.+\..+/.test(f.email)) return;
    try {
      const { note, known, ...hosts } = await api.get<typeof f & { note: string; known: boolean }>("/mail/suggest", { email: f.email });
      setF((old) => ({ ...old, ...hosts }));
      setHint({ note, known });
    } catch (e) {
      fail(e);
    }
  };
  const add = async () => {
    setBusy(true);
    try {
      await api.post("/mail/accounts", f);
      say("Cuenta conectada");
      done();
    } catch (e) {
      fail(e);
    }
    setBusy(false);
  };

  return (
    <form className="fields narrow" onSubmit={(e) => { e.preventDefault(); add(); }}>
      <h2>Añadir una cuenta</h2>
      <label>Dirección<input type="email" required value={f.email} onChange={set("email")} onBlur={suggest} placeholder="nombre@ejemplo.com" /></label>
      {hint?.note && <p className="notice">{hint.note}</p>}
      <label>Tu nombre<input value={f.name} onChange={set("name")} placeholder="Como lo verán los demás" /></label>
      <label>Contraseña de aplicación<input type="password" required autoComplete="off" value={f.password} onChange={set("password")} /></label>
      <details open={hint ? !hint.known : false}>
        <summary>Servidores</summary>
        <div className="pair"><label>Entrada (IMAP)<input required value={f.imap_host} onChange={set("imap_host")} /></label><label>Puerto<input type="number" value={f.imap_port} onChange={set("imap_port")} /></label></div>
        <div className="pair"><label>Salida (SMTP)<input required value={f.smtp_host} onChange={set("smtp_host")} /></label><label>Puerto<input type="number" value={f.smtp_port} onChange={set("smtp_port")} /></label></div>
      </details>
      <button className="primary" disabled={busy}>{busy ? "Comprobando…" : "Comprobar y añadir"}</button>
    </form>
  );
}
