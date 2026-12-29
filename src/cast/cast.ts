// El reparto: cinco personajes propios. Unidades: los pies en y = 0 y unas cuatro y media de alto.
import { CylinderGeometry, Group, Mesh, MeshBasicMaterial, MeshStandardMaterial, Object3D, PointLight, SphereGeometry, TorusGeometry } from "three";
import type { Character } from "../api";
import { eye, furry, mouth, solid, type Eye } from "./parts";
import { ball, block, both, cut, front, keep, limb, melt, mesh, paint, ring, swell, type Field, type Paint } from "./sculpt";

export interface Rig {
  body: Object3D;
  head: Object3D;
  arms: [Object3D, Object3D]; // a la izquierda y a la derecha de quien mira
  eyes: { look(x: number, y: number): void; lid(shut: number): void }[];
  mouth(open: number, time: number): void;
  tail?: Object3D;
  /** Lo que reacciona a la voz: cresta, orejas o antena. */
  react?(level: number, time: number): void;
}

const CELL = 0.038;

const at = <T extends Object3D>(o: T, x: number, y: number, z: number): T => { o.position.set(x, y, z); return o; };
const group = (...children: Object3D[]) => { const g = new Group(); g.add(...children); return g; };
const eyes = (face: Field, x: number, y: number, r: number, o: Parameters<typeof eye>[4]): Eye[] => [eye(face, -x, y, r, o), eye(face, x, y, r, o)];
const slab = (axis: 0 | 1 | 2, from: number, to: number): Field => (...p) => Math.abs(p[axis] - (from + to) / 2) - (to - from) / 2;

/** Brazo colgando desde el hombro. El hombro es el centro de giro. */
function arm(side: 1 | -1, build: (geometry: Field, box: [number, number, number, number, number, number]) => Object3D, thick = 0.2, hand = 0.25): Object3D {
  const f = melt(0.12, limb([0, 0, 0], [side * 0.3, -0.62, 0.1], thick, thick * 0.92), ball(side * 0.33, -0.72, 0.12, hand, hand * 1.02, hand * 0.95), ball(side * 0.15, -0.63, 0.24, 0.1, 0.13, 0.1));
  return at(group(build(f, [-0.7, -1.1, -0.45, 0.7, 0.35, 0.55])), side * 0.56, 1.42, 0.04);
}

function nose(face: Field, y: number, wide: number, color = "#231815"): Mesh {
  const g = mesh(melt(0.08, ball(0, 0, 0, wide, wide * 0.62, wide * 0.6), ball(0, -wide * 0.3, 0, wide * 0.5, wide * 0.5, wide * 0.5)), [-0.4, -0.35, -0.35, 0.4, 0.35, 0.35], 0.022, paint(color, 0));
  return at(solid(g, { rough: 0.25, coat: 0.8 }), 0, y, front(face, 0, y) + wide * 0.12);
}

// --- Dino: el de siempre, ahora con volumen. Su cresta sigue siendo el medidor de voz. ---

