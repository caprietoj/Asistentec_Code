import { ArrowLeft, File, FilePlus2, Folder, FolderPlus, X } from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import { isPhone } from "../phone";
import { useData, useStore } from "../store";
import { Empty, size, when } from "../ui";

interface Entry { name: string; path: string; dir: boolean; size: number; modified: string; missing?: boolean }
interface Opened { path: string; name: string; kind: string; text: string; editable: boolean }

export default function Files() {
  const { fail, say, state, save, ask, go } = useStore();
  const [path, setPath] = useState("");
  const [folder, reload] = useData<{ path: string; parent: string | null; entries: Entry[] }>(`/files?path=${encodeURIComponent(path)}`, { path: "", parent: null, entries: [] });
  const [open, setOpen] = useState<Opened | null>(null);
  const [text, setText] = useState("");
  const [name, setName] = useState<string | null>(null);
  const dirty = !!open && text !== open.text;
  const leave = () => !dirty || confirm("Hay cambios sin guardar. ¿Descartarlos?");

  const enter = async (e: Entry) => {
    if (e.missing) {
      say("Esta carpeta se creará cuando guardes el primer archivo.");
      return;
    }
    if (e.dir) return setPath(e.path);
    if (!leave()) return;
    try {
      const f = await api.get<Opened>("/files/read", { path: e.path });
      setOpen(f);
      setText(f.text);
    } catch (err) {
      fail(err);
    }
  };
  const store = async () => {
    if (!open) return;
    try {
      const { backup } = await api.put<{ backup: string }>("/files", { path: open.path, text });
      setOpen({ ...open, text });
      say(backup ? "Guardado. La versión anterior quedó en copias de seguridad." : "Guardado");
      reload();
    } catch (e) {
      fail(e);
    }
  };
  const create = async () => {
    if (!name?.trim() || !leave()) return;
    const file = /\.\w+$/.test(name) ? name.trim() : `${name.trim()}.md`;
    if (folder.entries.some((e) => e.name === file)) return say("Ya hay un archivo con ese nombre.", "bad");
    try {
      const made = await api.put<{ path: string }>("/files", { path: `${path || state.settings.folders[0]}/${file}`, text: "" });
      const f = await api.get<Opened>("/files/read", { path: made.path });
      setOpen(f);
      setText(f.text);
      setName(null);
      reload();
    } catch (e) {
      fail(e);
    }
  };
  const allow = async () => {
    const chosen = await window.asistentec.pickFolder();
    if (!chosen) return;
    await save({ folders: [...state.settings.folders, chosen] });
    reload();
  };
  const revoke = async (e: Entry) => {
    await save({ folders: state.settings.folders.filter((f) => f !== e.path) });
    reload();
  };

  return (
    <div className="split">
      <section className="list">
        <header>
          <h1>Archivos</h1>
          {path === "" && !isPhone && <button onClick={allow}><FolderPlus size={16} />Permitir carpeta</button>}
          <button className="primary" onClick={() => setName("")}><FilePlus2 size={16} />Nuevo</button>
        </header>
        {name !== null && (
          <form className="row grow" onSubmit={(e) => { e.preventDefault(); create(); }}>
            <input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="informe.docx, ideas.md…" aria-label="Nombre del archivo" />
            <button className="primary" disabled={!name.trim()}>Crear</button>
            <button type="button" onClick={() => setName(null)}>Cancelar</button>
          </form>
        )}
        {path === "" ? <p className="quiet">El asistente solo puede leer y escribir dentro de {isPhone ? "esta carpeta" : "estas carpetas"}.</p> : (
          <button className="link back" onClick={() => setPath(folder.parent ?? "")}><ArrowLeft size={15} />{path.split(/[\\/]/).pop()}</button>
        )}
        {path !== "" && folder.path === path && folder.entries.length === 0 && <Empty title="Esta carpeta está vacía" />}
        <ul>
          {folder.entries.map((e) => (
            <li key={e.path} className="with-action">
              <button className="entry" aria-current={open?.path === e.path ? "true" : undefined} onClick={() => enter(e)}>
                {e.dir ? <Folder size={18} /> : <File size={18} />}
                <span><b>{e.name}</b><small>{path === "" ? (isPhone ? "La carpeta del asistente" : e.path) : e.dir ? "Carpeta" : `${size(e.size)}, ${when(e.modified)}`}</small></span>
              </button>
              {path === "" && folder.entries.length > 1 && <button className="icon" aria-label={`Dejar de permitir ${e.name}`} title="Dejar de permitir" onClick={() => revoke(e)}><X size={15} /></button>}
            </li>
          ))}
        </ul>
      </section>
      <section className="detail">
        {open ? (
          <>
            <div className="detail-head">
              <h2>{open.name}</h2>
              <div className="row">
                <button onClick={() => { go("talk"); ask(`Resume el archivo ${open.path}`); }} disabled={!state.ready.chat} title={state.ready.chat ? undefined : "Necesita una IA conectada"}>Resumir</button>
                {open.editable && <button className="primary" disabled={!dirty} onClick={store}>Guardar</button>}
              </div>
            </div>
            {open.kind === "docx" && <p className="notice">Al guardar se conserva el texto, pero no el formato original (negritas, tablas, imágenes). Queda una copia de la versión anterior.</p>}
            <textarea className="paper" value={text} readOnly={!open.editable} aria-label={`Contenido de ${open.name}`} spellCheck={false} onChange={(e) => setText(e.target.value)} />
          </>
        ) : <Empty title="Elige un archivo para abrirlo">Textos, PDF y documentos .docx.</Empty>}
      </section>
    </div>
  );
}
