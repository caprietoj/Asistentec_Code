import { Bell, Camera, CircleCheck, FileText, FolderOpen, History as Clock, Mail, Map, MonitorSmartphone, Settings2, ShieldCheck, Sparkles, Users, X } from "lucide-react";
import { useEffect, type ComponentType } from "react";
import Companion from "./Companion";
import Files from "./pages/Files";
import History from "./pages/History";
import Link from "./pages/Link";
import MailPage from "./pages/Mail";
import Meetings from "./pages/Meetings";
import Notes from "./pages/Notes";
import Plan from "./pages/Plan";
import Providers from "./pages/Providers";
import Safety from "./pages/Safety";
import See from "./pages/See";
import SettingsPage from "./pages/Settings";
import Tasks from "./pages/Tasks";
import { isPhone } from "./phone";
import { useStore, type Page } from "./store";

type Section = Exclude<Page, "talk">;

const DOCK: [Section, string, ComponentType<{ size?: number }>][] = [
  ["link", isPhone ? "Mi PC" : "Teléfono", MonitorSmartphone], ["notes", "Notas", FileText], ["meetings", "Reuniones", Users], ["tasks", "Tareas", CircleCheck], ["mail", "Correo", Mail],
  ["files", "Archivos", FolderOpen], ["see", "Cámara", Camera], ["safety", "Seguridad", ShieldCheck], ["history", "Historial", Clock],
  ["providers", "IA", Sparkles], ["settings", "Ajustes", Settings2], ["plan", "Plan", Map],
];

const PAGES: Record<Section, ComponentType> = {
  link: Link,
  notes: Notes, meetings: Meetings, tasks: Tasks, mail: MailPage, files: Files, see: See, safety: Safety,
  history: History, providers: Providers, settings: SettingsPage, plan: Plan,
};

export default function App() {
  const { state, page, go, save, toast, due, clearDue } = useStore();
  const { settings } = state;
  const home = page === "talk";
  const Current = home ? null : PAGES[page];

  useEffect(() => {
    document.documentElement.dataset.theme = settings.theme;
    localStorage.setItem("theme", settings.theme); // para que la próxima vez arranque ya con su color y su personaje
    localStorage.setItem("character", settings.character);
    localStorage.setItem("name", settings.assistant_name);
  }, [settings.theme, settings.character, settings.assistant_name]);

  useEffect(() => {
    const back = (e: KeyboardEvent) => e.key === "Escape" && !e.defaultPrevented && go("talk");
    window.addEventListener("keydown", back);
    return () => window.removeEventListener("keydown", back);
  }, [go]);

  return (
    <div className={home ? "app home" : "app"}>
      <header className="top">
        <button className="brand" onClick={() => go("talk")} title="Volver al inicio">{settings.assistant_name}</button>
        {due && (due.tasks.length > 0 || due.alerts.length > 0) && (
          <div className="due" role="alert">
            <Bell size={18} />
            <span>{[...due.tasks, ...due.alerts].map((x) => x.title).join(", ")}</span>
            <button className="small" onClick={() => { go(due.tasks.length ? "tasks" : "safety"); clearDue(); }}>Ver</button>
            <button className="icon" aria-label="Cerrar aviso" onClick={clearDue}><X size={16} /></button>
          </div>
        )}
        <label className="offline">
          <span>Sin internet</span>
          <input type="checkbox" role="switch" checked={settings.offline} onChange={(e) => save({ offline: e.target.checked })} />
        </label>
      </header>

      <Companion home={home} />

      {Current && (
        <main>
          <button className="icon close" aria-label="Cerrar" title="Cerrar (Esc)" onClick={() => go("talk")}><X size={18} /></button>
          <Current />
        </main>
      )}

      <nav className="dock" aria-label="Secciones">
        {DOCK.filter(([id]) => id !== "plan" || !state.shared).map(([id, label, Icon]) => (
          <button key={id} title={label} aria-current={page === id ? "page" : undefined} onClick={() => go(page === id ? "talk" : id)}>
            <Icon size={22} />
            <span>{label}</span>
          </button>
        ))}
      </nav>

      <div className="live" aria-live="polite">{toast && <div className={`toast ${toast.tone}`} key={toast.id}>{toast.message}</div>}</div>
    </div>
  );
}
