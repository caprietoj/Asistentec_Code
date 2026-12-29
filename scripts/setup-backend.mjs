// Prepara el entorno de Python del backend dentro de .venv y comprueba que todo compila.
// Funciona aunque el sistema no tenga instalado python3-venv/ensurepip.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const venv = join(root, ".venv");
const python = join(venv, "bin", "python");
const stamp = join(venv, ".requirements.sha256");
const requirements = join(root, "requirements.txt");

function run(command, args, options = {}) {
  const result = spawnSync(command, args, { cwd: root, stdio: "inherit", ...options });
  if (result.error || result.status !== 0) {
    console.error(`Falló: ${command} ${args.join(" ")}`);
    process.exit(1);
  }
}

const ok = (args) => spawnSync(python, args, { cwd: root, stdio: "ignore" }).status === 0;

async function bootstrapPip() {
  const meta = await (await fetch("https://pypi.org/pypi/pip/json")).json();
  const wheel = meta.urls.find((u) => u.packagetype === "bdist_wheel");
  const data = Buffer.from(await (await fetch(wheel.url)).arrayBuffer());
  if (createHash("sha256").update(data).digest("hex") !== wheel.digests.sha256) {
    throw new Error("La descarga de pip no coincide con su huella publicada");
  }
  const folder = join(venv, "bootstrap");
  mkdirSync(folder, { recursive: true });
  const file = join(folder, wheel.filename);
  writeFileSync(file, data);
  run(python, [join(file, "pip"), "install", "-q", "--no-index", file]);
}

const wanted = createHash("sha256").update(readFileSync(requirements)).digest("hex");
const installed = existsSync(stamp) ? readFileSync(stamp, "utf8") : "";

if (wanted !== installed || !existsSync(python)) {
  if (!existsSync(python)) run("python3", ["-m", "venv", "--without-pip", venv]);
  if (!ok(["-m", "pip", "--version"])) await bootstrapPip();
  run(python, ["-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", requirements]);
  writeFileSync(stamp, wanted);
}

run(python, ["-m", "compileall", "-q", "backend"]);
console.log("Backend listo");
