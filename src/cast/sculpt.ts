// Modelado: cada pieza es una función de distancia que se funde con las demás y se convierte en malla al abrir la app.
import { BufferAttribute, BufferGeometry, Color } from "three";

export type Field = (x: number, y: number, z: number) => number;
export type Rgb = [number, number, number];
/** Color y largo del pelo (0 a 1) en un punto de la superficie. */
export type Paint = (x: number, y: number, z: number) => { color: Rgb; fur: number };
type Box = [number, number, number, number, number, number]; // mínimos y máximos

export const rgb = (hex: string): Rgb => new Color(hex).toArray() as Rgb;
export const mix = (a: Rgb, b: Rgb, t: number): Rgb => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
export const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));

/** Elipsoide, con giro opcional sobre el eje que mira a cámara. */
export function ball(cx: number, cy: number, cz: number, rx: number, ry = rx, rz = rx, turn = 0): Field {
  const c = Math.cos(turn), s = Math.sin(turn);
  return (x, y, z) => {
    const px = x - cx, py = y - cy, pz = z - cz;
    const qx = (px * c + py * s) / rx, qy = (py * c - px * s) / ry, qz = pz / rz;
    const k = Math.hypot(qx, qy, qz);
    return k < 1e-6 ? -Math.min(rx, ry, rz) : (k * (k - 1)) / Math.hypot(qx / rx, qy / ry, qz / rz);
  };
}

/** Tubo de grosor variable entre dos puntos. */
export function limb(a: Rgb, b: Rgb, ra: number, rb = ra): Field {
  const d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
  const len = d[0] ** 2 + d[1] ** 2 + d[2] ** 2;
  return (x, y, z) => {
    const p = [x - a[0], y - a[1], z - a[2]];
    const t = clamp((p[0] * d[0] + p[1] * d[1] + p[2] * d[2]) / len);
    return Math.hypot(p[0] - d[0] * t, p[1] - d[1] * t, p[2] - d[2] * t) - ra - (rb - ra) * t;
  };
}

/** Caja de cantos redondeados. */
export const block = (cx: number, cy: number, cz: number, hx: number, hy: number, hz: number, r: number): Field => (x, y, z) => {
  const a = Math.abs(x - cx) - hx + r, b = Math.abs(y - cy) - hy + r, c = Math.abs(z - cz) - hz + r;
  return Math.hypot(Math.max(a, 0), Math.max(b, 0), Math.max(c, 0)) + Math.min(Math.max(a, b, c), 0) - r;
};

/** Aro tumbado. */
export const ring = (cy: number, radius: number, thick: number, cz = 0, depth = 1): Field => (x, y, z) =>
  Math.hypot(Math.hypot(x, (z - cz) / depth) - radius, y - cy) - thick;

const blend = (a: number, b: number, k: number) => {
  const h = Math.max(k - Math.abs(a - b), 0) / k;
  return Math.min(a, b) - h * h * k * 0.25;
};
/** Une piezas como si fueran de arcilla. */
export const melt = (k: number, ...fields: Field[]): Field => (x, y, z) => {
  let d = fields[0](x, y, z);
  for (let i = 1; i < fields.length; i++) d = blend(d, fields[i](x, y, z), k);
  return d;
};
/** Deja solo lo que está dentro de las dos piezas. */
export const keep = (k: number, a: Field, b: Field): Field => (x, y, z) => -blend(-a(x, y, z), -b(x, y, z), k);
export const cut = (k: number, a: Field, b: Field): Field => (x, y, z) => -blend(-a(x, y, z), b(x, y, z), k);
/** Hincha o encoge una pieza: así se hace la ropa a partir del cuerpo. */
export const swell = (a: Field, by: number): Field => (x, y, z) => a(x, y, z) - by;
export const both = <T,>(f: (side: 1 | -1) => T): T[] => [f(1), f(-1)];

/** Pinta manchas de color sobre un tono base. Cada mancha es otra pieza: lo que cae dentro toma su color. */
export function paint(base: string, fur: number, ...patches: { in: Field; color?: string; fur?: number; soft?: number }[]): Paint {
  const ready = patches.map((p) => ({ ...p, rgb: p.color ? rgb(p.color) : null, soft: p.soft ?? 0.05 }));
  const ground = rgb(base);
  return (x, y, z) => {
    let color = ground, long = fur;
    for (const p of ready) {
      const t = clamp(0.5 - p.in(x, y, z) / p.soft / 2);
      const w = t * t * (3 - 2 * t);
      if (p.rgb) color = mix(color, p.rgb, w);
      if (p.fur !== undefined) long += (p.fur - long) * w;
    }
    return { color, fur: long };
  };
}

/** Altura de la superficie vista de frente. */
export function front(field: Field, x: number, y: number, from = 2.4): number {
  let z = from;
  for (let i = 0; i < 90; i++) {
    const d = field(x, y, z);
    if (d < 0.0015) break;
    z -= d * 0.8;
    if (z < -2) return -2;
  }
  return z;
}

let ready: BufferGeometry[] = [];
let watch: ((g: BufferGeometry) => void) | null = null;
let coarse = 1;
/** Lo que se construya dentro usa estas piezas ya modeladas, en el mismo orden en que las pide la receta. */
export function using<T>(pieces: BufferGeometry[], build: () => T): T {
  ready = [...pieces];
  try {
    return build();
  } finally {
    ready = [];
  }
}
/** Apunta cada pieza según se modela, para guardarlas al preparar la app. Con more, usa menos puntos. */
export function recording(more: number, build: () => void): BufferGeometry[] {
  const all: BufferGeometry[] = [];
  watch = (g) => all.push(g);
  coarse = more;
  try {
    build();
  } finally {
    watch = null;
    coarse = 1;
  }
  return all;
}