function dino(): Rig {
  const skin = "#ff7a55", dark = "#e8593a", cream = "#ffe2c0", gold = "#ffc044";
  const face = melt(0.3, ball(0, 0.98, 0, 1.1, 1.0, 0.98), ball(0, 0.58, 0.5, 0.78, 0.5, 0.6), ...both((s) => ball(s * 0.62, 0.62, 0.4, 0.42, 0.38, 0.4)));
  const skinned = (f: Field, box: Parameters<typeof mesh>[1], p: Paint) => solid(mesh(f, box, CELL, p), { rough: 0.62, sheen: 0.08 });
  const head = group(skinned(face, [-1.35, -0.2, -1.2, 1.35, 2.2, 1.4], paint(skin, 0,
    { in: ball(0, 0.36, 0.98, 0.74, 0.42, 0.62), color: cream, soft: 0.05 },
    ...both((s) => ({ in: ball(s * 0.86, 0.62, 0.55, 0.2), color: "#ff5d4d", soft: 0.16 })),
    ...both((s) => ({ in: ball(s * 0.13, 0.72, 1.1, 0.045, 0.06, 0.2), color: "#8c2f22", soft: 0.02 })))));
  const m = mouth(face, { y: 0.4, wide: 0.42, smile: 0.13, deep: 0.3 });
  const e = eyes(face, 0.42, 1.12, 0.29, { iris: "#8a4a1c", lid: skin });
  const plates: Object3D[] = [];
  const plate = mesh(melt(0.1, ball(0, 0.2, 0, 0.27, 0.36, 0.12), ball(0, 0.45, 0, 0.13, 0.22, 0.08)), [-0.4, -0.25, -0.25, 0.4, 0.8, 0.25], 0.03, paint(gold, 0, { in: slab(1, -1, 0.02), color: "#ff9636", soft: 0.35 }));
  for (let i = -3; i <= 3; i++) {
    const hinge = at(new Group(), 0, 0.98, -0.18);
    hinge.rotation.z = -i * 0.43;
    const p = at(solid(plate, { rough: 0.5, sheen: 0.05 }), 0, 0.93, 0);
    hinge.add(p);
    plates.push(p);
    head.add(hinge);
  }
  head.add(m.root, ...e.map((x) => x.root));
  const trunk = melt(0.28, ball(0, 0.98, 0, 0.72, 0.84, 0.62), limb([0, 1.4, 0], [0, 1.8, 0], 0.42), ...both((s) => ball(s * 0.4, 0.34, 0.06, 0.32, 0.36, 0.34)), ...both((s) => ball(s * 0.42, 0.13, 0.24, 0.29, 0.15, 0.38)));
  const body = group(skinned(trunk, [-0.95, -0.08, -0.85, 0.95, 2.05, 0.95], paint(skin, 0,
    { in: ball(0, 0.95, 0.62, 0.5, 0.68, 0.5), color: cream, soft: 0.05 }, { in: slab(1, -0.3, 0.09), color: dark, soft: 0.1 })));
  const tailField = melt(0.25, limb([0.1, 0.05, 0], [0.75, -0.1, -0.05], 0.36, 0.25), limb([0.75, -0.1, -0.05], [1.12, 0.38, 0], 0.25, 0.1));
  const tail = at(group(skinned(tailField, [-0.35, -0.55, -0.5, 1.4, 0.7, 0.5], paint(skin, 0))), 0.25, 0.48, -0.36);
  // Pañuelo de punto anudado delante.
  const scarf = melt(0.12, ring(1.6, 0.52, 0.12, 0.02, 0.9), ball(0, 1.42, 0.56, 0.3, 0.2, 0.1), ball(0, 1.27, 0.6, 0.15, 0.16, 0.08));
  body.add(solid(mesh(scarf, [-0.8, 0.95, -0.75, 0.8, 1.85, 0.85], CELL, paint("#12a594", 0)), { rough: 0.85, sheen: 0.15 }));
  const arms = ([-1, 1] as const).map((s) => arm(s, (f, box) => skinned(f, box, paint(skin, 0)))) as [Object3D, Object3D];
  return {
    body, head, arms, tail, eyes: e, mouth: m.open,
    react: (level, t) => plates.forEach((p, i) => p.scale.set(1, 1 + level * (0.35 + 0.3 * Math.sin(t * (7 + i * 1.7) + i * 2.1)), 1)),
  };
}

// --- Robot: esmalte crema y naranja, visera oscura y una sola antena que se enciende al oírte. ---

