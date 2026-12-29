import { Camera, Monitor, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { device, isPhone } from "../phone";
import { useStore } from "../store";
import { Empty, Page } from "../ui";
import { cameraFrame } from "../voice";

export default function See() {
  const { state, ask, go, fail, say } = useStore();
  const video = useRef<HTMLVideoElement>(null);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [shot, setShot] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [windows, setWindows] = useState<{ id: string; title: string }[]>([]);
  const [apps, setApps] = useState<{ id: string; name: string }[]>([]);
  const [filter, setFilter] = useState("");
  const sees = state.ready.vision;

  const listWindows = () => state.desktop.windows && api.get<typeof windows>("/desktop/windows").then(setWindows).catch(fail);
  useEffect(() => {
    listWindows();
    api.get<typeof apps>("/desktop/apps").then(setApps).catch(fail);
  }, []);
  useEffect(() => {
    if (video.current) video.current.srcObject = stream;
    return () => stream?.getTracks().forEach((t) => t.stop());
  }, [stream]);

  const camera = async () => {
    if (stream) return setStream(null);
    try {
      setShot(null);
      setStream(await navigator.mediaDevices.getUserMedia({ video: { width: 1280, facingMode: "environment" } }));
    } catch (e) {
      say(e instanceof DOMException && e.name === "NotFoundError" ? "No encuentro ninguna cámara conectada." : "No se pudo abrir la cámara.", "bad");
    }
  };
  const screen = async () => {
    setStream(null);
    const image = await window.asistentec.captureScreen();
    if (image) setShot(image);
    else say("Tu escritorio no permitió capturar la pantalla.", "bad");
  };
  const send = async () => {
    const image = stream && video.current?.videoWidth ? await cameraFrame(video.current) : shot;
    if (!image) return;
    setStream(null);
    go("talk");
    ask(question.trim() || "¿Qué ves en esta imagen?", [image]);
  };
  const act = (path: string, value: string, done: string) => api.post(path, { value }).then(() => { say(done); setTimeout(listWindows, 600); }).catch(fail);

  return (
    <Page title={isPhone ? "Cámara y aplicaciones" : "Cámara y pantalla"} intro={`Enseña algo a la cámara${isPhone ? "" : " o captura la pantalla"} y pregunta por ello. Solo se envía la imagen cuando pulsas Preguntar.`}>
      <section className="viewer">
        <div className="frame">
          {stream ? <video ref={video} autoPlay muted playsInline /> : shot ? <img src={`data:image/jpeg;base64,${shot}`} alt="Captura de la pantalla" /> : <Empty title="Nada que mirar todavía">{isPhone ? "Enciende la cámara." : "Enciende la cámara o captura la pantalla."}</Empty>}
        </div>
        <div className="row">
          <button onClick={camera}><Camera size={16} />{stream ? "Apagar cámara" : "Encender cámara"}</button>
          {!isPhone && <button onClick={screen}><Monitor size={16} />Capturar pantalla</button>}
        </div>
        {sees ? (
          <form className="row grow" onSubmit={(e) => { e.preventDefault(); send(); }}>
            <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="¿Qué ves en esta imagen?" aria-label="Pregunta sobre la imagen" />
            <button className="primary" disabled={!stream && !shot}>Preguntar</button>
          </form>
        ) : (
          <p className="notice">Para entender imágenes hace falta Gemini, ChatGPT o un modelo de visión en Ollama. <button className="link" onClick={() => go("providers")}>Conectar una IA</button></p>
        )}
        {sees && <p className="quiet">La imagen {sees.local ? `no sale de tu ${device}` : `se envía a ${sees.by}`}.</p>}
      </section>

      {!isPhone && <section className="group">
        <h2>Ventanas abiertas</h2>
        {!state.desktop.windows ? (
          <p className="notice">{state.desktop.x11 ? "Para manejar ventanas instala «wmctrl» desde tu tienda de software." : "Tu escritorio usa Wayland, que no deja a una app controlar las ventanas de otras."}</p>
        ) : (
          <>
            <ul className="tasks">
              {windows.map((w) => (
                <li key={w.id}>
                  <span className="what">{w.title}</span>
                  <button className="small" onClick={() => act("/desktop/focus", w.id, "Ventana al frente")}>Traer al frente</button>
                  <button className="small" onClick={() => confirm(`¿Cerrar «${w.title}»?`) && act("/desktop/close", w.id, "Ventana cerrada")}>Cerrar</button>
                </li>
              ))}
            </ul>
            <button className="link" onClick={listWindows}><RefreshCw size={14} />Actualizar</button>
          </>
        )}
      </section>}

      <section className="group">
        <h2>Aplicaciones</h2>
        <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={`Buscar entre ${apps.length} aplicaciones`} aria-label="Buscar aplicaciones" />
        <div className="chips">
          {apps.filter((a) => a.name.toLowerCase().includes(filter.toLowerCase())).slice(0, 24).map((a) => (
            <button key={a.id} className="chip" onClick={() => act("/desktop/open", a.name, `Abriendo ${a.name}`)}>{a.name}</button>
          ))}
        </div>
      </section>
    </Page>
  );
}
