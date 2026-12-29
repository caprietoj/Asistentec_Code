// Modela a todos los personajes y devuelve sus archivos. Solo se usa al preparar la app (scripts/bake.mjs).
import type { BufferGeometry } from "three";
import { BUILD } from "./cast";
import { recording } from "./sculpt";

const LIGHT = 1.45; // el teléfono: la mitad de puntos, con las mismas normales exactas

export function bake(): Record<string, Uint8Array> {
  const out: Record<string, Uint8Array> = {};
  for (const [who, build] of Object.entries(BUILD)) {
    out[`${who}.bin`] = pack(recording(1, build));
    out[`${who}-ligero.bin`] = pack(recording(LIGHT, build));
  }
  return out;
}

function pack(all: BufferGeometry[]): Uint8Array {
  const total = all.reduce((sum, g) => sum + 32 + ((g.attributes.position.count * 16 + g.index!.count * 2 + 3) & ~3), 4);
  const data = new ArrayBuffer(total), view = new DataView(data);
  view.setUint32(0, all.length, true);
  let at = 4;
  for (const g of all) {
    const { position: p, color, normal, fur } = g.attributes, n = p.count, m = g.index!.count;
    if (n > 65535) throw new Error("Una pieza tiene demasiados puntos");
    g.computeBoundingBox();
    const low = g.boundingBox!.min.toArray(), high = g.boundingBox!.max.toArray(), size = high.map((v, i) => v - low[i] || 1);
    view.setUint32(at, n, true);
    view.setUint32(at + 4, m, true);
    low.forEach((v, i) => view.setFloat32(at + 8 + i * 4, v, true));
    size.forEach((v, i) => view.setFloat32(at + 20 + i * 4, v, true));
    at += 32;
    new Uint16Array(data, at, n * 3).set(Array.from(p.array, (v, i) => Math.round(((v - low[i % 3]) / size[i % 3]) * 65535)));
    at += n * 6;
    new Uint16Array(data, at, n * 3).set(Array.from(color.array, (v) => Math.round(Math.min(1, Math.max(0, v)) * 65535)));
    at += n * 6;
    new Uint16Array(data, at, m).set(g.index!.array);
    at += m * 2;
    new Int8Array(data, at, n * 3).set(Array.from(normal.array, (v) => Math.round(v * 127)));
    at += n * 3;
    new Uint8Array(data, at, n).set(Array.from(fur.array, (v) => Math.round(v * 255)));
    at = (at + n + 3) & ~3;
  }
  return new Uint8Array(data);
}