function robot(): Rig {
  const shell = "#f4efe4", joint = "#333b4d", accent = "#ff8a3c", glow = "#5ff2d6";
  const enamel = (f: Field, box: Parameters<typeof mesh>[1], p: Paint) => solid(mesh(f, box, 0.034, p), { rough: 0.32, coat: 0.9 });
  const skull = block(0, 0.95, 0, 1.12, 0.84, 0.88, 0.6);
  const window = block(0, 0.92, 0.85, 0.86, 0.55, 0.5, 0.34);
  const visor = keep(0.03, swell(skull, 0.012), window);
  const head = group(
    enamel(cut(0.05, skull, swell(keep(0.03, swell(skull, 0.2), window), 0.02)), [-1.3, -0.1, -1.1, 1.3, 2, 1.1], paint(shell, 0, { in: slab(0, -0.07, 0.07), color: accent, soft: 0.012 })),
    solid(mesh(visor, [-1, 0.2, 0.2, 1, 1.6, 1.1], 0.034, paint("#10182b", 0)), { rough: 0.12, coat: 1 }),
    ...([-1, 1] as const).map((s) => {
      const cup = solid(mesh(melt(0.05, block(0, 0, 0, 0.13, 0.33, 0.33, 0.12), block(s * 0.1, 0, 0, 0.1, 0.2, 0.2, 0.08)), [-0.35, -0.45, -0.45, 0.35, 0.45, 0.45], 0.03, paint(accent, 0)), { rough: 0.35, coat: 0.7 });
      return at(cup, s * 1.16, 0.95, 0);
    }));
  const lit = () => new MeshBasicMaterial({ color: glow, toneMapped: false });
  const bar = (r: number) => new Mesh(new SphereGeometry(r, 28, 20), lit());
  const lamps = [-0.36, 0.36].map((x) => {
    const g = at(new Group(), x, 1.04, front(visor, x, 1.04));
    const o = bar(0.17);
    o.scale.z = 0.16;
    g.add(o);
    head.add(g);
    return { g, o };
  });
  const teeth = Array.from({ length: 9 }, (_, i) => {
    const x = (i - 4) * 0.082, y = 0.62 + 0.0052 * (i - 4) ** 2;
    const b = at(bar(0.031), x, y, front(visor, x, y));
    b.scale.z = 0.3;
    head.add(b);
    return b;
  });
  const tip = at(new Mesh(new SphereGeometry(0.13, 24, 18), new MeshStandardMaterial({ color: accent, emissive: accent, emissiveIntensity: 0.25, roughness: 0.3 })), 0.3, 2.3, 0);
  const rod = at(new Mesh(new CylinderGeometry(0.03, 0.045, 0.55, 14), new MeshStandardMaterial({ color: joint, metalness: 0.6, roughness: 0.35 })), 0.26, 1.98, 0);
  rod.rotation.z = -0.14;
  const lamp = at(new PointLight(accent, 0, 3), 0.3, 2.4, 0.3);
  head.add(tip, rod, lamp);

  const chest = melt(0.12, block(0, 1.12, 0, 0.66, 0.5, 0.5, 0.34), ball(0, 0.78, 0, 0.5, 0.36, 0.44));
  const body = group(
    enamel(chest, [-0.85, 0.3, -0.7, 0.85, 1.75, 0.7], paint(shell, 0, { in: slab(1, 0.2, 0.7), color: joint, soft: 0.014 }, { in: slab(1, 0.7, 0.76), color: accent, soft: 0.012 })),
    solid(mesh(limb([0, 1.5, 0], [0, 1.85, 0], 0.2), [-0.3, 1.2, -0.3, 0.3, 2.1, 0.3], 0.034, paint(joint, 0)), { rough: 0.5, metal: 0.4 }),
    ...([-1, 1] as const).map((s) => enamel(melt(0.05, limb([s * 0.32, 0.6, 0], [s * 0.36, 0.3, 0.03], 0.15), block(s * 0.38, 0.17, 0.12, 0.27, 0.18, 0.38, 0.16)), [-0.8, -0.08, -0.45, 0.8, 0.85, 0.65],
      paint(shell, 0, { in: slab(1, 0.33, 0.9), color: joint, soft: 0.014 }, { in: slab(1, -0.1, 0.07), color: accent, soft: 0.012 }))));
  // Un corazón de luz en el pecho.
  const heart = at(new Mesh(new TorusGeometry(0.13, 0.03, 12, 36), lit()), 0, 1.2, front(chest, 0, 1.2) - 0.01);
  body.add(heart);
  const arms = ([-1, 1] as const).map((s) => arm(s, (f, box) => enamel(f, box, paint(shell, 0, { in: ball(s * 0.17, -0.34, 0.05, 0.22, 0.09, 0.3, s * 0.4), color: joint, soft: 0.014 }, { in: ball(s * 0.33, -0.78, 0.12, 0.33, 0.27, 0.36), color: accent, soft: 0.014 })), 0.17, 0.23)) as [Object3D, Object3D];
  return {
    body, head, arms,
    eyes: lamps.map(({ g, o }, i) => ({
      look: (x, y) => { const px = (i ? 0.36 : -0.36) + x * 0.1, py = 1.04 + y * 0.08; g.position.set(px, py, front(visor, px, py)); },
      lid: (shut) => o.scale.set(1 + shut * 0.12, Math.max(0.13, 1.12 - shut), 0.16),
    })),
    mouth: (open, t) => teeth.forEach((b, i) => { b.scale.y = 1 + open * (1.4 + 1.6 * Math.abs(Math.sin(t * (9 + i * 1.3) + i * 1.9))) * (1 - Math.abs(i - 4) * 0.13); }),
    react: (level, t) => {
      (tip.material as MeshStandardMaterial).emissiveIntensity = 0.25 + level * 2.4;
      lamp.intensity = level * 3;
      heart.scale.setScalar(1 + level * 0.25 + 0.03 * Math.sin(t * 2.4));
    },
  };
}

