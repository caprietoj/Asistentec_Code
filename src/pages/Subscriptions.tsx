import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { device, isPhone } from "../phone";
import { useData, useStore } from "../store";

interface Platform {
  id: string; name: string; state: "missing" | "signed_out" | "ready" | "connected" | "offline"; provider: string; install: string; through: string;
  /** Se inicia sesión en el navegador, sin instalar nada. */
  inside: boolean;
  waiting: boolean; url: string; code: string; error: string;
  setup: "" | "download" | "window"; loading: number | null;
}
interface Connected { id: string; type: string; label: string; config: { models?: { chat?: string; vision?: string } }; defaults: { chat?: string } }

const SAYS: Record<Platform["state"], string> = {
  missing: "Falta instalar su programa oficial",
  signed_out: "Entra con tu cuenta",
  ready: "Sesión iniciada. Lista para conectar",
  connected: "Conectada con tu suscripción",
  offline: "Bloqueada por el modo sin internet",
};
const PATIENCE = 10 * 60; // segundos que se espera a que termine en la otra ventana

export default function Subscriptions({ items, changed, useKey }: { items: Connected[]; changed(): Promise<void>; useKey(name: "Google" | "Claude"): void }) {
  const { go, pc } = useStore();
  const [list, reload, loading] = useData<Platform[]>("/subscriptions", []);
  const done = async () => {
    await reload();
    await changed();
  };
  return (
    <section className="group">
      <h2>Con tu suscripción, sin clave</h2>
      <p className="quiet">Inicias sesión en la página de cada plataforma. La app no ve tu contraseña.</p>
      {loading && !list.length ? <p className="quiet" role="status">Mirando qué cuentas tienes listas…</p> : (
        <ul className="providers">
          {list.map((p) => <Row key={p.id} start={p} item={items.find((i) => i.id === p.provider)} done={done} />)}
          {isPhone && (
            <li>
              <div className="provider">
                <span><b>Grok y GitHub Copilot</b><small>Solo se pueden usar con su programa de ordenador. {pc ? "Conéctalas en tu PC y elige «Mi PC» en el inicio." : "Une tu PC y dales órdenes desde aquí."}</small></span>
                {!pc && <button className="small" onClick={() => go("link")}>Unir mi PC</button>}
              </div>
            </li>
          )}
          <li>
            <div className="provider">
              <span><b>Gemini</b><small>Google no permite usar su suscripción desde otras apps. Su clave se consigue gratis.</small></span>
              <button className="small" onClick={() => useKey("Google")}>Usar una clave</button>
            </div>
          </li>
          {!list.some((p) => p.id === "claude") && (
            <li>
              <div className="provider">
                <span><b>Claude</b><small>Anthropic no permite usar su suscripción desde otras apps. Funciona con una clave, que se paga por uso.</small></span>
                <button className="small" onClick={() => useKey("Claude")}>Usar una clave</button>
              </div>
            </li>
          )}
        </ul>
      )}
    </section>
  );
}

