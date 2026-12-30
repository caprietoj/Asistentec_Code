// Estado compartido: ajustes, conversación y voz. Vive por encima de las páginas para que la voz funcione en todas.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, chat, connect, over, type Job, type Alert, type Card, type FarJob, type Hello, type MyPc, type Settings, type State, type Step, type Task } from "./api";
import { isPhone } from "./phone";
import { afterName, Ear, hush, micError, play, snapshot, speakable, systemVoice } from "./voice";

export type Page = "talk" | "history" | "notes" | "meetings" | "tasks" | "link" | "mail" | "files" | "see" | "safety" | "providers" | "settings" | "plan";
export type Phase = "idle" | "waiting" | "listening" | "hearing" | "thinking" | "speaking";

export interface Turn {
  key: number;
  role: "user" | "assistant";
  text: string;
  images: string[];
  actions: string[];
  cards: (Card & { state: "open" | "busy" | "done" | "rejected" | "failed"; note?: string })[];
  look?: { source: "camera" | "screen"; question: string; state: "open" | "done" | "rejected" };
  asked?: string[];
  plan?: Step[];
  /** Quedaron pasos por hacer: se ofrece seguir. */
  unfinished?: boolean;
  by?: string;
  local?: boolean;
  error?: string;
  code?: string;
  /** Contestó el ordenador unido, no este teléfono. */
  far?: boolean;
}

/** A quién van las órdenes en el teléfono: a él mismo o al ordenador unido. */
export type Target = "here" | "pc";

interface Store {
  state: State;
  page: Page;
  go(page: Page): void;
  refresh(): Promise<void>;
  save(changes: Partial<Settings>): Promise<void>;
  say(message: string, tone?: "ok" | "bad"): void;
  fail(e: unknown): void;
  toast: { id: number; message: string; tone: "ok" | "bad" } | null;
  due: { tasks: Task[]; alerts: Alert[] } | null;
  clearDue(): void;
  changes: number;

  turns: Turn[];
  conversation: number | null;
  busy: boolean;
  ask(text: string, images?: string[]): Promise<void>;
  open(conversation: number | null): Promise<void>;
  /** Para el encargo en marcha. Lo hecho queda hecho y se puede seguir después. */
  halt(): void;
  decide(turn: number, card: Card, yes: boolean): Promise<void>;
  look(turn: number, yes: boolean): Promise<void>;

  pc: MyPc | null;
  setPc(pc: MyPc | null): void;
  target: Target;
  setTarget(target: Target): void;
  /** La tarea que el ordenador hace en su pantalla, seguida desde el teléfono. */
  far: { job: Job; view: string; lost: boolean } | null;
  answerFar(yes: boolean, text?: string): void;
  stopFar(): void;
  /** El ordenador estaba apagado o dormido y se está encendiendo para esta orden. */
  waking: boolean;

  phase: Phase;
  /** Por qué no se pudo escuchar, cuando la persona puede arreglarlo. */
  mute: "deaf" | "permission" | null;
  clearMute(): void;
  talk(): void;
  stopVoice(): void;
}

const Context = createContext<Store>(null!);
export const useStore = () => useContext(Context);

let keys = 0;
const turn = (role: Turn["role"], text: string, images: string[] = []): Turn =>
  ({ key: ++keys, role, text, images, actions: [], cards: [] });

