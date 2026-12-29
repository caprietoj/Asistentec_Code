// El panel que se queda en una esquina mientras maneja la pantalla: qué hace, permisos y el botón de parar.
import { Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, connect, over, progress, type Job } from "./api";
import "./panel.css";

const FINAL: Record<string, string> = { done: "Listo", failed: "No he podido", stopped: "Parado" };

export default function Panel({ portrait, name }: { portrait?: string; name: string }) {
  const [job, setJob] = useState<Job | null>(null);
  const [text, setText] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const side = job?.side ?? "right";
  const finished = !!job && over(job);

  useEffect(() => {
    let timer = 0;
    let misses = 0;
    const tick = async () => {
      try {
        const next = await api.get<Job | null>("/control?panel=true");
        misses = 0;
        if (next) setJob(next);
        if (next && over(next)) return;
      } catch {
        if (++misses > 5) return window.close();
      }
      timer = window.setTimeout(tick, 350);
    };
    connect().then(tick).catch(() => window.close());
    return () => clearTimeout(timer);
  }, []);

  // La ventana mide lo que mide el contenido y cambia de esquina si estorba.
  useEffect(() => {
    const fit = () => window.asistentec.placePanel({ height: box.current!.offsetHeight, side });
    fit();
    const watch = new ResizeObserver(fit);
    watch.observe(box.current!);
    return () => watch.disconnect();
  }, [side]);

  useEffect(() => {
    if (!finished) return;
    const t = setTimeout(() => window.close(), 20000);
    return () => clearTimeout(t);
  }, [finished]);

  const answer = (yes: boolean) => {
    api.post("/control/answer", { yes, text }).catch(() => {});
    setText("");
    setJob((j) => j && { ...j, state: "running", question: "", detail: "" });
  };
  const stop = () => api.post("/control/stop").catch(() => {});
  const waiting = job && ["confirm", "ask", "paused"].includes(job.state);

  return (
    <div className="hud" ref={box}>
      <div className="hud-top">
        {portrait && <img src={portrait} alt="" />}
        <div>
          <strong>{finished ? FINAL[job.state] : waiting ? "Te necesito" : "Estoy usando tu pantalla"}</strong>
          <p aria-live="polite">{finished ? job.summary : waiting ? job.question : job?.doing ?? "Preparándome"}</p>
          {!finished && !waiting && progress(job?.plan) && <small>{progress(job?.plan)}</small>}
        </div>
      </div>
      {waiting && job.detail && <pre>{job.detail}</pre>}
      {job?.state === "ask" && (
        <form onSubmit={(e) => { e.preventDefault(); answer(true); }}>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Tu respuesta" aria-label="Tu respuesta" />
        </form>
      )}
      <div className="hud-row">
        {finished ? (
          <>
            <button className="primary" onClick={() => { window.asistentec.showApp(); window.close(); }}>Volver a {name}</button>
            <button onClick={() => window.close()}>Cerrar</button>
          </>
        ) : (
          <>
            {job?.state === "confirm" && <button className="primary" onClick={() => answer(true)}>Permitir</button>}
            {job?.state === "confirm" && <button onClick={() => answer(false)}>No</button>}
            {job?.state === "ask" && <button className="primary" onClick={() => answer(true)}>{text.trim() ? "Responder" : "Ya está"}</button>}
            {job?.state === "paused" && <button className="primary" onClick={() => answer(true)}>Seguir</button>}
            <button className="halt" onClick={stop}><Square size={16} /> Parar{!waiting && location.hash === "#panel-atajo" && <small>Ctrl + Alt + P</small>}</button>
          </>
        )}
      </div>
    </div>
  );
}