function Row({ start, item, done }: { start: Platform; item?: Connected; done(): Promise<void> }) {
  const { fail, say } = useStore();
  const [now, setNow] = useState(start);
  const [watch, setWatch] = useState<"" | "login" | "setup">(start.waiting ? "login" : start.loading !== null ? "setup" : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(start.error);
  const [models, setModels] = useState<string[]>([]);
  useEffect(() => setNow(start), [start]);

  const attempt = async (what: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await what();
      return true;
    } catch (e) {
      if (e instanceof ApiError) setError(e.message);
      else fail(e);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const connect = async () => {
    setWatch("");
    if (!await attempt(() => api.post(`/subscriptions/${now.id}/connect`))) return;
    say(`${now.name} está lista`);
    await done();
  };

  // Mientras la persona termina en la otra ventana, o se descarga el programa, se mira cada poco cómo va.
  useEffect(() => {
    if (!watch) return;
    let live = true;
    const end = Date.now() + PATIENCE * 1000;
    if (start.inside) window.asistentec.hold?.("login", true);
    (async () => {
      while (live && Date.now() < end) {
        await new Promise((r) => setTimeout(r, watch === "setup" ? 1000 : 2000));
        if (!live) return;
        const p = await api.get<Platform>(`/subscriptions/${start.id}`).catch(() => null);
        if (!live || !p) continue;
        setNow(p);
        if (p.waiting || p.loading !== null) continue;
        if (watch === "setup") {
          if (p.state === "missing" && !p.error) continue; // el instalador sigue abierto
        } else if (p.inside) {
          if (p.state === "connected" && !p.error) {
            say(p.id === "chatgpt" ? "Listo. Estás usando tu plan de ChatGPT." : `${p.name} está lista`);
            setWatch("");
            return void done();
          }
        } else if (p.state === "signed_out") continue;
        setError(p.error);
        setWatch("");
        if (watch === "login" && p.state === "ready") connect();
        return;
      }
      if (live) setWatch("");
    })();
    return () => {
      live = false;
      if (start.inside) window.asistentec.hold?.("login", false);
    };
  }, [watch]);

  const login = () => attempt(async () => {
    const { url, code } = await api.post<{ url: string; code: string }>(`/subscriptions/${now.id}/login`);
    setNow({ ...now, url, code, waiting: !!url });
    if (url) await window.asistentec.openLink(url);
    setWatch("login");
  });
  const cancel = () => {
    setWatch("");
    setNow({ ...now, url: "", code: "", waiting: false });
    if (now.inside) api.del(`/subscriptions/${now.id}/login`).catch(fail);
  };
  const setup = () => {
    if (now.setup === "window" && !confirm(`Se abrirá una ventana con el instalador oficial de ${now.name}, que se descarga de su web. ¿Seguimos?`)) return;
    attempt(async () => {
      await api.post(`/subscriptions/${now.id}/setup`);
      setWatch("setup");
    });
  };
  const look = () => attempt(async () => setNow(await api.get<Platform>(`/subscriptions/${now.id}`)));
  const own = !!item && item.type === now.id; // la sesión la guarda la app, no el programa oficial
  const remove = async () => {
    if (!confirm(`¿Desconectar ${now.name}? ${own ? `Se cerrará la sesión en este ${device}.` : "Tu sesión en su programa seguirá abierta."}`)) return;
    await api.del(`/providers/${now.provider}`).catch(fail);
    await done();
  };
  const choose = async (model: string) => {
    const { chat: _, vision: __, ...rest } = item!.config.models ?? {};
    await api.put(`/providers/${item!.id}`, { type: item!.type, label: item!.label, config: { ...item!.config, models: { ...rest, chat: model, vision: model } } }).catch(fail);
    await done();
  };
  const suggest = () => {
    if (!models.length && item) api.get<string[]>(`/providers/${item.id}/models`).then(setModels).catch(() => {});
  };

  const model = item?.config.models?.chat || item?.defaults.chat || "";
  const state = watch ? "" : now.state; // esperando, los botones son otros
  return (
    <li>
      <div className="provider">
        <span>
          <b>{now.name}</b>
          <small role="status">
            {busy ? "Un momento…"
              : watch === "setup" ? (now.setup === "window" ? "Sigue los pasos en la ventana que se ha abierto" : "Descargando su programa oficial…")
              : watch ? (now.inside ? "Termina en el navegador y vuelve aquí" : "Termina de iniciar sesión en la ventana que se ha abierto")
              : state === "connected" && own && now.id === "chatgpt" ? "Usando tu plan de ChatGPT"
              : SAYS[now.state]}
            {now.through && !busy && !watch ? `, a través de ${now.through}` : ""}
          </small>
          {watch === "login" && now.code && <small>Comprueba que la página muestra este código: <b className="code">{now.code}</b></small>}
          {error && <small className="error">{error}</small>}
        </span>
        {watch === "login" && now.url && <button className="small" onClick={() => window.asistentec.openLink(now.url)}>Abrir otra vez</button>}
        {watch === "login" && <button className="small" onClick={cancel}>Cancelar</button>}
        {watch === "setup" && now.loading !== null && <progress max={1} value={now.loading} aria-label={`Descarga del programa de ${now.name}`} />}
        {watch === "setup" && now.setup === "window" && <button className="small" onClick={cancel}>Cerrar</button>}
        {state === "missing" && now.setup && <button className="small primary" disabled={busy} onClick={setup}>Instalar</button>}
        {state === "missing" && !now.setup && <button className="small" onClick={() => window.asistentec.openLink(now.install)}>Ver cómo instalarlo</button>}
        {state === "missing" && now.setup !== "download" && <button className="small" disabled={busy} onClick={look}>Ya está</button>}
        {state === "signed_out" && <button className="small primary" disabled={busy} onClick={login}>{now.id === "chatgpt" ? "Continuar con ChatGPT" : "Iniciar sesión"}</button>}
        {/* Algunos programas dicen que no hay sesión hasta que la renuevan: se puede probar igualmente. */}
        {state === "signed_out" && !now.inside && <button className="small" disabled={busy} onClick={connect}>Ya la inicié</button>}
        {state === "ready" && <button className="small primary" disabled={busy} onClick={connect}>Conectar</button>}
        {state === "connected" && item && <>
          <select aria-label={`Modelo de ${now.name}`} value={model} onFocus={suggest} onMouseEnter={suggest} onChange={(e) => choose(e.target.value)}>
            {[...new Set([model, ...models])].map((m) => <option key={m} value={m}>{m.replace(/^.*\//, "")}</option>)}
          </select>
          {own && now.id === "chatgpt" && <button className="small" onClick={() => window.asistentec.openLink("https://chatgpt.com/settings/usage")}>Ver mi uso</button>}
          <button className="small" onClick={remove}>Desconectar</button>
        </>}
      </div>
    </li>
  );
}
