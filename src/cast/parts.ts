// Piezas comunes a todos los personajes: pelo, ojos con párpados y boca que se abre pegada a la cara.
import {
  BufferAttribute, BufferGeometry, CanvasTexture, Color, DoubleSide, Group, InstancedBufferGeometry, Material, Mesh, MeshBasicMaterial,
  MeshPhysicalMaterial, MeshStandardMaterial, SphereGeometry, SRGBColorSpace, TorusGeometry,
} from "three";
import { clamp, front, mix, rgb, type Field } from "./sculpt";

/** Cuánto detalle se dibuja. En el teléfono, menos capas de pelo. */
export const detail = { layers: 18 };

/** Pelo corto de verdad: capas finas de la misma malla en las que solo sobreviven los mechones. */
export function furry(geometry: BufferGeometry, long: number, dense = 46): Mesh {
  const layers = detail.layers, g = new InstancedBufferGeometry();
  g.index = geometry.index;
  for (const [name, a] of Object.entries(geometry.attributes)) g.setAttribute(name, a);
  g.instanceCount = layers;
  const m = new MeshStandardMaterial({ vertexColors: true, roughness: 0.92 });
  m.onBeforeCompile = (s) => {
    s.uniforms.reachMax = { value: long };
    s.uniforms.dense = { value: dense };
    s.vertexShader = s.vertexShader
      .replace("#include <common>", "#include <common>\nattribute float fur; uniform float reachMax; varying float vLayer; varying vec3 vRest;")
      .replace("#include <begin_vertex>", `vec3 transformed = position;
        vLayer = float(gl_InstanceID) / ${layers - 1}.0; vRest = position;
        float reach = fur * reachMax;
        transformed += normal * reach * vLayer + vec3(0.0, -0.5, 0.0) * reach * vLayer * vLayer;`);
    s.fragmentShader = s.fragmentShader
      .replace("#include <common>", `#include <common>
        uniform float dense; varying float vLayer; varying vec3 vRest;
        float grain(vec3 p) { p = fract(p * vec3(0.1031, 0.1030, 0.0973)); p += dot(p, p.yxz + 33.33); return fract((p.x + p.y) * p.z); }`)
      .replace("#include <color_fragment>", `#include <color_fragment>
        vec3 q = vRest * dense; float hair = grain(floor(q)); vec3 off = fract(q) - 0.5;
        if (vLayer > 0.0 && (hair < vLayer * 0.92 || dot(off, off) > 0.42 * (1.0 - vLayer * 0.75))) discard;
        diffuseColor.rgb *= mix(0.62, 1.12, sqrt(vLayer)) * (0.93 + 0.14 * hair);`);
  };
  const out = new Mesh(g, m);
  out.frustumCulled = false;
  out.receiveShadow = true;
  // La sombra la da la malla lisa: con las capas costaría tantas veces más como capas.
  const caster = new Mesh(geometry, new MeshBasicMaterial({ colorWrite: false, depthWrite: false }));
  caster.castShadow = true;
  out.add(caster);
  return out;
}

export function solid(geometry: BufferGeometry, look: { rough?: number; coat?: number; metal?: number; sheen?: number; color?: string } = {}): Mesh {
  const m = new MeshPhysicalMaterial({
    vertexColors: !look.color, color: look.color ?? "#ffffff", roughness: look.rough ?? 0.6, metalness: look.metal ?? 0,
    clearcoat: look.coat ?? 0, clearcoatRoughness: 0.15, sheen: look.sheen ?? 0, sheenRoughness: 0.6, sheenColor: new Color("#ffffff"),
  });
  const out = new Mesh(geometry, m);
  out.castShadow = out.receiveShadow = true;
  return out;
}

function iris(color: string): CanvasTexture {
  const size = 256, canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const g = canvas.getContext("2d")!;
  g.fillStyle = "#fffdf8";
  g.fillRect(0, 0, size, size);
  const disc = (r: number, fill: string | CanvasGradient) => {
    g.fillStyle = fill;
    g.beginPath();
    g.arc(size / 2, size / 2, r * size, 0, 7);
    g.fill();
  };
  disc(0.345, "#1a0d08");
  const glow = g.createLinearGradient(0, size * 0.2, 0, size * 0.82);
  glow.addColorStop(0, "#1d0f09");
  glow.addColorStop(0.45, color);
  glow.addColorStop(1, `#${new Color(color).lerp(new Color("#ffd9a0"), 0.4).getHexString()}`);
  disc(0.32, glow);
  disc(0.2, "#0b0605");
  const t = new CanvasTexture(canvas);
  t.colorSpace = SRGBColorSpace;
  return t;
}

export interface Eye { root: Group; look(x: number, y: number): void; lid(shut: number): void }

