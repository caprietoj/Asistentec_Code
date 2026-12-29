// Las piezas de cada personaje viajan ya modeladas: calcularlas al abrir dejaría un teléfono congelado varios segundos.
import { BufferAttribute, BufferGeometry } from "three";
import type { Character } from "../api";

const FILES = import.meta.glob<string>("./baked/*.bin", { query: "?url", import: "default", eager: true });

/** Las piezas del personaje, en el orden en que su receta las pide. Vacío si no se pudieron leer: entonces se modelan aquí. */
export async function shelf(who: Character, light: boolean): Promise<BufferGeometry[]> {
  const url = FILES[`./baked/${who}${light ? "-ligero" : ""}.bin`];
  if (!url) return [];
  try {
    return unpack(await read(url));
  } catch {
    return [];
  }
}

/** El programa de escritorio abre sus páginas desde archivos, y ahí fetch no llega. */
function read(url: string): Promise<ArrayBuffer> {
  return new Promise((done, fail) => {
    const r = new XMLHttpRequest();
    r.open("GET", url);
    r.responseType = "arraybuffer";
    r.onloadend = () => (r.response?.byteLength ? done(r.response) : fail(new Error("sin leer")));
    setTimeout(() => fail(new Error("sin respuesta")), 4000); // un archivo bloqueado puede no avisar nunca
    r.send();
  });
}

/** Por pieza: puntos, índices, esquina y tamaño; luego posición, color, índices, normal y pelo. */
export function unpack(data: ArrayBuffer): BufferGeometry[] {
  const view = new DataView(data), out: BufferGeometry[] = [];
  let at = 4;
  for (let left = view.getUint32(0, true); left > 0; left--) {
    const n = view.getUint32(at, true), m = view.getUint32(at + 4, true);
    const low = [0, 1, 2].map((i) => view.getFloat32(at + 8 + i * 4, true)), size = [0, 1, 2].map((i) => view.getFloat32(at + 20 + i * 4, true));
    at += 32;
    const packed = new Uint16Array(data, at, n * 3), place = new Float32Array(n * 3);
    for (let i = 0; i < n * 3; i++) place[i] = low[i % 3] + (packed[i] / 65535) * size[i % 3];
    at += n * 6;
    const color = new Uint16Array(data, at, n * 3);
    at += n * 6;
    const index = new Uint16Array(data, at, m);
    at += m * 2;
    const normal = new Int8Array(data, at, n * 3);
    at += n * 3;
    const fur = new Uint8Array(data, at, n);
    at += n;
    at = (at + 3) & ~3;
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(place, 3));
    g.setAttribute("color", new BufferAttribute(color, 3, true));
    g.setAttribute("normal", new BufferAttribute(normal, 3, true));
    g.setAttribute("fur", new BufferAttribute(fur, 1, true));
    g.setIndex(new BufferAttribute(index, 1));
    out.push(g);
  }
  return out;
}
