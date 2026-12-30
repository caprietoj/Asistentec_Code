// Unir el teléfono con el ordenador. Cada aparato ve su mitad: el ordenador enseña el código y el teléfono lo lee.
import jsQR from "jsqr";
import { Moon, Power as PowerIcon, ScanLine, Smartphone } from "lucide-react";
import qrcode from "qrcode-generator";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type Hello, type LinkState, type MyPc, type Power } from "../api";
import { isPhone } from "../phone";
import { useStore } from "../store";
import { Page, Switch, useAutostart, when } from "../ui";

export default isPhone ? PhoneSide : ComputerSide;

// --- En el ordenador ---

function ComputerSide() {
  const { state, say, fail, refresh, changes } = useStore();
  const [link, setLink] = useState<LinkState | null>(null);
  const known = useRef<number | null>(null);

  const take = (next: LinkState) => {
    if (known.current !== null && next.devices.length > known.current) say("Teléfono unido. Ya puede darme órdenes.");
    known.current = next.devices.length;
    setLink(next);
  };
  useEffect(() => {
    const load = () => api.get<LinkState>("/link").then(take).catch(fail);
    load();
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [changes]);

  const turn = (on: boolean) => api.put<LinkState>("/link", { on }).then((l) => { take(l); return refresh(); }).catch(fail);
  const pair = () => api.post<LinkState>("/link/pair").then(take).catch(fail);
  const cancel = () => api.del("/link/pair").then(() => setLink((l) => l && { ...l, pairing: null })).catch(fail);
  const remove = (id: string, name: string) => {
    if (!confirm(`¿Quitar «${name}»? No podrá dar más órdenes a este ordenador.`)) return;
    api.del(`/link/devices/${id}`).then(() => {
      known.current = null;
      setLink((l) => l && { ...l, devices: l.devices.filter((d) => d.id !== id) });
    }).catch(fail);
  };
  if (!link) return <Page title="Mi teléfono"><span /></Page>;
  const { pairing, devices } = link;

  return (
    <Page title="Mi teléfono" intro="Da órdenes a este ordenador desde Asistentec en tu teléfono: abrir programas, buscar en tus archivos, usar una web por ti…">
      <section className="panel">
        <Switch label="Recibir órdenes de mi teléfono" checked={link.on} onChange={turn}
          hint="Solo de los teléfonos que tú unas. Al encenderlo, Asistentec sigue en marcha cuando cierras su ventana." />
      </section>

      {link.on && (pairing ? (
        <section className="panel pairing">
          <Drawing text={pairing.label} />
          <div>
            <h2>Une tu teléfono</h2>
            <ol>
              <li>Conecta el teléfono a la misma red que este ordenador. Da igual que uno vaya por cable y otro por wifi.</li>
              <li>En el teléfono, abre Asistentec y toca <b>Mi PC</b>.</li>
              <li>Toca <b>Escanear el código</b> y apunta a este dibujo.</li>
            </ol>
            <p className="quiet">O escribe allí este código:</p>
            <p className="code">{pairing.code}</p>
            {link.addresses[0] && <p className="quiet">Dirección: {link.addresses[0]}{link.default_port ? "" : `:${link.port}`}</p>}
            <div className="row">
              <button onClick={cancel}>Cancelar</button>
              <small>Vale una vez, {Math.floor(pairing.seconds / 60)}:{String(pairing.seconds % 60).padStart(2, "0")}</small>
            </div>
          </div>
        </section>
      ) : (
        <section className="panel">
          <h2>Teléfonos unidos</h2>
          {devices.length === 0 && <p className="quiet">Todavía ninguno.</p>}
          <ul className="devices">
            {devices.map((d) => (
              <li key={d.id}>
                <Smartphone size={20} />
                <span><b>{d.name}</b><small>Última vez: {when(d.seen)}</small></span>
                <button className="small" onClick={() => remove(d.id, d.name)}>Quitar</button>
              </li>
            ))}
          </ul>
          <button className={devices.length ? "" : "primary"} disabled={!link.addresses.length} onClick={pair}>Unir un teléfono</button>
          {!link.addresses.length && <p className="error">Este ordenador no está conectado a ninguna red.</p>}
        </section>
      ))}

      {link.on && !pairing && <Waking devices={devices} />}

      {link.on && (
        <section className="group">
          <p className="quiet">Funciona con los dos en la misma red, por cable o por wifi. Todo va cifrado de uno a otro, sin pasar por ningún servidor. {state.settings.trust ? "Las órdenes se hacen sin pedir permiso, como elegiste en Ajustes." : "Lo delicado sigue pidiendo permiso, en el teléfono."}</p>
          <p className="quiet">{window.asistentec.platform === "windows"
            ? "Si Windows pregunta si permites el acceso a la red, acepta para redes privadas."
            : `Normalmente no hay que tocar el cortafuegos. Si aun así no se encuentran, permite en él la entrada ${link.port} (TCP y UDP).`}</p>
        </section>
      )}
    </Page>
  );
}

/** Lo que hace falta para que el teléfono pueda encender este ordenador y encontrarlo listo. */
function Waking({ devices }: { devices: LinkState["devices"] }) {
  const { state, save, say, fail } = useStore();
  const [power, setPower] = useState<Power | null>(null);
  const [busy, setBusy] = useState(false);
  const [starts, setStarts] = useAutostart();
  const windows = window.asistentec.platform === "windows";
  useEffect(() => { api.get<Power>("/power?fresh=true").then(setPower).catch(fail); }, []);

  const prepare = async (on: boolean) => {
    setBusy(true);
    try {
      setPower(await api.put<Power>("/power", { on }));
      if (on && !starts) await setStarts(true); // si no, al encenderse no habría nadie escuchando
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const unlock = (on: boolean) => {
    if (on && !confirm("¿Abrir la sesión para tus órdenes?\n\nQuien tenga tu teléfono desbloqueado podrá abrir también este ordenador, sin tu contraseña.")) return;
    save({ unlock: on });
  };
  if (!power) return null;
  const rest = () => api.post("/power/rest").then(() => say("Descansando. Pídeme lo que quieras desde el teléfono.")).catch(fail);
  const late = power.wake === "on" ? devices.filter((d) => !d.wakes) : [];
  const able = power.wake === "on" || power.wake === "off";
  return (
    <section className="panel">
      <h2>Si está apagado o suspendido</h2>
      <Switch label="Encender este ordenador a distancia" checked={power.wake === "on"} disabled={busy || !able} onChange={prepare}
        hint={busy ? (windows ? "Acepta la ventana de Windows que pide permiso." : "Preparando la tarjeta de red…")
          : power.wake === "wifi" ? "Solo funciona si el ordenador está conectado al router por cable."
          : power.wake === "none" ? "La tarjeta de red de este ordenador no sabe despertarlo."
          : "Despierta en cuanto le das una orden desde el teléfono, estando en casa."} />
      {late.length > 0 && <p className="notice">Falta un paso: abre Asistentec en {late.map((d) => d.name).join(" y ")} con este ordenador encendido y toca <b>Mi PC</b>. Así aprende a despertarlo.</p>}
      <Switch label="Abrir Asistentec al encender el ordenador" checked={starts} onChange={setStarts} hint="Se queda en la bandeja, sin abrir la ventana." />
      {power.opens && <Switch label="Abrir la sesión para mis órdenes" checked={state.settings.unlock} onChange={unlock}
        hint="Si está bloqueada y la orden necesita la pantalla, la abre. La vuelve a bloquear dos minutos después de terminar si nadie usa el ratón." />}
      {power.wake === "on" && <p className="quiet">{power.bios === "no" ? "Sirve para cuando está suspendido. La BIOS de este equipo no ofrece encenderlo por la red, así que apagado del todo no podrá."
        : "Suspendido, suele despertar tal cual. Para encenderlo desde apagado del todo, activa también «Wake on LAN» (o «Encendido por PCI-E») en la BIOS; y al arrancar pedirá tu contraseña, salvo que tengas puesto el inicio de sesión automático."}</p>}
      {power.opens && <div className="switch">
        <span><b>Descansar en vez de suspender</b><small>Bloquea la sesión y apaga la pantalla, pero el ordenador sigue atento. Gasta algo más que suspendido, y el teléfono lo encuentra siempre.</small></span>
        <button onClick={rest}>Descansar</button>
      </div>}
      {windows && <p className="quiet">Windows no deja que una app abra la sesión. Si quieres que esté lista al despertar, elige en Configuración, Cuentas, Opciones de inicio de sesión, que no la pida al volver de la suspensión.</p>}
    </section>
  );
}

function Drawing({ text }: { text: string }) {
  const { path, size } = useMemo(() => {
    const qr = qrcode(0, "M");
    qr.addData(text);
    qr.make();
    const n = qr.getModuleCount();
    let d = "";
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (qr.isDark(y, x)) d += `M${x + 3} ${y + 3}h1v1h-1z`;
    return { path: d, size: n + 6 };
  }, [text]);
  return (
    <svg className="qr" viewBox={`0 0 ${size} ${size}`} role="img" aria-label="Código para escanear con el teléfono" shapeRendering="crispEdges">
      <rect width={size} height={size} fill="#fff" />
      <path d={path} fill="#000" />
    </svg>
  );
}

// --- En el teléfono ---

function PhoneSide() {
  const { pc, setPc, setTarget, go, say, fail } = useStore();
  const [scanning, setScanning] = useState(false);
  const [code, setCode] = useState("");
  const [address, setAddress] = useState("");
  const [busy, setBusy] = useState(false);

  const pair = async (what: string) => {
    setScanning(false);
    setBusy(true);
    try {
      const next = await api.post<MyPc>("/remote/pair", { code: what, address });
      setPc(next);
      say(`Unido con ${next.pc}.`);
      setTarget("pc");
      go("talk");
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  if (pc) return <Paired />;
  return (
    <Page title="Mi PC" intro="Da órdenes desde aquí al Asistentec de tu ordenador, estés en la habitación que estés.">
      <section className="panel">
        <h2>{scanning ? "Apunta al dibujo del ordenador" : "Une los dos"}</h2>
        {!scanning && <ol>
          <li>En el ordenador, abre Asistentec y pulsa <b>Teléfono</b>.</li>
          <li>Enciende <b>Recibir órdenes de mi teléfono</b> y pulsa <b>Unir un teléfono</b>.</li>
          <li>Escanea el dibujo que aparece.</li>
        </ol>}
        {scanning ? <Scanner found={pair} close={() => setScanning(false)} />
          : <button className="primary" disabled={busy} onClick={() => setScanning(true)}><ScanLine size={19} />{busy ? "Uniendo…" : "Escanear el código"}</button>}
      </section>
      <form className="panel fields" onSubmit={(e) => { e.preventDefault(); pair(code); }}>
        <h2>O escribe el código</h2>
        <label>Código
          <input value={code} onChange={(e) => setCode(e.target.value)} placeholder="XXXX-XXXX-XXXX" autoCapitalize="characters" autoComplete="off" spellCheck={false} />
        </label>
        <label>Dirección del ordenador
          <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="192.168.1.20" autoCapitalize="none" autoComplete="off" spellCheck={false} />
          <small>Solo si no lo encuentra. Sale debajo del código.</small>
        </label>
        <button disabled={busy || !code.trim()}>{busy ? "Uniendo…" : "Unir"}</button>
      </form>
      <p className="quiet">Los dos tienen que estar en la misma red. El ordenador puede ir por cable y el teléfono por wifi.</p>
    </Page>
  );
}

function Paired() {
  const { pc, setPc, setTarget, go, say, fail } = useStore();
  const [resting, setResting] = useState(false);
  const [hello, setHello] = useState<Hello | null>(null);
  const [problem, setProblem] = useState("");
  const [leaving, setLeaving] = useState(false);
  const [why, setWhy] = useState("");
  const [waking, setWaking] = useState(false);

  const look = async (path: "hello" | "wake") => {
    setProblem("");
    setHello(null);
    setWhy("");
    setWaking(path === "wake");
    try {
      setHello(await (path === "wake" ? api.post<Hello>("/remote/wake") : api.get<Hello>("/remote/hello")));
    } catch (e) {
      setWhy(e instanceof ApiError ? e.code : "error");
      setProblem(e instanceof ApiError ? e.message : "No se pudo comprobar.");
    }
    setWaking(false);
    api.get<MyPc | null>("/remote").then((p) => p && setPc(p)).catch(() => {}); // si ya se puede encender, lo ha dicho al saludar
  };
  useEffect(() => { look("hello"); }, []);
  const canWake = !!pc?.wakes && ["no_reach", "asleep", "stopped"].includes(why);
  const rest = async () => {
    setResting(true);
    try {
      await api.post("/remote/rest");
      say("Tu PC descansa. Dame una orden cuando lo necesites.");
      await look("hello");
    } catch (e) {
      fail(e);
    } finally {
      setResting(false);
    }
  };
  const openUp = () => api.post("/remote/open").then(() => look("hello")).catch(fail);

  const leave = async () => {
    if (!confirm(`¿Dejar de usar ${pc!.pc} desde este teléfono?`)) return;
    setLeaving(true);
    try {
      await api.del("/remote");
      setTarget("here");
      setPc(null);
    } catch (e) {
      fail(e);
      setLeaving(false);
    }
  };
  return (
    <Page title="Mi PC">
      <section className="panel">
        <h2>{pc!.pc}</h2>
        {canWake && why === "no_reach" ? <p className="quiet">Está apagado o dormido.</p>
          : problem ? <p className="error">{problem}</p>
          : <p className={hello ? "good" : "quiet"}>{hello ? (hello.locked ? "Conectado, con la sesión bloqueada" : "Conectado") : waking ? "Encendiéndolo. Puede tardar un par de minutos…" : "Buscándolo…"}</p>}
        {hello && !hello.ai && <p>En el ordenador falta conectar una IA. Hasta entonces entiende solo órdenes sencillas.</p>}
        {hello?.ai && !hello.screen && <p>Puede conversar y abrir programas. Para que use el ratón y el teclado hace falta, en el ordenador, una IA que vea imágenes y tener encendido el control de la pantalla.</p>}
        <div className="row">
          {canWake && <button className="primary" onClick={() => look("wake")}><PowerIcon size={19} />Encender</button>}
          {waking && <button onClick={() => api.post("/remote/chat/stop", {}).catch(fail)}>Dejarlo</button>}
          {hello?.locked && hello.opens && <button onClick={openUp}>Abrir la sesión</button>}
          {problem ? <button className={canWake ? "" : "primary"} onClick={() => look("hello")}>Volver a probar</button>
            : !waking && <button className="primary" onClick={() => { setTarget("pc"); go("talk"); }}>Darle una orden</button>}
          <button disabled={leaving} onClick={leave}>{leaving ? "Quitando…" : "Dejar de usarlo"}</button>
        </div>
      </section>
      {hello?.rests && (!hello.locked || resting) && <section className="panel">
        <h2>¿No lo vas a usar?</h2>
        <p>Bloquea la sesión y apaga la pantalla. El PC sigue atento a lo que le pidas desde aquí.{!hello.opens && " Para volver a abrir la sesión tendrás que poner la contraseña en el PC."}</p>
        <button disabled={resting} onClick={rest}><Moon size={19} />{resting ? "Un momento…" : "Descansar"}</button>
      </section>}
      <p className="quiet">{pc!.wakes ? "Tienen que estar en la misma red. Si el ordenador está apagado o dormido, lo enciendo cuando le des una orden."
        : "El ordenador tiene que estar encendido, con Asistentec abierto, y en la misma red que este teléfono, por cable o por wifi. Para poder encenderlo desde aquí, actívalo en el ordenador, en la sección Teléfono."}</p>
    </Page>
  );
}

function Scanner({ found, close }: { found(text: string): void; close(): void }) {
  const { say } = useStore();
  const video = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    let on = true, timer = 0;
    let stream: MediaStream | null = null;
    const canvas = document.createElement("canvas");
    const pen = canvas.getContext("2d", { willReadFrequently: true })!;
    const look = () => {
      const v = video.current;
      if (!on || !v) return;
      if (v.videoWidth) {
        const scale = Math.min(1, 720 / Math.max(v.videoWidth, v.videoHeight));
        canvas.width = Math.round(v.videoWidth * scale);
        canvas.height = Math.round(v.videoHeight * scale);
        pen.drawImage(v, 0, 0, canvas.width, canvas.height);
        const text = jsQR(pen.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height, { inversionAttempts: "dontInvert" })?.data;
        if (text?.startsWith("ASISTENTEC:")) {
          on = false;
          return found(text);
        }
      }
      timer = window.setTimeout(look, 180);
    };
    navigator.mediaDevices.getUserMedia({ video: { width: 1280, facingMode: "environment" } }).then((s) => {
      stream = s;
      if (!on) return s.getTracks().forEach((t) => t.stop());
      video.current!.srcObject = s;
      look();
    }).catch(() => {
      if (!on) return;
      say("No se pudo abrir la cámara. Escribe el código a mano.", "bad");
      close();
    });
    return () => {
      on = false;
      clearTimeout(timer);
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, []);
  return (
    <div className="viewer">
      <div className="frame scan"><video ref={video} autoPlay muted playsInline /></div>
      <button onClick={close}>Cancelar</button>
    </div>
  );
}