/** Ojo brillante encajado en la cara, con párpado y pestaña. */
export function eye(face: Field, x: number, y: number, r: number, o: { iris: string; lid: string; tall?: number; out?: number; lash?: string }): Eye {
  const root = new Group();
  root.position.set(x, y, front(face, x, y) - r * (0.78 - (o.out ?? 0)));
  root.scale.set(1, o.tall ?? 1.14, 0.95);
  root.rotation.y = Math.sign(x) * 0.13;
  const g = new SphereGeometry(r, 40, 28);
  const p = g.attributes.position, uv = g.attributes.uv as BufferAttribute;
  for (let i = 0; i < p.count; i++) uv.setXY(i, p.getX(i) / r / 2 + 0.5, p.getY(i) / r / 2 + 0.5);
  const globe = new Mesh(g, new MeshPhysicalMaterial({ map: iris(o.iris), roughness: 0.12, clearcoat: 1, clearcoatRoughness: 0.03 }));
  root.add(globe);
  const sparks = new Group();
  root.add(sparks);
  for (const [dx, dy, s] of [[0.3, 0.36, 0.17], [-0.24, -0.26, 0.075]]) {
    const spark = new Mesh(new SphereGeometry(r * s, 14, 10), new MeshBasicMaterial({ color: "#ffffff" }));
    spark.position.set(dx * r, dy * r, Math.sqrt(1 - dx * dx - dy * dy) * r * 0.985);
    spark.scale.z = 0.3;
    sparks.add(spark);
  }
  const lid = new Group();
  const skin = new MeshStandardMaterial({ color: o.lid, roughness: 0.8, side: DoubleSide });
  lid.add(new Mesh(new SphereGeometry(r * 1.07, 32, 16, 0, Math.PI * 2, 0, Math.PI / 2), skin));
  const lash = new Mesh(new TorusGeometry(r * 1.075, r * 0.05, 8, 40), new MeshStandardMaterial({ color: o.lash ?? "#20110d", roughness: 0.6 }));
  lash.rotation.x = Math.PI / 2;
  lid.add(lash);
  root.add(lid);
  return {
    root,
    look: (a, b) => globe.rotation.set(-b * 0.32, a * 0.36, 0),
    lid: (shut) => { lid.rotation.x = -1.02 + shut * 1.42; sparks.visible = shut < 0.55; },
  };
}

export interface Mouth { root: Group; open(amount: number): void }

/** Boca pegada a la cara: una línea de sonrisa que se abre, con lengua y dientes. */
export function mouth(face: Field, o: { y: number; wide: number; smile: number; deep: number; line?: string; teeth?: boolean; lift?: number }): Mouth {
  const COLS = 28, ROWS = 12, N = 36, lift = o.lift ?? 0.012;
  const top = o.y + o.smile + 0.06, low = o.y - o.deep - 0.08, w = o.wide * 1.1;
  const heights = new Float32Array((N + 1) ** 2);
  for (let j = 0; j <= N; j++) for (let i = 0; i <= N; i++) heights[j * (N + 1) + i] = front(face, -w + (2 * w * i) / N, low + ((top - low) * j) / N);
  const height = (x: number, y: number) => {
    const u = clamp((x + w) / (2 * w)) * N, v = clamp((y - low) / (top - low)) * N;
    const i = Math.min(N - 1, u | 0), j = Math.min(N - 1, v | 0), a = u - i, b = v - j, k = j * (N + 1) + i;
    return (heights[k] * (1 - a) + heights[k + 1] * a) * (1 - b) + (heights[k + N + 1] * (1 - a) + heights[k + N + 2] * a) * b;
  };
  const sheet = (rows: number, material: Material, tint?: (u: number, v: number) => [number, number, number]) => {
    const g = new BufferGeometry();
    const pos = new BufferAttribute(new Float32Array((COLS + 1) * (rows + 1) * 3), 3);
    const index: number[] = [], colors: number[] = [];
    for (let r = 0; r <= rows; r++) for (let c = 0; c <= COLS; c++) {
      if (tint) colors.push(...tint((c / COLS) * 2 - 1, r / rows));
      if (r < rows && c < COLS) {
        const k = r * (COLS + 1) + c;
        index.push(k, k + COLS + 1, k + 1, k + 1, k + COLS + 1, k + COLS + 2);
      }
    }
    g.setAttribute("position", pos);
    if (tint) g.setAttribute("color", new BufferAttribute(new Float32Array(colors), 3));
    g.setIndex(index);
    const m = new Mesh(g, material);
    m.frustumCulled = false;
    return { m, pos, rows };
  };
  const dark = rgb("#3d0d14"), pink = rgb("#f0707a"), white = rgb("#fffaf0");
  const inside = sheet(ROWS, new MeshBasicMaterial({ vertexColors: true, side: DoubleSide }), (u, v) => {
    if (o.teeth !== false && v < 0.2 && Math.abs(u) < 0.72) return white;
    const t = clamp((0.62 - Math.hypot(u * 0.8, (v - 1.1) * 1.05)) / 0.1);
    return mix(dark, pink, t);
  });
  const lip = sheet(2, new MeshStandardMaterial({ color: o.line ?? "#3a1512", roughness: 0.7, side: DoubleSide }));
  const root = new Group();
  root.add(inside.m, lip.m);
  const curve = (u: number) => o.y + o.smile * u * u;
  const place = (s: ReturnType<typeof sheet>, fn: (u: number, v: number) => [number, number], up: number) => {
    for (let r = 0, i = 0; r <= s.rows; r++) for (let c = 0; c <= COLS; c++, i++) {
      const [x, y] = fn((c / COLS) * 2 - 1, r / s.rows);
      s.pos.setXYZ(i, x, y, height(x, y) + up);
    }
    s.pos.needsUpdate = true;
  };
  let last = -1;
  return {
    root,
    open(amount) {
      if (Math.abs(amount - last) < 0.004) return;
      last = amount;
      const wide = o.wide * (1 - amount * 0.1);
      const drop = (u: number) => amount * (o.deep + o.smile * 0.5) * Math.sqrt(Math.max(0, 1 - u * u)) ** 0.9;
      inside.m.visible = amount > 0.03;
      if (inside.m.visible) place(inside, (u, v) => [u * wide, curve(u) - drop(u) * v], lift);
      place(lip, (u, v) => [u * wide, curve(u) + (0.5 - v) * 0.036 * (1 - Math.abs(u) ** 6 * 0.7)], lift + 0.006);
      lip.m.geometry.computeVertexNormals();
    },
  };
}
