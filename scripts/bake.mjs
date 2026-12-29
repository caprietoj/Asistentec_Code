// Deja modelados a los personajes en src/cast/baked. Si su receta no ha cambiado, no hace nada.
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { build } from "vite";

const root = join(import.meta.dirname, "..");
const out = join(root, "src/cast/baked"), stamp = join(out, "receta.txt");
const sum = createHash("sha256");
for (const f of ["cast.ts", "sculpt.ts", "parts.ts", "bake.ts"]) sum.update(readFileSync(join(root, "src/cast", f), "utf8").replaceAll("\r", ""));
const now = sum.digest("hex");
if (existsSync(stamp) && readFileSync(stamp, "utf8").trim() === now) process.exit(0);

// Las caras y los ojos se pintan en un lienzo que aquí no existe: para modelar da igual.
const nothing = new Proxy({}, { get: () => () => ({ addColorStop() {} }), set: () => true });
globalThis.document = { createElement: () => ({ getContext: () => nothing }) };
const work = join(root, "build/bake");
await build({ root, configFile: false, logLevel: "error", build: { ssr: join(root, "src/cast/bake.ts"), outDir: work, emptyOutDir: true, rollupOptions: { output: { entryFileNames: "bake.mjs" } } }, ssr: { noExternal: true } });
const { bake } = await import(pathToFileURL(join(work, "bake.mjs")));
mkdirSync(out, { recursive: true });
for (const [name, data] of Object.entries(bake())) {
  writeFileSync(join(out, name), data);
  console.log(name, Math.round(data.length / 1024), "KB");
}
writeFileSync(stamp, now + "\n");
rmSync(work, { recursive: true });
