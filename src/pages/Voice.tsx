// Elegir quién te acompaña y con qué voz habla.
import { Volume2 } from "lucide-react";
import { useState } from "react";
import { api, type Language } from "../api";
import { CAST, PORTRAIT } from "../Figure";
import { useData, useStore } from "../store";
import { hush, play } from "../voice";
import { Packs } from "./Providers";

interface Voices { provider: string; by: string; items: { id: string; label: string }[]; own: string; natural: boolean }

const SAMPLE: Record<Language, (name: string) => string> = {
  es: (n) => `¡Hola! Soy ${n}. ¿En qué te ayudo hoy?`,
  en: (n) => `Hi! I'm ${n}. How can I help you today?`,
  hi: (n) => `नमस्ते! मैं ${n} हूँ। आज मैं आपकी क्या मदद करूँ?`,
};

export default function Voice() {
  const { state, save, fail } = useStore();
  const s = state.settings;
  const [voices, reload] = useData<Voices | null>("/voices", null);
  const [busy, setBusy] = useState(false);
  const chosen = (voices && s.voices[voices.provider]) || "";

  const hear = async (voice: string) => {
    hush();
    setBusy(true);
    try {
      const audio = await api.audio(SAMPLE[s.language](s.assistant_name), s.language, voice);
      setBusy(false);
      await play(audio);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const pick = async (voice: string) => {
    const { [voices!.provider]: _, ...rest } = s.voices;
    await save({ voices: voice ? { ...rest, [voices!.provider]: voice } : rest });
    hear(voice || voices!.own);
  };

  return (
    <section className="panel">
      <h2>Tu asistente</h2>
      <div className="figures">
        {CAST.map(([id, label]) => (
          <button key={id} aria-pressed={s.character === id} onClick={() => save({ character: id }).then(reload)}><img src={PORTRAIT[id]} alt="" />{label}</button>
        ))}
      </div>
      {voices && voices.items.length > 0 && (
        <label className="voice">Su voz
          <span className="row">
            <select value={chosen} onChange={(e) => pick(e.target.value)}>
              <option value="">La del personaje ({voices.items.find((v) => v.id === voices.own)?.label.toLowerCase() ?? voices.own})</option>
              {voices.items.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}
            </select>
            <button type="button" disabled={busy} onClick={() => hear(chosen || voices.own)}><Volume2 size={17} />{busy ? "Preparando…" : "Escuchar"}</button>
          </span>
          <small>{voices.provider === "local" ? "Se genera en tu ordenador, sin internet." : `Por internet, con ${voices.by}.`}</small>
        </label>
      )}
      {voices && !voices.natural && <Packs only="voice-natural" after={reload} />}
    </section>
  );
}
