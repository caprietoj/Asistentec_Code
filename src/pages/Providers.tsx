import { Cloud, Download, MonitorCheck, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, type Capability } from "../api";
import { device, isPhone } from "../phone";
import { useData, useStore } from "../store";
import { Page } from "../ui";
import Subscriptions from "./Subscriptions";

interface Item { id: string; type: string; label: string; config: Config; has_key: boolean; local: boolean; capabilities: Capability[]; defaults: Partial<Record<Capability, string>> }
interface Config { platform?: string; base_url?: string; voice?: string; capabilities?: Capability[]; models?: Partial<Record<Capability, string>> }
interface Pack { id: string; title: string; detail: string; mb: number; installed: boolean; job: { state: string; done: number; error: string } | null }

const JOBS: [Capability, string, string][] = [
  ["chat", "Conversar", "Responder, redactar y usar las herramientas"],
  ["vision", "Ver imágenes", "Cámara y pantalla"],
  ["transcribe", "Escuchar", "Pasar tu voz a texto"],
  ["tts", "Hablar", "Leer las respuestas en voz alta"],
  ["embed", "Buscar por significado", "Encontrar notas aunque no coincidan las palabras"],
];

const PRESETS: { name: string; type: string; key: boolean; link?: string; config: Config; note?: string }[] = [
  { name: "Google Gemini", type: "gemini", key: true, link: "https://aistudio.google.com/apikey", config: {} },
  { name: "ChatGPT (OpenAI)", type: "openai", key: true, link: "https://platform.openai.com/api-keys", config: {}, note: "Esta clave se paga aparte, por uso. Para usar tu suscripción, conecta ChatGPT en la lista de arriba." },
  { name: "Ollama", type: "ollama", key: false, link: "https://ollama.com/download", config: { base_url: isPhone ? "http://192.168.1.10:11434" : "http://127.0.0.1:11434" }, note: isPhone ? "Usa los modelos de tu ordenador por la wifi de casa. Escribe la dirección de ese ordenador." : "Instala Ollama y descarga un modelo. Todo queda en tu ordenador." },
  { name: "llama.cpp", type: "compatible", key: false, config: { base_url: "http://127.0.0.1:8080/v1", capabilities: ["chat"] } },
  { name: "LM Studio", type: "compatible", key: false, config: { base_url: "http://127.0.0.1:1234/v1", capabilities: ["chat"] } },
  { name: "Claude (Anthropic)", type: "compatible", key: true, link: "https://platform.claude.com/settings/keys", config: { base_url: "https://api.anthropic.com/v1", capabilities: ["chat", "vision"] } },
  { name: "OpenRouter", type: "compatible", key: true, link: "https://openrouter.ai/keys", config: { base_url: "https://openrouter.ai/api/v1", capabilities: ["chat", "vision"] } },
  { name: "Groq", type: "compatible", key: true, link: "https://console.groq.com/keys", config: { base_url: "https://api.groq.com/openai/v1", capabilities: ["chat", "transcribe"], models: { transcribe: "whisper-large-v3-turbo" } } },
  { name: "Mistral", type: "compatible", key: true, link: "https://console.mistral.ai/api-keys", config: { base_url: "https://api.mistral.ai/v1", capabilities: ["chat", "vision"] } },
  { name: "Otro compatible", type: "compatible", key: true, config: { base_url: "https://", capabilities: ["chat"] }, note: "Sirve cualquier servicio que use el formato de OpenAI." },
];