export function StoreProvider({ children, waiting }: { children: ReactNode; waiting: (error: string | null) => ReactNode }) {
  const [state, setState] = useState<State | null>(null);
  const [broken, setBroken] = useState<string | null>(null);
  const [page, go] = useState<Page>("talk");
  const [toast, setToast] = useState<Store["toast"]>(null);
  const [due, setDue] = useState<Store["due"]>(null);
  const [changes, setChanges] = useState(0);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversation, setConversation] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [mute, setMute] = useState<Store["mute"]>(null);

  // Los avisos de voz llegan fuera del ciclo de React: leen siempre el valor más reciente.
  const [pc, setPc] = useState<MyPc | null>(null);
  const [target, aim] = useState<Target>("here");
  const [far, setFar] = useState<Store["far"]>(null);
  const [waking, setWaking] = useState(false);
  const now = useRef({ state, conversation, busy, target });
  now.current = { state, conversation, busy, target };
  const ear = useRef<Ear | null>(null);
  const attentive = useRef(false); // true: la próxima frase es para el asistente, sin decir su nombre
  const patience = useRef(0); // si nadie habla, el micrófono se cierra solo
  const byVoice = useRef(false); // en el móvil: si la última orden se dijo en voz alta
  const again = useRef(() => {});
  const deaf = useRef(false); // el reconocimiento de voz del teléfono no funciona: se usa otro oído
  const asking = useRef<number | null>(null); // la respuesta que está llegando; mientras dure, el encargo sigue
  const watch = useRef<(job: Job) => Promise<unknown>>(async () => {});
  const session = useRef(0); // cambia al cancelar, para descartar respuestas que lleguen tarde

  const say = useCallback((message: string, tone: "ok" | "bad" = "ok") => setToast({ id: Date.now(), message, tone }), []);
  const fail = useCallback((e: unknown) => {
    if (!(e instanceof ApiError)) console.error(e);
    say(e instanceof ApiError ? e.message : "Algo falló dentro de la app. Vuelve a intentarlo.", "bad");
  }, [say]);

  const refresh = useCallback(async () => {
    const next = await api.get<State>("/state");
    now.current.state = next;
    setState(next);
    window.asistentec.settingsChanged(next.settings);
  }, []);

  const save = useCallback(async (c: Partial<Settings>) => {
    try {
      await api.put("/settings", { changes: c });
      await refresh();
    } catch (e) {
      fail(e);
    }
  }, [refresh, fail]);

  useEffect(() => {
    connect().then(refresh).then(async () => {
      if (!isPhone) return;
      const known = await api.get<MyPc | null>("/remote");
      setPc(known);
      if (known && localStorage.getItem("target") === "pc") setTarget("pc");
    }).catch((e) => setBroken(e.message));
    const off = [
      window.asistentec.onDue((d) => {
        setDue(d);
        setChanges((n) => n + 1);
      }),
      window.asistentec.onChanged(() => setChanges((n) => n + 1)),
      window.asistentec.onBackendDown(() => setBroken("El motor interno se ha cerrado. Cierra la app y vuelve a abrirla.")),
    ];
    return () => off.forEach((f) => f());
  }, [refresh]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), toast.tone === "bad" ? 8000 : 3500);
    return () => clearTimeout(t);
  }, [toast]);

  // --- Voz ---

  const rest = useCallback(() => {
    const s = now.current.state!.settings;
    attentive.current = false;
    if (ear.current && s.wake_word) {
      ear.current.muted = false;
      setPhase("waiting");
    } else {
      ear.current?.stop();
      ear.current = null;
      setPhase("idle");
    }
  }, []);

  const giveUpLater = useCallback(() => {
    clearTimeout(patience.current);
    patience.current = window.setTimeout(() => {
      if (!attentive.current || !ear.current || ear.current.muted) return;
      if (ear.current.midPhrase) giveUpLater();
      else rest();
    }, 12000);
  }, [rest]);

  const speak = useCallback(async (text: string) => {
    const s = now.current.state!.settings;
    const clean = speakable(text);
    if (!s.speak_replies || !clean) return;
    const mine = session.current;
    if (ear.current) ear.current.muted = true;
    setPhase("speaking");
    try {
      // Por frases: la primera suena enseguida mientras se prepara la siguiente.
      const parts = clean.match(/[^.!?।]+[.!?।]*(?:\s|$)/g)?.reduce<string[]>((all, p) => {
        if (all.length && all[all.length - 1].length + p.length < (all.length === 1 ? 70 : 180)) all[all.length - 1] += p;
        else all.push(p);
        return all;
      }, []) ?? [clean];
      let next = api.audio(parts[0]);
      for (let i = 0; i < parts.length; i++) {
        const audio = await next;
        if (i + 1 < parts.length) {
          next = api.audio(parts[i + 1]);
          next.catch(() => {}); // el fallo se atiende al llegar su turno
        }
        if (mine !== session.current) return;
        await play(audio);
        if (mine !== session.current) return;
      }
    } catch (e) {
      if (e instanceof ApiError && e.code === "no_tts") await systemVoice(clean, s.language);
      else fail(e);
    }
  }, [fail]);

  const ask = useCallback(async (text: string, images: string[] = [], look = false) => {
    text = text.trim();
    if (!text || now.current.busy) return;
    if (images.length && now.current.target === "pc") setTarget("here"); // las fotos del teléfono las mira el teléfono
    const away = now.current.target === "pc";
    const mine = ++session.current;
    hush();
    if (ear.current) ear.current.muted = true;
    now.current.busy = true;
    setBusy(true);
    setPhase("thinking");
    const reply = { ...turn("assistant", ""), far: away };
    const update = (fn: (t: Turn) => Turn) => setTurns((all) => all.map((t) => (t.key === reply.key ? fn(t) : t)));
    setTurns((all) => [...all, turn("user", text, images), reply]);
    asking.current = reply.key;
    let spoken = "", told = 0;
    try {
      for await (const e of away ? chat("/remote/chat", { conversation: now.current.conversation, text, look }) : chat("/chat", { conversation: now.current.conversation, text, images })) {
        setWaking(e.type === "waking");
        if (e.type === "start") {
          now.current.conversation = e.conversation;
          setConversation(e.conversation);
        } else if (e.type === "text") {
          spoken += e.text;
          update((t) => ({ ...t, text: t.text + e.text }));
        } else if (e.type === "action") {
          update((t) => ({ ...t, actions: [...t.actions, e.label] }));
          setChanges((n) => n + 1);
        } else if (e.type === "confirm") {
          update((t) => ({ ...t, cards: [...t.cards, { ...e.card, state: "open" }] }));
          // El encargo espera: lo dicho hasta aquí se lee ya, no al final.
          const part = spoken.slice(told);
          told = spoken.length;
          if (mine === session.current) speak(part).then(() => asking.current === reply.key && setPhase("thinking"));
        } else if (e.type === "plan") {
          update((t) => ({ ...t, plan: e.steps }));
        } else if (e.type === "alive" || e.type === "waking") {
          // Sigue en ello.
        } else if (e.type === "screen") {
          if (away) watch.current(e.job).catch(() => {}); // en el ordenador ya está el panel
        } else if (e.type === "capture") {
          update((t) => ({ ...t, look: { source: e.source, question: text, state: "open" } }));
        } else if (e.type === "error") {
          update((t) => ({ ...t, error: e.message, code: e.code }));
        } else {
          update((t) => ({ ...t, by: e.by, local: e.local, unfinished: e.unfinished }));
        }
      }
    } catch (e) {
      const known = e instanceof ApiError ? e : new ApiError("Se cortó la respuesta. Vuelve a intentarlo.");
      update((t) => ({ ...t, error: known.message, code: known.code }));
    }
    asking.current = null;
    setWaking(false);
    now.current.busy = false;
    setBusy(false);
    setChanges((n) => n + 1);
    if (mine !== session.current) return rest(); // lo pararon a la mitad
    await speak(spoken.slice(told));
    if (mine !== session.current) return;
    if (ear.current && now.current.state!.settings.keep_listening) {
      ear.current.muted = false;
      attentive.current = true;
      setPhase("listening");
      giveUpLater();
    } else {
      rest();
      if (window.asistentec.hear && now.current.state!.settings.keep_listening && byVoice.current) again.current();
    }
  }, [speak, rest, giveUpLater]);

  const heard = useCallback(async (audio: Blob) => {
    if (now.current.busy || !ear.current) return;
    const s = now.current.state!.settings;
    const called = attentive.current;
    const mine = session.current;
    if (called) {
      ear.current.muted = true;
      setPhase("hearing");
    }
    try {
      const { text } = await api.post<{ text: string }>(`/transcribe${called ? "" : "?local_only=true"}`, audio);
      if (mine !== session.current || now.current.busy) return;
      const command = afterName(text, s.assistant_name);
      if (called) {
        if (text.trim()) await ask(command || text);
        else {
          say("No te he oído bien. Prueba otra vez.");
          rest();
        }
      } else if (command) {
        await ask(command);
      } else if (command === "") {
        attentive.current = true; // solo dijo el nombre: la siguiente frase es la orden
        setPhase("listening");
        giveUpLater();
      }
    } catch (e) {
      fail(e);
      if (e instanceof ApiError && e.code === "no_local_hearing") save({ wake_word: false });
      rest();
    }
  }, [ask, fail, rest, save, say, giveUpLater]);

  const listen = useCallback(async (now_: boolean) => {
    attentive.current = now_;
    setPhase(now_ ? "listening" : "waiting");
    if (now_) giveUpLater();
    if (ear.current) {
      ear.current.muted = false;
      return;
    }
    const mine = new Ear({ onPhrase: heard });
    ear.current = mine;
    try {
      await mine.start();
    } catch (e) {
      if (isPhone && e instanceof DOMException && e.name === "NotAllowedError") setMute("permission");
      else say(micError(e), "bad");
      if (ear.current === mine) ear.current = null;
      setPhase("idle");
    }
  }, [heard, say, giveUpLater]);

  const stopVoice = useCallback(() => {
    session.current++;
    byVoice.current = false;
    window.asistentec.unhear?.();
    hush();
    rest();
  }, [rest]);

  const talk = useCallback(() => {
    if (!now.current.state || now.current.busy) return;
    const s = now.current.state.settings, own = now.current.state.ready.transcribe;
    setMute(null);
    // El oído propio del teléfono no sabe hindi.
    const other = !!own && (!!s.routes.transcribe || deaf.current || (own.local && s.language !== "hi"));
    if (window.asistentec.hear && !other) {
      // El teléfono ya sabe escuchar: se usa su reconocimiento de voz.
      const mine = ++session.current;
      hush();
      setPhase("listening");
      const follow = byVoice.current; // sigue la conversación sola: si nadie habla, no hay que quejarse
      window.asistentec.hear(s.language, follow).then(({ text, error }) => {
        if (mine !== session.current) return;
        setPhase("idle");
        if (error === "deaf") {
          deaf.current = true;
          if (now.current.state!.ready.transcribe) return again.current(); // hay otra IA que escucha
          return setMute("deaf");
        }
        if (error === "permission") return setMute("permission");
        if (error === "network") return say("El reconocimiento de voz del teléfono necesita internet ahora mismo.", "bad");
        if (error === "silence" && follow) return;
        if (error) return say("No te he oído. Acércate un poco y mira que el micrófono no esté bloqueado en los ajustes rápidos.", "bad");
        if (!text.trim()) return;
        byVoice.current = true;
        ask(text).finally(() => (byVoice.current = false));
      });
      return;
    }
    if (!now.current.state.ready.transcribe) {
      go("providers");
      say("Para hablarme, descarga el paquete «Oído» o conecta una IA que escuche.");
      return;
    }
    if (attentive.current && ear.current) {
      stopVoice(); // segunda pulsación: cancelar
      return;
    }
    session.current++;
    hush();
    listen(true);
  }, [ask, listen, say, stopVoice]);
  again.current = talk;

  useEffect(() => window.asistentec.onTalk(talk), [talk]);
  useEffect(() => { if (changes) window.asistentec.tasksChanged?.(); }, [changes]);

  // En el teléfono, un encargo largo sigue aunque la persona mire otra app.
  useEffect(() => { if (busy) { window.asistentec.hold?.("task", true); return () => void window.asistentec.hold?.("task", false); } }, [busy]);

  // Escucha continua: se enciende y apaga con el ajuste.
  const wake = !!state?.settings.wake_word && !!state.ready.transcribe?.local;
  useEffect(() => {
    if (wake) {
      if (!ear.current) listen(false);
    } else if (ear.current && !attentive.current) {
      ear.current.stop();
      ear.current = null;
      setPhase("idle");
    }
  }, [wake, listen]);

  useEffect(() => {
    if (due?.tasks.length && phase !== "listening" && !busy) speak(due.tasks.map((t) => t.title).join(". ")).then(rest);
    // Solo al llegar un aviso nuevo.
    // eslint-disable-next-line
  }, [due]);

  // --- Conversación ---

  const open = useCallback(async (id: number | null) => {
    if (id !== null) setTarget("here"); // el historial del teléfono es suyo
    session.current++;
    hush();
    try {
      const past = id === null ? [] : await api.get<{ role: Turn["role"]; text: string; meta: Record<string, any> }[]>(`/conversations/${id}`);
      setTurns(past.map((m) => ({ ...turn(m.role, m.text), actions: m.meta.actions ?? [], asked: m.meta.asked, plan: m.meta.plan, unfinished: m.meta.unfinished, by: m.meta.by, local: m.meta.local })));
      now.current.conversation = id;
      setConversation(id);
    } catch (e) {
      fail(e);
    }
  }, [fail]);

  /** Mira cada poco cómo va la tarea en el ordenador, hasta que termina. */
  const follow = useCallback(async (job: Job): Promise<Job> => {
    let view = "", frame = -1, misses = 0;
    setFar({ job, view, lost: false });
    try {
      while (!over(job)) {
        await new Promise((r) => setTimeout(r, 700));
        try {
          const next = await api.get<FarJob | null>(`/remote/control?frame=${frame}`);
          if (!next || next.ident !== job.ident) throw new ApiError("Tu ordenador dejó la tarea a medias.");
          misses = 0;
          frame = next.frame;
          view = next.view || view;
          job = next;
          setFar({ job, view, lost: false });
        } catch (e) {
          // Un corte breve de la wifi no es el final: la tarea sigue en el ordenador.
          if (!(e instanceof ApiError) || e.code !== "no_reach" || ++misses > 10) throw e;
          setFar({ job, view, lost: true });
        }
      }
      return job;
    } finally {
      setFar(null);
    }
  }, []);

  watch.current = follow;

  const answerFar = useCallback((yes: boolean, text = "") => {
    setFar((f) => {
      if (f) api.post("/remote/control/answer", { yes, text, question: f.job.question, detail: f.job.detail }).catch(fail);
      return f && { ...f, job: { ...f.job, state: "running", question: "", detail: "" } };
    });
  }, [fail]);
  const stopFar = useCallback(() => void api.post("/remote/control/stop").catch(fail), [fail]);

  const setTarget = useCallback((next: Target) => {
    if (next === now.current.target || now.current.busy) return;
    session.current++;
    hush();
    now.current.target = next;
    now.current.conversation = null;
    localStorage.setItem("target", next);
    aim(next);
    setTurns([]);
    setConversation(null);
    if (next === "here") return;
    api.get<Hello>("/remote/hello").then(async ({ job }) => {
      // Si el ordenador ya estaba con una tarea, se sigue desde donde vaya.
      if (!job || now.current.busy || now.current.target !== "pc") return;
      now.current.busy = true;
      setBusy(true);
      setPhase("thinking");
      try {
        const end = await follow(job);
        setTurns((all) => [...all, { ...turn("assistant", end.summary), far: true, by: end.by, actions: ["Pantalla manejada"] }]);
      } finally {
        now.current.busy = false;
        setBusy(false);
        setPhase("idle");
      }
    }).catch(async (e) => {
      const known = e instanceof ApiError && e.code === "no_reach" ? await api.get<MyPc | null>("/remote").catch(() => null) : null;
      if (known?.wakes) say(`${known.pc} está apagado o dormido. Lo encenderé cuando me des una orden.`);
      else fail(e);
    });
  }, [fail, follow, say]);

  // Al volver a la app se saluda al ordenador: así el teléfono sabe lo último de él para cuando esté dormido.
  useEffect(() => {
    if (!isPhone || !pc) return;
    const greet = () => { if (document.visibilityState === "visible" && !now.current.busy) api.get<Hello>("/remote/hello").catch(() => {}); };
    greet();
    document.addEventListener("visibilitychange", greet);
    return () => document.removeEventListener("visibilitychange", greet);
  }, [pc?.pc]);

  const halt = useCallback(() => {
    session.current++;
    hush();
    const key = asking.current, id = now.current.conversation;
    if (key === null || (id === null && now.current.target !== "pc")) return;
    setTurns((all) => all.map((t) => (t.key === key ? { ...t, cards: t.cards.map((c) => (c.state === "open" ? { ...c, state: "rejected" } : c)) } : t)));
    api.post(now.current.target === "pc" ? "/remote/chat/stop" : "/chat/stop", { conversation: id }).catch(fail);
  }, [fail]);

  const decide = useCallback(async (key: number, card: Card, yes: boolean) => {
    const away = now.current.target === "pc";
    const base = away ? "/remote" : "";
    const goesOn = asking.current === key; // al dar el permiso, el encargo sigue solo y lo cuenta él
    hush();
    const mark = (state: Turn["cards"][0]["state"], note?: string) =>
      setTurns((all) => all.map((t) => (t.key === key ? { ...t, cards: t.cards.map((c) => (c.id === card.id ? { ...c, state, note } : c)) } : t)));
    mark("busy");
    try {
      if (yes && card.tool === "control_screen") {
        const { result } = await api.post<{ result: Job }>(`${base}/approvals/${card.id}`);
        mark("busy", "En ello…");
        const mine = goesOn ? session.current : ++session.current;
        now.current.busy = true;
        setBusy(true);
        setPhase("thinking");
        if (ear.current) ear.current.muted = true;
        let job = result;
        try {
          if (away) job = await follow(job);
          else {
            await window.asistentec.control();
            while (!over(job)) {
              await new Promise((r) => setTimeout(r, 500));
              job = await api.get<Job>("/control");
            }
          }
        } catch (e) {
          if (!away) await api.post("/control/stop").catch(() => {}); // a distancia, el ordenador tiene su propio panel
          throw e;
        } finally {
          if (!goesOn) {
            now.current.busy = false;
            setBusy(false);
            setPhase("idle");
          }
        }
        mark(job.state === "failed" ? "failed" : "done", { done: "Tarea terminada", stopped: "La paré a medias" }[job.state as string] ?? "No pude terminarla");
        if (goesOn) return;
        setTurns((all) => [...all, { ...turn("assistant", job.summary), far: away, by: job.by, actions: ["Pantalla manejada"] }]);
        setChanges((n) => n + 1);
        if (mine === session.current) await speak(job.summary);
        if (mine === session.current) rest();
      } else if (yes) {
        mark("done", (await api.post<{ label: string }>(`${base}/approvals/${card.id}`)).label);
        setChanges((n) => n + 1);
      } else {
        await api.del(`${base}/approvals/${card.id}`);
        mark("rejected");
      }
    } catch (e) {
      mark("failed", e instanceof ApiError ? e.message : "No se pudo hacer.");
      if (card.tool === "control_screen" && !goesOn) rest();
    }
  }, [speak, rest, follow]);

  const look = useCallback(async (key: number, yes: boolean) => {
    const from = turns.find((t) => t.key === key);
    const asked = from?.look;
    if (!asked) return;
    const mark = (state: "done" | "rejected") =>
      setTurns((all) => all.map((t) => (t.key === key ? { ...t, look: { ...asked, state } } : t)));
    if (!yes) {
      mark("rejected");
      if (from.plan || from.actions.length) await ask(asked.question); // a mitad de un encargo, sigue sin mirar
      return;
    }
    if (from.far) { // la foto la hace el ordenador, de su propia pantalla
      mark("done");
      return ask(asked.question, [], true);
    }
    try {
      const image = asked.source === "camera" ? await snapshot() : await window.asistentec.captureScreen();
      if (!image) throw new ApiError("Tu escritorio no permitió capturar la pantalla.");
      mark("done");
      await ask(asked.question, [image]);
    } catch (e) {
      fail(e instanceof DOMException ? new ApiError("No se pudo abrir la cámara.") : e);
    }
  }, [turns, ask, fail]);

  // Con permiso para todo, la imagen se toma sin preguntar. Lo del ordenador lo decide el ordenador.
  const seen = useRef(0);
  const last = turns[turns.length - 1];
  const wanted = !busy && last?.look?.state === "open" && !last.far && state?.settings.trust ? last.key : 0;
  useEffect(() => {
    if (!wanted || seen.current === wanted) return;
    seen.current = wanted; // si falla, quedan los botones
    look(wanted, true);
  }, [wanted, look]);

  const value = useMemo<Store>(() => ({
    state: state!, page, go, refresh, save, say, fail, toast, due, clearDue: () => setDue(null), changes,
    turns, conversation, busy, ask, open, halt, decide, look, phase, mute, clearMute: () => setMute(null), talk, stopVoice,
    pc, setPc, target, setTarget, far, answerFar, stopFar, waking,
  }), [waking, pc, target, setTarget, far, answerFar, stopFar, halt, state, page, refresh, save, say, fail, toast, due, changes, turns, conversation, busy, ask, open, decide, look, phase, mute, talk, stopVoice]);

  if (broken || !state) return <>{waiting(broken)}</>;
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

/** Carga datos y los vuelve a pedir cuando algo cambia (también si lo cambió el asistente). */
export function useData<T>(path: string | null, empty: T): [T, () => Promise<void>, boolean] {
  const { changes, fail } = useStore();
  const [data, setData] = useState(empty);
  const [loading, setLoading] = useState(true);
  const latest = useRef(0);
  const load = useCallback(async () => {
    if (path === null) return;
    const mine = ++latest.current;
    try {
      const next = await api.get<T>(path);
      if (mine === latest.current) setData(next);
    } catch (e) {
      if (mine === latest.current) fail(e);
    } finally {
      if (mine === latest.current) setLoading(false);
    }
  }, [path, fail]);
  useEffect(() => {
    load();
  }, [load, changes]);
  return [data, load, loading];
}