export function mesh(field: Field, box: Box, cell: number, tint: Paint): BufferGeometry {
  const made = ready.shift() ?? sculpt(field, box, cell * coarse, tint);
  watch?.(made);
  return made;
}

/** Convierte una pieza en malla (redes de superficie) y ajusta cada punto a la forma exacta. */
function sculpt(field: Field, box: Box, cell: number, tint: Paint): BufferGeometry {
  const [x0, y0, z0] = box;
  const nx = Math.ceil((box[3] - x0) / cell) + 1, ny = Math.ceil((box[4] - y0) / cell) + 1, nz = Math.ceil((box[5] - z0) / cell) + 1;
  const at = (i: number, j: number, k: number) => i + nx * (j + ny * k);
  const grid = new Float32Array(nx * ny * nz).fill(1);
  const STEP = 6, reach = cell * STEP * 1.75;
  for (let k = 0; k < nz; k += STEP) for (let j = 0; j < ny; j += STEP) for (let i = 0; i < nx; i += STEP) {
    const half = (STEP / 2) * cell;
    const d = field(x0 + i * cell + half, y0 + j * cell + half, z0 + k * cell + half);
    const far = Math.abs(d) > reach; // bloque entero fuera o dentro: no hace falta mirar punto a punto
    for (let c = k; c < Math.min(nz, k + STEP); c++) for (let b = j; b < Math.min(ny, j + STEP); b++) for (let a = i; a < Math.min(nx, i + STEP); a++)
      grid[at(a, b, c)] = far ? d : field(x0 + a * cell, y0 + b * cell, z0 + c * cell);
  }

  const vertex = new Int32Array(grid.length).fill(-1);
  const points: number[] = [], normals: number[] = [], colors: number[] = [], furs: number[] = [], index: number[] = [];
  const e = cell * 0.4;
  for (let k = 0; k < nz - 1; k++) for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    let sx = 0, sy = 0, sz = 0, n = 0, inside = 0;
    for (let c = 0; c < 8; c++) if (grid[at(i + (c & 1), j + ((c >> 1) & 1), k + (c >> 2))] < 0) inside++;
    if (inside === 0 || inside === 8) continue;
    for (let c = 0; c < 8; c++) for (let axis = 0; axis < 3; axis++) {
      if (c & (1 << axis)) continue;
      const o = c | (1 << axis);
      const a = grid[at(i + (c & 1), j + ((c >> 1) & 1), k + (c >> 2))], b = grid[at(i + (o & 1), j + ((o >> 1) & 1), k + (o >> 2))];
      if (a < 0 === b < 0) continue;
      const t = a / (a - b);
      sx += (c & 1) + (axis === 0 ? t : 0);
      sy += ((c >> 1) & 1) + (axis === 1 ? t : 0);
      sz += (c >> 2) + (axis === 2 ? t : 0);
      n++;
    }
    let x = x0 + (i + sx / n) * cell, y = y0 + (j + sy / n) * cell, z = z0 + (k + sz / n) * cell;
    let gx = 0, gy = 1, gz = 0;
    for (let pass = 0; pass < 2; pass++) {
      gx = field(x + e, y, z) - field(x - e, y, z);
      gy = field(x, y + e, z) - field(x, y - e, z);
      gz = field(x, y, z + e) - field(x, y, z - e);
      const len = Math.hypot(gx, gy, gz) || 1;
      gx /= len; gy /= len; gz /= len;
      if (pass) break;
      const d = clamp(field(x, y, z), -cell / 2, cell / 2);
      x -= gx * d; y -= gy * d; z -= gz * d;
    }
    vertex[at(i, j, k)] = points.length / 3;
    points.push(x, y, z);
    normals.push(gx, gy, gz);
    const p = tint(x, y, z);
    colors.push(...p.color);
    furs.push(p.fur);
  }
  const quad = (a: number, b: number, c: number, d: number, flip: boolean) => flip ? index.push(a, c, b, a, d, c) : index.push(a, b, c, a, c, d);
  for (let k = 1; k < nz - 1; k++) for (let j = 1; j < ny - 1; j++) for (let i = 1; i < nx - 1; i++) {
    const here = grid[at(i, j, k)] < 0;
    if (here !== grid[at(i + 1, j, k)] < 0) quad(vertex[at(i, j - 1, k - 1)], vertex[at(i, j, k - 1)], vertex[at(i, j, k)], vertex[at(i, j - 1, k)], !here);
    if (here !== grid[at(i, j + 1, k)] < 0) quad(vertex[at(i - 1, j, k - 1)], vertex[at(i - 1, j, k)], vertex[at(i, j, k)], vertex[at(i, j, k - 1)], !here);
    if (here !== grid[at(i, j, k + 1)] < 0) quad(vertex[at(i - 1, j - 1, k)], vertex[at(i, j - 1, k)], vertex[at(i, j, k)], vertex[at(i - 1, j, k)], !here);
  }
  const g = new BufferGeometry();
  g.setAttribute("position", new BufferAttribute(new Float32Array(points), 3));
  g.setAttribute("normal", new BufferAttribute(new Float32Array(normals), 3));
  g.setAttribute("color", new BufferAttribute(new Float32Array(colors), 3));
  g.setAttribute("fur", new BufferAttribute(new Float32Array(furs), 1));
  g.setIndex(index);
  return g;
}
