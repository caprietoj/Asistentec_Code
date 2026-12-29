// El asistente en pantalla: primero su retrato, y en cuanto está modelado, el personaje en 3D.
import { useEffect, useRef, useState } from "react";
import type { Character } from "./api";
import type { Stage } from "./cast/stage";
import dino from "./cast/portraits/dino.png";
import fox from "./cast/portraits/fox.png";
import panda from "./cast/portraits/panda.png";
import penguin from "./cast/portraits/penguin.png";
import robot from "./cast/portraits/robot.png";
import { isPhone } from "./phone";
import type { Phase } from "./store";

export const PORTRAIT: Record<Character, string> = { dino, robot, fox, panda, penguin };
export const CAST: [Character, string][] = [["robot", "Robot"], ["dino", "Dinosaurio"], ["fox", "Zorro"], ["panda", "Panda"], ["penguin", "Pingüina"]];

export function Figure({ who, phase }: { who: Character; phase: Phase }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const stage = useRef<Stage>(null);
  const now = useRef(phase);
  const [ready, setReady] = useState(false);
  const [life, setLife] = useState(0); // cambia cuando hay que volver a montar el dibujo
  now.current = phase;

  useEffect(() => {
    let live = true, again = 0;
    setReady(false);
    // El sistema puede retirar la aceleración 3D (al cambiar de app o por falta de memoria) y el dibujo se queda vacío:
    // se enseña el retrato y se monta otra vez en un lienzo nuevo.
    const surface = canvas.current!;
    const lost = () => {
      if (!live) return;
      setReady(false);
      const retry = () => (document.hidden ? (again = window.setTimeout(retry, 1000)) : setLife((n) => n + 1));
      again = window.setTimeout(retry, Math.min(30000, 400 * 2 ** life));
    };
    surface.addEventListener("webglcontextlost", lost);
    // Prepararlo ocupa un momento: se espera a que la pantalla ya esté pintada.
    const timer = setTimeout(async () => {
      const [{ Stage }, pieces] = await Promise.all([import("./cast/stage"), import("./cast/shelf").then((m) => m.shelf(who, isPhone))]);
      if (!live || !canvas.current) return;
      try {
        stage.current = new Stage(canvas.current, who, pieces);
      } catch (e) {
        console.warn("Sin personaje en 3D:", e);
        return; // sin aceleración 3D se queda el retrato
      }
      stage.current.phase = now.current;
      stage.current.start();
      setReady(true);
    }, 60);
    const follow = (e: PointerEvent) => {
      const box = canvas.current!.getBoundingClientRect();
      const dx = e.clientX - (box.left + box.width / 2), dy = box.top + box.height * 0.35 - e.clientY;
      const far = Math.hypot(dx, dy) || 1, reach = Math.min(1, far / 300);
      stage.current?.look((dx / far) * reach, (dy / far) * reach);
    };
    window.addEventListener("pointermove", follow);
    return () => {
      live = false;
      clearTimeout(timer);
      clearTimeout(again);
      surface.removeEventListener("webglcontextlost", lost);
      window.removeEventListener("pointermove", follow);
      stage.current?.dispose();
      stage.current = null;
    };
  }, [who, life]);

  useEffect(() => {
    if (stage.current) stage.current.set(phase);
  }, [phase]);

  return (
    <span className={ready ? "cast ready" : "cast"} aria-hidden="true">
      <img src={PORTRAIT[who]} alt="" />
      <canvas key={`${who}-${life}`} ref={canvas} />
    </span>
  );
}
