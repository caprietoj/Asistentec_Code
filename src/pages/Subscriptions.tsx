import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { useData, useStore } from "../store";

interface Platform { id: string; name: string; state: "missing" | "signed_out" | "ready" | "connected" | "offline"; provider: string; install: string; through: string }
interface Connected { id: string; type: string; label: string; config: { models?: { chat?: string; vision?: string } }; defaults: { chat?: string } }

const SAYS: Record<Platform["state"], string> = {
  missing: "Falta instalar su programa oficial",
  signed_out: "Falta iniciar sesión con tu cuenta",
  ready: "Sesión iniciada. Lista para conectar",
  connected: "Conectada con tu suscripción",
  offline: "Bloqueada por el modo sin internet",
};
const WAITING = 5 * 60; // segundos que se espera a que termine el inicio de sesión

export default function Subscriptions({ items, changed, useGemini }: { items: Connected[]; changed(): Promise<void>; useGemini(): void }) {
  const [list, reload, loading] = useData<Platform[]>("/subscriptions", []);
  const done = async () => {
    await reload();
    await changed();
  };
  return (
    <section className="group">
      <h2>Con tu suscripción, sin clave</h2>
      <p className="quiet">La app habla a través del programa oficial de cada plataforma. Tú inicias sesión allí, y ella no ve tu contraseña.</p>
      {loading && !list.length ? <p className="quiet" role="status">Mirando qué cuentas tienes listas…</p> : (
        <ul className="providers">
          {list.map((p) => <Row key={p.id} start={p} item={items.find((i) => i.id === p.provider)} done={done} />)}
          <li>
            <div className="provider">
              <span><b>Gemini</b><small>Google no permite usar su suscripción desde otras apps. Su clave se consigue gratis.</small></span>
              <button className="small" onClick={useGemini}>Usar una clave</button>
            </div>
          </li>
        </ul>
      )}
    </section>
  );
}

function Row({ start, item, done }: { start: Platform; item?: Connected; done(): Promise<void> }) {
  const { fail, say } = useStore();
  const [now, setNow] = useState(start);
  const [waiting, setWaiting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [models, setModels] = useState<string[]>([]);
  useEffect(() => setNow(start), [start]);

  const connect = async () => {
    setWaiting(false);
    setBusy(true);
    setError("");
    try {
      await api.post(`/subscriptions/${now.id}/connect`);
      say(`${now.name} está lista`);
      await done();
    } catch (e) {
      if (e instanceof ApiError) setError(e.message);
      else fail(e);
    } finally {
      setBusy(false);
    }
  };

  // Mientras la persona inicia sesión en la otra ventana, se mira cada poco si ya terminó.
  useEffect(() => {
    if (!waiting) return;
    let live = true;
    const end = Date.now() + WAITING * 1000;
    (async () => {
      while (live && Date.now() < end) {
        await new Promise((r) => setTimeout(r, 3000));
        if (!live) return;
        const p = await api.get<Platform>(`/subscriptions/${start.id}`).catch(() => null);
        if (live && p && p.state !== "signed_out") {
          setNow(p);
          if (p.state === "ready") connect();
          else setWaiting(false);
          return;
        }
      }
      if (live) setWaiting(false);
    })();
    return () => { live = false; };
  }, [waiting]);

  const login = async () => {
    setError("");
    try {
      await api.post(`/subscriptions/${now.id}/login`);
      setWaiting(true);
    } catch (e) {
      if (e instanceof ApiError) setError(e.message);
      else fail(e);
    }
  };
  const look = async () => {
    setBusy(true);
    await api.get<Platform>(`/subscriptions/${now.id}`).then(setNow).catch(fail);
    setBusy(false);
  };
  const remove = async () => {
    if (!confirm(`¿Desconectar ${now.name}? Tu sesión en su programa seguirá abierta.`)) return;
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
  return (
    <li>
      <div className="provider">
        <span>
          <b>{now.name}</b>
          <small role="status">
            {busy ? "Comprobando…" : waiting ? "Termina de iniciar sesión en la ventana que se ha abierto" : SAYS[now.state]}
            {now.through && !busy && !waiting ? `, a través de ${now.through}` : ""}
          </small>
          {error && <small className="error">{error}</small>}
        </span>
        {now.state === "missing" && <><button className="small" onClick={() => window.asistentec.openLink(now.install)}>Ver cómo instalarlo</button><button className="small" disabled={busy} onClick={look}>Ya está</button></>}
        {now.state === "signed_out" && <>
          <button className="small" disabled={busy || waiting} onClick={login}>Iniciar sesión</button>
          {/* Algunos programas dicen que no hay sesión hasta que la renuevan: se puede probar igualmente. */}
          <button className="small" disabled={busy} onClick={connect}>Ya la inicié</button>
        </>}
        {now.state === "ready" && <button className="small primary" disabled={busy} onClick={connect}>Conectar</button>}
        {now.state === "connected" && item && <>
          <select aria-label={`Modelo de ${now.name}`} value={model} onFocus={suggest} onMouseEnter={suggest} onChange={(e) => choose(e.target.value)}>
            {[...new Set([model, ...models])].map((m) => <option key={m} value={m}>{m.replace(/^.*\//, "")}</option>)}
          </select>
          <button className="small" onClick={remove}>Desconectar</button>
        </>}
      </div>
    </li>
  );
}
