import { useState } from "react";
import type { Language, Theme } from "../api";
import { PORTRAIT } from "../Figure";
import { device, isPhone } from "../phone";
import { useStore } from "../store";
import { Page, Switch } from "../ui";
import Voice from "./Voice";

const THEMES: [Theme, string][] = [["noche", "Noche"], ["dia", "Día"], ["volcan", "Volcán"], ["grafito", "Grafito"]];

export default function SettingsPage() {
  const { state, save, go } = useStore();
  const s = state.settings;
  const [name, setName] = useState(s.assistant_name);
  const [me, setMe] = useState(s.person_name);
  const hears = state.ready.transcribe;

  return (
    <Page title="Ajustes">
      <Voice />

      <section className="panel">
        <h2>Colores</h2>
        <div className="themes">
          {THEMES.map(([id, label]) => (
            <button key={id} data-theme={id} aria-pressed={s.theme === id} onClick={() => save({ theme: id })}><img src={PORTRAIT[s.character]} alt="" />{label}</button>
          ))}
        </div>
      </section>

      <section className="panel fields">
        <h2>Quiénes sois</h2>
        <label>Nombre del asistente
          <input value={name} maxLength={30} onChange={(e) => setName(e.target.value)} onBlur={() => name.trim() && name !== s.assistant_name && save({ assistant_name: name })} />
          {!isPhone && <small>También es la palabra que lo despierta. Funciona mejor con dos o tres sílabas.</small>}
        </label>
        <label>Tu nombre<input value={me} onChange={(e) => setMe(e.target.value)} onBlur={() => me !== s.person_name && save({ person_name: me.trim() })} /></label>
        <label>Idioma en el que escucha y responde
          <select value={s.language} onChange={(e) => save({ language: e.target.value as Language })}>
            <option value="es">Español</option>
            <option value="en">English</option>
            <option value="hi">हिन्दी</option>
          </select>
          <small>Los menús están en español.</small>
        </label>
      </section>

      <section className="panel">
        <h2>Voz</h2>
        <Switch label="Leer las respuestas en voz alta" checked={s.speak_replies} onChange={(v) => save({ speak_replies: v })} />
        <Switch label="Seguir escuchando después de responder" hint="Para mantener una conversación sin volver a pulsar." checked={s.keep_listening} onChange={(v) => save({ keep_listening: v })} />
        {!isPhone && <Switch label={`Despertar al decir «${s.assistant_name}»`} checked={s.wake_word} disabled={!hears?.local} onChange={(v) => save({ wake_word: v })}
          hint={hears?.local ? "El micrófono queda abierto, pero lo que se oye no sale de tu ordenador ni se guarda." : <>Necesita el paquete «Oído», para que tu voz no viaje por internet todo el tiempo. <button className="link" onClick={() => go("providers")}>Descargarlo</button></>} />}
      </section>

      {!isPhone && <section className="panel">
        <h2>Control de la pantalla</h2>
        <Switch label="Puede usar mi ratón y mi teclado" checked={s.screen_control && state.desktop.x11} disabled={!state.desktop.x11} onChange={(v) => save({ screen_control: v })}
          hint={!state.desktop.x11 ? "Tu escritorio usa Wayland, que no lo permite. Al iniciar sesión puedes elegir «X11» o «Xorg»."
            : "Pide permiso para cada tarea, y otra vez antes de enviar, comprar o borrar. Se para si mueves el ratón o pulsas Ctrl + Alt + P."} />
        {state.desktop.x11 && !state.ready.vision && <p className="quiet">Hace falta una IA que vea imágenes, como Claude, ChatGPT o Gemini. <button className="link" onClick={() => go("providers")}>Conectar una</button></p>}
      </section>}

      <section className="panel">
        <h2>Funcionamiento</h2>
        <Switch label="Modo sin internet" hint="Bloquea las IA remotas, el correo y las consultas de filtraciones." checked={s.offline} onChange={(v) => save({ offline: v })} />
        {!isPhone && <Switch label="Seguir en segundo plano al cerrar la ventana" hint="Así llegan los recordatorios. Para salir del todo, usa el icono de la bandeja." checked={s.run_in_background} onChange={(v) => save({ run_in_background: v })} />}
      </section>

      <section className="panel">
        <h2>Tus datos</h2>
        <p>Notas, tareas, reuniones y conversaciones se guardan solo en este {device}{isPhone ? "." : ":"}</p>
        {!isPhone && <p><code>{state.data}</code></p>}
        {!isPhone && <p className="quiet">Escritorio: {state.desktop.session}. Atajo para hablar desde cualquier sitio: Ctrl + Alt + Espacio.</p>}
      </section>
    </Page>
  );
}