// --- Zorro: aviador, con gafas en la frente y pañuelo verde. ---

function fox(): Rig {
  const coat = "#ee6a1f", cream = "#fff0dc", dark = "#3a2019";
  const face = melt(0.26, ball(0, 0.92, 0, 1.0, 0.88, 0.86), ...both((s) => ball(s * 0.66, 0.64, 0.16, 0.5, 0.38, 0.46, -s * 0.35)), limb([0, 0.62, 0.55], [0, 0.56, 1.06], 0.4, 0.2));
  const earShape = (s: number) => cut(0.05, melt(0.12, ball(0, 0.25, 0, 0.32, 0.5, 0.17, s * 0.1), ball(s * 0.05, 0.62, 0, 0.13, 0.26, 0.09, s * 0.1)), ball(s * 0.01, 0.3, 0.2, 0.19, 0.42, 0.16));
  const head = group(furry(mesh(face, [-1.4, -0.25, -1.1, 1.4, 2, 1.5], CELL, paint(coat, 1,
    ...both((s) => ({ in: ball(s * 0.66, 0.44, 0.42, 0.52, 0.34, 0.62, -s * 0.5), color: cream, soft: 0.07 })),
    { in: ball(0, 0.42, 0.9, 0.34, 0.24, 0.62), color: cream, soft: 0.06, fur: 0.35 },
    { in: ball(0, 0.55, 1.05, 0.3, 0.3, 0.45), fur: 0.18, soft: 0.2 },
    ...both((s) => ({ in: ball(s * 0.4, 0.95, 0.8, 0.34, 0.4, 0.4), fur: 0.3, soft: 0.2 })),
    { in: ball(0, 0.35, 1.0, 0.36, 0.2, 0.45), fur: 0.04, soft: 0.12 })), 0.085));
  const ears = ([-1, 1] as const).map((s) => {
    const e = at(furry(mesh(earShape(s), [-0.5, -0.35, -0.3, 0.5, 1.05, 0.35], 0.032, paint(coat, 0.7, { in: slab(1, 0.52, 2), color: dark, soft: 0.1 }, { in: ball(0, 0.28, 0.16, 0.2, 0.42, 0.14), color: "#ffd9bd", fur: 0.5, soft: 0.05 })), 0.09), s * 0.62, 1.42, -0.08);
    e.rotation.z = -s * 0.24;
    head.add(e);
    return e;
  });
  const m = mouth(face, { y: 0.35, wide: 0.24, smile: 0.09, deep: 0.17, lift: 0.03, teeth: false });
  const e = eyes(face, 0.4, 0.96, 0.265, { iris: "#a4561a", lid: coat, out: 0.16 });
  head.add(m.root, nose(face, 0.68, 0.14), ...e.map((x) => x.root));
  // Gafas de aviador subidas a la frente, con su correa.
  const strap = keep(0.03, swell(melt(0.26, ball(0, 0.92, 0, 1.0, 0.88, 0.86)), 0.085), (_x, y, z) => Math.abs((y - 1.5) * 0.93 + z * 0.1) - 0.06);
  head.add(solid(mesh(strap, [-1.25, 0.8, -1.2, 1.25, 2, 1.2], CELL, paint("#5b3320", 0)), { rough: 0.7 }));
  for (const s of [-1, 1]) {
    const g = at(new Group(), s * 0.285, 1.62, 0.66);
    g.rotation.set(-0.72, s * 0.2, 0);
    const rim = new Mesh(new TorusGeometry(0.225, 0.058, 16, 40), new MeshStandardMaterial({ color: "#c98a3b", metalness: 0.85, roughness: 0.28 }));
    const glass = new Mesh(new SphereGeometry(0.225, 28, 18), new MeshStandardMaterial({ color: "#174a5c", roughness: 0.06, metalness: 0.35 }));
    glass.scale.z = 0.34;
    rim.castShadow = true;
    g.add(rim, glass);
    head.add(g);
  }
  const trunk = melt(0.25, ball(0, 0.98, 0, 0.58, 0.8, 0.5), limb([0, 1.35, 0], [0, 1.8, 0], 0.36), ...both((s) => limb([s * 0.3, 0.7, 0], [s * 0.34, 0.2, 0.04], 0.27, 0.22)), ...both((s) => ball(s * 0.36, 0.14, 0.2, 0.24, 0.15, 0.33)));
  const body = group(furry(mesh(trunk, [-0.85, -0.08, -0.75, 0.85, 2.05, 0.85], CELL, paint(coat, 1,
    { in: ball(0, 1.15, 0.5, 0.36, 0.62, 0.4), color: cream, soft: 0.06 }, { in: slab(1, -1, 0.42), color: dark, fur: 0.6, soft: 0.16 })), 0.07));
  const scarf = melt(0.12, ring(1.58, 0.46, 0.14, 0.02, 0.92), ball(0.24, 1.42, 0.5, 0.15, 0.15, 0.11), limb([0.26, 1.36, 0.54], [0.36, 0.98, 0.58], 0.09, 0.13));
  body.add(solid(mesh(scarf, [-0.8, 0.7, -0.75, 0.8, 1.9, 0.85], CELL, paint("#1f8a5b", 0, { in: slab(1, 0.6, 0.96), color: "#f4d35e", soft: 0.02 })), { rough: 0.9, sheen: 0.15 }));
  const brush = melt(0.3, limb([0, 0, 0], [0.55, 0.1, -0.1], 0.18, 0.34), limb([0.55, 0.1, -0.1], [0.95, 0.85, -0.05], 0.38, 0.33), ball(1.0, 1.3, 0, 0.2, 0.36, 0.2, -0.05));
  const tail = at(group(furry(mesh(brush, [-0.35, -0.5, -0.7, 1.55, 1.9, 0.6], CELL, paint(coat, 1, { in: slab(1, 1.02, 3), color: cream, soft: 0.14 })), 0.12)), 0.2, 0.5, -0.35);
  const arms = ([-1, 1] as const).map((s) => arm(s, (f, box) => furry(mesh(f, box, CELL, paint(coat, 0.8, { in: slab(1, -2, -0.42), color: dark, fur: 0.45, soft: 0.14 })), 0.08), 0.18, 0.22)) as [Object3D, Object3D];
  return { body, head, arms, tail, eyes: e, mouth: m.open, react: (l) => ears.forEach((x, i) => { x.rotation.z = (i ? -1 : 1) * (0.24 - l * 0.3); x.rotation.x = l * 0.15; }) };
}