export default function Providers() {
  const { state, refresh, save } = useStore();
  const [data, reload] = useData<{ items: Item[] }>("/providers", { items: [] });
  const [adding, setAdding] = useState<(typeof PRESETS)[0] | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const mine = data.items.filter((p) => p.type !== "local" && !p.config.platform);
  const done = async () => {
    setAdding(null);
    setEditing(null);
    await reload();
    await refresh();
  };

  return (
    <Page title="Proveedores de IA" intro="Conecta las que quieras y decide cuál hace cada cosa. Puedes cambiarlas sin perder tus notas ni tus conversaciones.">
      {!isPhone && <Subscriptions items={data.items} useGemini={() => setAdding(PRESETS[0])} changed={async () => { await reload(); await refresh(); }} />}

      <section className="group">
        <h2>{isPhone ? "Con una clave" : "Con una clave o en tu ordenador"}</h2>
        {isPhone && <p className="quiet">La de Gemini se consigue gratis en un minuto. Las suscripciones solo se pueden usar desde el ordenador.</p>}
        <ul className="providers">
          {mine.map((p) => (
            <li key={p.id}>
              {editing === p.id ? <Form item={p} close={() => setEditing(null)} done={done} /> : (
                <div className="provider">
                  {p.local ? <MonitorCheck size={18} /> : <Cloud size={18} />}
                  <span><b>{p.label}</b><small>{p.local ? "En tu ordenador" : state.settings.offline ? "Bloqueada por el modo sin internet" : p.has_key ? "Por internet, con tu clave" : "Por internet, sin clave"}</small></span>
                  <button className="small" onClick={() => setEditing(p.id)}>Configurar</button>
                </div>
              )}
            </li>
          ))}
        </ul>
        {adding ? <Form key={adding.name} preset={adding} close={() => setAdding(null)} done={done} /> : (
          <div className="chips">
            {PRESETS.map((p) => <button key={p.name} className="chip" onClick={() => setAdding(p)}><Plus size={14} />{p.name}</button>)}
          </div>
        )}
        <p className="quiet">{state.keys === "keyring" ? "Las claves se guardan en el llavero de tu sistema." : isPhone ? "Las claves se guardan en el espacio privado de la app, que las demás no pueden leer." : "Tu sistema no tiene llavero, así que las claves se guardan en un archivo que solo tu usuario puede leer."}</p>
      </section>

      <section className="group">
        <h2>Quién hace cada cosa</h2>
        <div className="jobs">
          {JOBS.map(([c, name, detail]) => <Job key={c} capability={c} name={name} detail={detail} items={data.items} />)}
        </div>
      </section>

      <Packs />
      {state.settings.offline && <p className="notice">El modo sin internet está activado: solo se usan IA que estén en tu {device}. <button className="link" onClick={() => save({ offline: false })}>Desactivar</button></p>}
    </Page>
  );
}

function Job({ capability, name, detail, items }: { capability: Capability; name: string; detail: string; items: Item[] }) {
  const { state, save } = useStore();
  const route = state.settings.routes[capability];
  const able = items.filter((p) => p.capabilities.includes(capability));
  const chosen = able.find((p) => p.id === route?.provider);
  const [models, setModels] = useState<string[]>([]);
  const [model, setModel] = useState(route?.model ?? "");
  const now = state.ready[capability];
  const set = (provider: string, m = "") => {
    setModel(m);
    const { [capability]: _, ...rest } = state.settings.routes;
    save({ routes: provider ? { ...rest, [capability]: { provider, model: m } } : rest });
  };
  const suggest = () => {
    if (chosen && chosen.type !== "local" && !models.length) api.get<string[]>(`/providers/${chosen.id}/models`).then(setModels).catch(() => {});
  };
  return (
    <div className="job">
      <span><b>{name}</b><small>{detail}</small></span>
      <select aria-label={`Quién se encarga de ${name.toLowerCase()}`} value={route?.provider ?? ""} onChange={(e) => { setModels([]); set(e.target.value); }}>
        <option value="">Automático</option>
        {able.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
        <option value="none">Nadie</option>
      </select>
      {chosen && chosen.type !== "local" ? (
        <>
          <input aria-label={`Modelo para ${name.toLowerCase()}`} list={`models-${capability}`} value={model} placeholder={chosen.config.models?.[capability] || chosen.defaults[capability] || "Nombre del modelo"}
            onFocus={suggest} onChange={(e) => setModel(e.target.value)} onBlur={() => model !== (route?.model ?? "") && set(chosen.id, model.trim())} />
          <datalist id={`models-${capability}`}>{models.map((m) => <option key={m} value={m} />)}</datalist>
        </>
      ) : <span className="quiet">{now ? `${now.by}, ${now.model}` : capability === "chat" ? "Motor básico" : isPhone && ["transcribe", "tts"].includes(capability) ? "La voz del teléfono" : "Sin preparar"}</span>}
    </div>
  );
}

function Form({ preset, item, close, done }: { preset?: (typeof PRESETS)[0]; item?: Item; close(): void; done(): Promise<void> }) {
  const { fail, say } = useStore();
  const type = preset?.type ?? item!.type;
  const [label, setLabel] = useState(preset?.name ?? item!.label);
  const [config, setConfig] = useState<Config>(preset?.config ?? item!.config);
  const [key, setKey] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [id, setId] = useState(item?.id ?? "");
  const skills = config.capabilities ?? [];
  const model = config.models?.chat ?? "";
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => { form.current?.scrollIntoView({ block: "center" }); }, []);

  // Guardar y comprobar van juntos: si la comprobación falla, lo escrito no se pierde.
  const check = async () => {
    setBusy(true);
    setResult(null);
    const body = { type, label, config, key: key || null };
    try {
      const saved = id ? await api.put<Item>(`/providers/${id}`, body) : await api.post<Item>("/providers", body);
      setId(saved.id);
      const found = await api.get<string[]>(`/providers/${saved.id}/models`);
      setModels(found);
      const wanted = model || saved.defaults.chat;
      if (!found.length) setResult({ ok: false, text: "Conecta, pero no tiene ningún modelo instalado todavía." });
      else if (!wanted || !found.includes(wanted)) setResult({ ok: false, text: wanted ? `Conecta, pero el modelo «${wanted}» no está disponible. Elige uno de la lista.` : "Conecta. Elige ahora un modelo de la lista." });
      else {
        say(`${label} está listo`);
        return done();
      }
    } catch (e) {
      if (e instanceof ApiError) setResult({ ok: false, text: e.message });
      else fail(e);
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!confirm(`¿Quitar ${label}? También se borra su clave.`)) return;
    await api.del(`/providers/${id}`).catch(fail);
    done();
  };

  return (
    <form ref={form} className="panel fields" onSubmit={(e) => { e.preventDefault(); check(); }}>
      <h3>{preset ? `Conectar ${preset.name}` : `Configurar ${item!.label}`}</h3>
      {preset?.note && <p className="quiet">{preset.note}</p>}
      <label>Nombre<input value={label} required onChange={(e) => setLabel(e.target.value)} /></label>
      {(type === "compatible" || type === "ollama") && <label>Dirección<input required value={config.base_url ?? ""} onChange={(e) => setConfig({ ...config, base_url: e.target.value.trim() })} /></label>}
      {(preset?.key ?? type !== "ollama") && (
        <label>Clave
          <input type="password" autoComplete="off" value={key} placeholder={item?.has_key ? "Guardada. Escribe otra para cambiarla" : ""} onChange={(e) => setKey(e.target.value)} />
          {preset?.link && <button type="button" className="link" onClick={() => window.asistentec.openLink(preset.link!)}>Conseguir una clave</button>}
        </label>
      )}
      {preset && !preset.key && preset.link && <button type="button" className="link" onClick={() => window.asistentec.openLink(preset.link!)}>Descargar {preset.name}</button>}
      <label>Modelo para conversar
        <input list="form-models" value={model} placeholder="El recomendado" onChange={(e) => setConfig({ ...config, models: { ...config.models, chat: e.target.value, ...(skills.includes("vision") || type !== "compatible" ? { vision: e.target.value } : {}) } })} />
        <datalist id="form-models">{models.map((m) => <option key={m} value={m} />)}</datalist>
      </label>
      {type === "compatible" && (
        <fieldset>
          <legend>Qué sabe hacer este servicio</legend>
          {JOBS.map(([c, name]) => (
            <label key={c} className="check"><input type="checkbox" checked={skills.includes(c)} onChange={(e) => setConfig({ ...config, capabilities: e.target.checked ? [...skills, c] : skills.filter((x) => x !== c) })} />{name}</label>
          ))}
        </fieldset>
      )}
      {result && <p className={result.ok ? "good" : "error"} role="status">{result.text}</p>}
      <div className="row">
        <button className="primary" disabled={busy}>{busy ? "Comprobando…" : "Guardar y comprobar"}</button>
        <button type="button" onClick={id && !item ? done : close}>{id ? "Cerrar" : "Cancelar"}</button>
        {item && <button type="button" className="danger" onClick={remove}>Quitar</button>}
      </div>
    </form>
  );
}

