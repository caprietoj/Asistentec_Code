import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Alert } from "../api";
import { device, isPhone } from "../phone";
import { useData, useStore } from "../store";
import { Page } from "../ui";

interface Scan { state: "idle" | "running" | "done" | "failed"; folder: string; checked: number; found: { level: string; what: string; path: string }[]; truncated: boolean; antivirus: boolean; error: string }
interface Status { antivirus: boolean; scan: Scan; alerts: Alert[]; watch: string[] }

export default function Safety() {
  const { state, fail, save } = useStore();
  const [s, reload] = useData<Status | null>("/safety", null);
  const [folder, setFolder] = useState(state.settings.folders[0]);
  const [password, setPassword] = useState("");
  const [count, setCount] = useState<number | null>(null);
  const [email, setEmail] = useState("");
  const [breaches, setBreaches] = useState<{ email: string; names: string[] } | null>(null);
  const [busy, setBusy] = useState("");
  const running = s?.scan.state === "running";

  useEffect(() => {
    if (!running) return;
    const t = setInterval(reload, 700);
    return () => clearInterval(t);
  }, [running, reload]);

  const run = async (name: string, fn: () => Promise<void>) => {
    setBusy(name);
    try {
      await fn();
    } catch (e) {
      fail(e);
    }
    setBusy("");
  };

  return (
    <Page title="Seguridad" intro="Revisa carpetas y comprueba si tus datos aparecen en filtraciones conocidas.">
      {s && s.alerts.length > 0 && (
        <section className="group">
          <h2>Alertas</h2>
          <ul className="tasks">
            {s.alerts.map((a) => (
              <li key={a.id}>
                <span className="what"><b>{a.title}</b><small>{a.detail}</small></span>
                <button className="icon" aria-label="Descartar alerta" title="Descartar" onClick={() => api.del(`/safety/alerts/${a.id}`).then(reload).catch(fail)}><X size={16} /></button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="panel">
        <h2>Revisar una carpeta</h2>
        <p>Busca nombres engañosos y claves o contraseñas escritas a la vista{s?.antivirus ? ", y pasa el antivirus ClamAV." : "."}</p>
        {s && !s.antivirus && <p className="notice">{isPhone ? "Esta revisión no detecta virus: Android no deja que una app revise a las demás. De eso se encarga Play Protect."
          : window.asistentec?.platform === "windows" ? "Esta revisión no detecta virus: de eso ya se encarga el antivirus de Windows. Si instalas «ClamAV», también se usará aquí."
            : "No hay antivirus instalado, así que esta revisión no detecta virus. Instala «ClamAV» desde tu tienda de software y se usará solo."}</p>}
        <div className="row grow">
          <select value={folder} aria-label="Carpeta" onChange={(e) => setFolder(e.target.value)}>
            {state.settings.folders.map((f) => <option key={f} value={f}>{isPhone ? "La carpeta del asistente" : f}</option>)}
          </select>
          <button className="primary" disabled={running} onClick={() => run("scan", async () => { await api.post("/safety/scan", { path: folder }); await reload(); })}>{running ? `Revisando, ${s.scan.checked} archivos…` : "Revisar"}</button>
        </div>
        {s?.scan.state === "done" && (
          <>
            <p><b>{s.scan.found.length === 0 ? `Sin avisos en ${s.scan.checked} archivos.` : `${s.scan.found.length} avisos en ${s.scan.checked} archivos.`}</b>{!s.scan.antivirus && " No se buscaron virus."}{s.scan.truncated && " La carpeta es muy grande y no se revisó entera."}</p>
            <ul className="found">{s.scan.found.map((f, i) => <li key={i} className={f.level}><b>{f.what}</b><small>{f.path}</small></li>)}</ul>
          </>
        )}
        {s?.scan.error && <p className="error">{s.scan.error}</p>}
      </section>

      <section className="panel">
        <h2>¿Se ha filtrado una contraseña?</h2>
        <p>Tu contraseña no sale del {device}: solo se envían cinco caracteres de su huella cifrada.</p>
        <form className="row grow" onSubmit={(e) => { e.preventDefault(); run("password", async () => { setCount((await api.post<{ count: number }>("/safety/password", { value: password })).count); setPassword(""); }); }}>
          <input type="password" autoComplete="off" value={password} aria-label="Contraseña" onChange={(e) => { setPassword(e.target.value); setCount(null); }} />
          <button className="primary" disabled={!password || busy === "password"}>Comprobar</button>
        </form>
        {count !== null && <p className={count ? "error" : "good"}>{count ? `Aparece ${count.toLocaleString("es")} veces en filtraciones. Cámbiala donde la uses.` : "No aparece en ninguna filtración conocida."}</p>}
      </section>

      <section className="panel">
        <h2>¿Se ha filtrado tu correo?</h2>
        <p>La dirección se envía al servicio público XposedOrNot para consultarla.</p>
        <form className="row grow" onSubmit={(e) => { e.preventDefault(); run("email", async () => { const names = (await api.post<{ breaches: string[] }>("/safety/email", { value: email })).breaches; setBreaches({ email: email.trim(), names }); }); }}>
          <input type="email" value={email} aria-label="Dirección de correo" placeholder="nombre@ejemplo.com" onChange={(e) => setEmail(e.target.value)} />
          <button className="primary" disabled={!email || busy === "email"}>{busy === "email" ? "Consultando…" : "Comprobar"}</button>
        </form>
        {breaches && (
          <>
            <p className={breaches.names.length ? "error" : "good"}>{breaches.names.length ? `Aparece en ${breaches.names.length} filtraciones: ${breaches.names.join(", ")}.` : "No aparece en filtraciones conocidas."}</p>
            {!s?.watch.includes(breaches.email) && <button onClick={() => save({ watch_emails: [...(s?.watch ?? []), breaches.email] }).then(reload)}>Avisarme si aparece en otra</button>}
          </>
        )}
        {s && s.watch.length > 0 && (
          <div className="chips">
            <span className="quiet">Vigilando dos veces al día:</span>
            {s.watch.map((w) => <button key={w} className="chip" title="Dejar de vigilar" onClick={() => save({ watch_emails: s.watch.filter((x) => x !== w) }).then(reload)}>{w}<X size={13} /></button>)}
          </div>
        )}
      </section>
    </Page>
  );
}