// --- Panda: jardinero, con sombrero de paja, peto y una flor. ---

function panda(): Rig {
  const white = "#fffaf1", black = "#26262b", straw = "#edc06a";
  const face = melt(0.28, ball(0, 0.95, 0, 1.12, 0.95, 0.92), ...both((s) => ball(s * 0.62, 0.62, 0.25, 0.52, 0.42, 0.5)), ball(0, 0.6, 0.74, 0.42, 0.32, 0.36));
  const head = group(furry(mesh(face, [-1.4, -0.25, -1.15, 1.4, 2.1, 1.35], CELL, paint(white, 1,
    ...both((s) => ({ in: ball(s * 0.47, 0.97, 0.8, 0.35, 0.42, 0.5, s * 0.5), color: black, soft: 0.05, fur: 0.35 })),
    { in: ball(0, 0.52, 1.0, 0.32, 0.26, 0.4), fur: 0.1, soft: 0.16 },
    ...both((s) => ({ in: ball(s * 0.82, 0.55, 0.62, 0.17), color: "#ffc4bb", soft: 0.18 })))), 0.07));
  const ears = ([-1, 1] as const).map((s) => {
    const e = at(furry(mesh(cut(0.05, ball(0, 0, 0, 0.34, 0.34, 0.2), ball(0, 0, 0.26, 0.2, 0.2, 0.16)), [-0.5, -0.5, -0.35, 0.5, 0.5, 0.4], 0.032, paint(black, 0.8)), 0.09), s * 0.98, 1.6, -0.08);
    head.add(e);
    return e;
  });
  const m = mouth(face, { y: 0.41, wide: 0.23, smile: 0.09, deep: 0.17, lift: 0.028, teeth: false });
  const e = eyes(face, 0.43, 1.0, 0.25, { iris: "#7a431d", lid: black, out: 0.14, lash: "#85858f" });
  head.add(m.root, nose(face, 0.7, 0.14), ...e.map((x) => x.root));
  // Sombrero: ala ancha, copa y cinta, con la trama de la paja marcada en anillos.
  const weave: Paint = (x, y, z) => { const p = paint(straw, 0, { in: slab(1, 0.05, 0.2), color: "#d9482f", soft: 0.012 })(x, y, z); const r = Math.hypot(x, z) * 34 + y * 30; const k = 0.88 + 0.12 * Math.sin(r); return { color: [p.color[0] * k, p.color[1] * k, p.color[2] * k], fur: 0 }; };
  const hat = melt(0.07, (x, y, z) => { const r = Math.hypot(x, z); return Math.max(Math.abs(y - 0.05 * Math.cos(Math.atan2(z, x) * 2) * r * r + 0.03) - 0.035, r - 1.12) * 0.8; }, keep(0.08, ball(0, -0.05, 0, 0.62, 0.62, 0.6), slab(1, -0.08, 0.5)));
  const brim = at(solid(mesh(hat, [-1.25, -0.25, -1.25, 1.25, 0.7, 1.25], 0.045, weave), { rough: 0.85 }), 0.05, 1.79, -0.1);
  brim.rotation.set(-0.2, 0, -0.09);
  const flower = at(new Group(), -0.44, 0.17, 0.5);
  for (let i = 0; i < 6; i++) {
    const petal = new Mesh(new SphereGeometry(0.085, 16, 12), new MeshStandardMaterial({ color: "#ffffff", roughness: 0.7 }));
    petal.position.set(Math.cos(i * 1.047) * 0.11, Math.sin(i * 1.047) * 0.11, 0);
    petal.scale.z = 0.45;
    flower.add(petal);
  }
  flower.add(at(new Mesh(new SphereGeometry(0.075, 16, 12), new MeshStandardMaterial({ color: "#ffb52e", roughness: 0.6 })), 0, 0, 0.03));
  flower.rotation.y = -0.6;
  brim.add(flower);
  head.add(brim);
  const trunk = melt(0.28, ball(0, 0.95, 0, 0.78, 0.84, 0.66), limb([0, 1.4, 0], [0, 1.8, 0], 0.44), ...both((s) => limb([s * 0.38, 0.55, 0], [s * 0.42, 0.2, 0.06], 0.33, 0.28)), ...both((s) => ball(s * 0.44, 0.15, 0.2, 0.29, 0.17, 0.35)));
  const body = group(furry(mesh(trunk, [-1, -0.08, -0.9, 1, 2.05, 0.95], CELL, paint(white, 1, { in: slab(1, 1.28, 3), color: black, soft: 0.07 }, { in: slab(1, -1, 0.3), color: black, fur: 0.7, soft: 0.06 }, { in: slab(1, 0.26, 1.0), fur: 0, soft: 0.05 }, { in: ball(0, 1.1, 0.6, 0.5, 0.75, 0.6), fur: 0, soft: 0.1 })), 0.06));
  // Peto vaquero hecho a la medida del cuerpo.
  const wide = swell(trunk, 0.075);
  const bib = keep(0.04, wide, melt(0.06, (_x, y) => Math.max(y - 0.92, 0.3 - y), (x, y, z) => Math.max(Math.abs(x) - 0.4, y - 1.3, 0.5 - y, -z)));
  const straps = both((s) => keep(0.03, swell(trunk, 0.085), (x, y) => Math.max(Math.abs(x - s * 0.34) - 0.075, 0.8 - y, y - 1.72)));
  const denim = paint("#3f78b5", 0, { in: slab(1, 0.2, 0.36), color: "#8fb8df", soft: 0.012 });
  body.add(solid(mesh(melt(0.02, bib, ...straps), [-1.05, 0.15, -0.95, 1.05, 1.9, 0.98], 0.042, denim), { rough: 0.9, sheen: 0.1 }));
  const pocket = swell(keep(0.04, swell(trunk, 0.1), block(0, 0.95, 0.7, 0.21, 0.17, 0.5, 0.06)), 0);
  body.add(solid(mesh(pocket, [-0.4, 0.65, 0.2, 0.4, 1.25, 1], 0.03, paint("#34689f", 0)), { rough: 0.9 }));
  for (const s of [-1, 1]) body.add(at(solid(new SphereGeometry(0.065, 18, 14), { color: "#f3c14b", rough: 0.3, metal: 0.5 }), s * 0.34, 1.23, front(trunk, s * 0.34, 1.23) + 0.09));
  const arms = ([-1, 1] as const).map((s) => arm(s, (f, box) => furry(mesh(f, box, CELL, paint(black, 0.9)), 0.085), 0.24, 0.27)) as [Object3D, Object3D];
  arms.forEach((a, i) => { a.position.x = (i ? 1 : -1) * 0.66; });
  return { body, head, arms, eyes: e, mouth: m.open, react: (l) => ears.forEach((x, i) => { x.rotation.z = (i ? -1 : 1) * l * 0.35; x.scale.setScalar(1 + l * 0.08); }) };
}