export function Packs({ only, after }: { only?: string; after?(): void }) {
  const { fail, refresh } = useStore();
  const [all, reload] = useData<Pack[]>("/packs", []);
  const packs = only ? all.filter((p) => p.id === only) : all;
  const running = packs.some((p) => p.job && ["running", "cancelling"].includes(p.job.state));
  const ready = packs.filter((p) => p.installed).length;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(reload, 800);
    return () => clearInterval(t);
  }, [running, reload]);
  useEffect(() => {
    if (packs.length) refresh();
    if (ready) after?.();
  }, [ready]);
  const run = (p: Promise<unknown>) => p.then(reload).catch(fail);
  if (!packs.length) return null; // en el móvil no hay paquetes

  return (
    <section className={only ? "" : "group"}>
      {!only && <h2>Para funcionar sin internet</h2>}
      {!only && <p className="quiet">Se descargan una sola vez y después trabajan dentro de tu ordenador.</p>}
      <ul className="packs">
        {packs.map((p) => {
          const on = p.job && ["running", "cancelling"].includes(p.job.state);
          return (
            <li key={p.id}>
              <span><b>{p.title}</b><small>{p.detail}</small>{p.job?.error && <small className="error">{p.job.error}</small>}</span>
              {on && <progress max={p.mb * 1e6} value={p.job!.done} aria-label={`Descarga de ${p.title}`} />}
              {p.installed ? <span className="good">Listo</span> : on ? (
                <button className="small" onClick={() => run(api.del(`/packs/${p.id}`))}>Cancelar</button>
              ) : (
                <button className="small" onClick={() => run(api.post(`/packs/${p.id}`))}><Download size={14} />{p.mb >= 1000 ? `${(p.mb / 1000).toFixed(1).replace(".", ",")} GB` : `${p.mb} MB`}</button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