// --- Pingüina: marinera de lluvia, con sueste e impermeable amarillos. ---

function penguin(): Rig {
  const navy = "#27395f", white = "#fdfaf4", coat = "#ffc928", beak = "#ff9a2b";
  const face = melt(0.28, ball(0, 0.94, 0, 1.04, 0.95, 0.92), ...both((s) => ball(s * 0.56, 0.62, 0.22, 0.5, 0.42, 0.48)));
  const head = group(furry(mesh(face, [-1.3, -0.25, -1.1, 1.3, 2.05, 1.2], CELL, paint(navy, 1,
    { in: melt(0.12, ...both((s) => ball(s * 0.38, 0.92, 0.78, 0.43, 0.5, 0.62)), ball(0, 0.42, 0.8, 0.62, 0.4, 0.6)), color: white, soft: 0.05, fur: 0.7 },
    ...both((s) => ({ in: ball(s * 0.72, 0.56, 0.68, 0.16), color: "#ffb3a8", soft: 0.18 })))), 0.055, 58));
  const e = eyes(face, 0.4, 0.98, 0.235, { iris: "#4d6fb8", lid: white, out: 0.06 });
  // Pico en dos piezas: la de abajo es la que se mueve al hablar.
  const z = front(face, 0, 0.66);
  const upper = keep(0.05, melt(0.12, ball(0, 0, 0, 0.3, 0.17, 0.2), limb([0, 0.02, 0.05], [0, -0.03, 0.36], 0.15, 0.05)), slab(1, -0.045, 1));
  const lower = keep(0.05, melt(0.1, ball(0, 0, 0, 0.25, 0.14, 0.17), limb([0, -0.02, 0.05], [0, -0.02, 0.27], 0.12, 0.05)), slab(1, -1, 0.0));
  const gloss = { rough: 0.35, coat: 0.5 };
  const top = at(solid(mesh(upper, [-0.4, -0.25, -0.3, 0.4, 0.3, 0.55], 0.024, paint(beak, 0)), gloss), 0, 0.7, z);
  const jaw = at(solid(mesh(lower, [-0.4, -0.3, -0.3, 0.4, 0.15, 0.5], 0.024, paint("#f07f1c", 0, { in: slab(1, -0.02, 1), color: "#d94b55", soft: 0.02 })), gloss), 0, 0.665, z);
  head.add(top, jaw, ...e.map((x) => x.root));
  // Sueste: copa redonda y ala que baja por detrás.
  const crown = keep(0.06, swell(ball(0, 0.94, 0, 1.04, 0.95, 0.92), 0.12), (_x, y, z) => 1.34 - y + z * 0.34);
  const visor = keep(0.05, (x, y, z) => Math.abs(y - 1.36 - z * 0.3 + 0.12 * x * x) * 0.9 - 0.045, (x, _y, z) => Math.hypot(x / 1.02, (z + 0.12) / 1.2) - 1.12);
  head.add(solid(mesh(melt(0.08, crown, cut(0.03, visor, ball(0, 0.94, 0, 1.0, 0.92, 0.88))), [-1.35, 0.55, -1.65, 1.35, 2.2, 1.45], CELL, paint(coat, 0)), { rough: 0.35, coat: 0.55 }));
  const trunk = melt(0.28, ball(0, 0.98, 0, 0.74, 0.86, 0.62), limb([0, 1.4, 0], [0, 1.8, 0], 0.42));
  const body = group(furry(mesh(trunk, [-0.95, 0.02, -0.85, 0.95, 2.05, 0.9], CELL, paint(navy, 1, { in: ball(0, 0.85, 0.6, 0.55, 0.85, 0.5), color: white, soft: 0.05 }, { in: ball(0, 1.05, -0.35, 1.4, 0.75, 0.85), fur: 0, soft: 0.1 })), 0.05, 58));
  const flare: Field = (x, y, zz) => swell(trunk, 0.085 + Math.max(0, 0.95 - y) * 0.2)(x, y, zz);
  const open: Field = (x, y, zz) => Math.max(Math.abs(x) - 0.02 - Math.max(0, 1.0 - y) * 0.42, -zz);
  const slicker = cut(0.05, keep(0.05, flare, slab(1, 0.42, 1.66)), open);
  body.add(solid(mesh(slicker, [-1.1, 0.35, -1.0, 1.1, 1.85, 1.05], 0.034, paint(coat, 0)), { rough: 0.35, coat: 0.55 }));
  body.add(solid(mesh(ring(1.62, 0.5, 0.12, 0.02, 0.9), [-0.75, 1.4, -0.7, 0.75, 1.85, 0.75], CELL, paint("#f0b400", 0)), { rough: 0.4, coat: 0.5 }));
  for (const y of [1.4, 1.14]) body.add(at(solid(new SphereGeometry(0.07, 18, 14), { color: "#7a4a25", rough: 0.4 }), 0.14, y, front(slicker, 0.14, y) + 0.02));
  for (const s of [-1, 1]) {
    const foot = melt(0.08, ball(s * 0.36, 0.12, 0.2, 0.26, 0.11, 0.3), ...[-0.13, 0, 0.13].map((d) => ball(s * 0.36 + d, 0.09, 0.45, 0.09, 0.08, 0.15)), limb([s * 0.34, 0.12, 0.05], [s * 0.32, 0.4, 0], 0.11));
    body.add(solid(mesh(foot, [-0.8, -0.05, -0.3, 0.8, 0.6, 0.75], 0.03, paint(beak, 0)), { rough: 0.5, coat: 0.2 }));
  }
  const arms = ([-1, 1] as const).map((s) => {
    const wing = melt(0.12, limb([0, 0, 0], [s * 0.32, -0.6, 0.06], 0.21, 0.19), ball(s * 0.38, -0.8, 0.08, 0.16, 0.24, 0.11, s * 0.35));
    const sleeve = keep(0.04, swell(wing, 0.06), (_x, y) => -0.52 - y);
    return at(group(furry(mesh(wing, [-0.75, -1.2, -0.4, 0.75, 0.35, 0.45], CELL, paint(navy, 1)), 0.05, 58),
      solid(mesh(sleeve, [-0.8, -0.75, -0.45, 0.8, 0.42, 0.5], CELL, paint(coat, 0)), { rough: 0.35, coat: 0.55 })), s * 0.6, 1.42, 0.04);
  }) as Object3D[] as [Object3D, Object3D];
  return {
    body, head, arms, eyes: e,
    mouth: (open) => { jaw.rotation.x = open * 0.62; top.rotation.x = -open * 0.12; },
    react: (l) => { head.scale.y = 1 + l * 0.015; },
  };
}

export const BUILD: Record<Character, () => Rig> = { dino, robot, fox, panda, penguin };
