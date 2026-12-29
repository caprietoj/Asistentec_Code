// Prepara el motor que viaja dentro del instalador: un Python propio con sus bibliotecas. node scripts/runtime.mjs linux|windows
// El de Windows también se puede preparar desde Linux: solo se descomprimen piezas ya compiladas.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const cache = join(root, "build", "cache");
const RELEASE = "20261215";
const PYTHON = {
  linux: ["x86_64-unknown-linux-gnu", "af8720bd1e0d71d84f3da6cbf0d8ac93fc1bc381e868f173c880a3f134bd0b19"],
  windows: ["x86_64-pc-windows-msvc", "2f672c11688b2da2978d8cdad544ae6b8260e015a913f0890b57855da0d7a69d"],
};
const os = process.argv[2];
if (!PYTHON[os]) throw new Error("Indica linux o windows");

function run(command, args, options = {}) {
  const r = spawnSync(command, args, { cwd: root, stdio: "inherit", ...options });
  if (r.error || r.status !== 0) {
    console.error(`Falló: ${command} ${args.slice(0, 6).join(" ")}`);
    process.exit(1);
  }
}

async function download([triple, sha]) {
  const name = `cpython-3.14.11+${RELEASE}-${triple}-install_only_stripped.tar.gz`;
  const file = join(cache, name);
  mkdirSync(cache, { recursive: true });
  if (!existsSync(file)) {
    const r = await fetch(`https://github.com/astral-sh/python-build-standalone/releases/download/${RELEASE}/${encodeURIComponent(name)}`);
    if (!r.ok) throw new Error(`No se pudo descargar ${name}`);
    writeFileSync(file, Buffer.from(await r.arrayBuffer()));
  }
  if (createHash("sha256").update(readFileSync(file)).digest("hex") !== sha) {
    rmSync(file);
    throw new Error(`${name} no coincide con su huella`);
  }
  return file;
}

async function unpack(which, target) {
  const temporary = `${target}.tmp`;
  rmSync(temporary, { recursive: true, force: true });
  mkdirSync(temporary, { recursive: true });
  run("tar", ["-xzf", await download(PYTHON[which]), "-C", temporary]);
  rmSync(target, { recursive: true, force: true });
  renameSync(join(temporary, "python"), target);
  rmSync(temporary, { recursive: true, force: true });
}

const target = join(root, "build", "runtime", os);
const lib = os === "windows" ? join(target, "Lib") : join(target, "lib", "python3.14");
const site = join(lib, "site-packages");
const stamp = join(target, ".ready");
const wanted = createHash("sha256").update(JSON.stringify(PYTHON[os])).update(readFileSync(join(root, "requirements", "common.txt")))
  .update(readFileSync(join(root, "requirements", `${os}.txt`))).update(readFileSync(fileURLToPath(import.meta.url))).digest("hex");

if (!existsSync(stamp) || readFileSync(stamp, "utf8") !== wanted) {
  // Quien instala es siempre un Python que funcione en este ordenador.
  const builder = join(root, "build", "runtime", "builder");
  const python = process.platform === "win32" ? join(builder, "python.exe") : join(builder, "bin", "python3");
  if (!existsSync(python)) await unpack(process.platform === "win32" ? "windows" : "linux", builder);
  await unpack(os, target);
  rmSync(site, { recursive: true, force: true });
  const platform = os === "windows" ? ["win_amd64"] : ["manylinux_2_28_x86_64", "manylinux_2_27_x86_64", "manylinux_2_17_x86_64", "manylinux2014_x86_64"];
  run(python, ["-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-deps", "--no-compile", "--only-binary=:all:", "--python-version", "3.14",
    "--implementation", "cp", ...platform.flatMap((p) => ["--platform", p]), "--target", site,
    "-r", join("requirements", "common.txt"), "-r", join("requirements", `${os}.txt`)]);
  // Whisper importa PyAV (100 MB de códecs) para abrir archivos de sonido. Asistentec le da ya las muestras, así que no hace falta.
  mkdirSync(join(site, "av"), { recursive: true });
  writeFileSync(join(site, "av", "__init__.py"), '"""Hueco: esta app nunca abre archivos de sonido con PyAV."""\n');
  for (const extra of ["test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3"]) rmSync(join(lib, extra), { recursive: true, force: true });
  for (const extra of os === "windows" ? ["tcl", "include", "libs", "Scripts"] : ["include", "share", ...readdirSync(join(target, "lib")).filter((f) => /^(tcl|tk|itcl|thread|libtcl|libtk)/.test(f)).map((f) => `lib/${f}`)]) {
    rmSync(join(target, extra), { recursive: true, force: true });
  }
  rmSync(join(site, "bin"), { recursive: true, force: true });
  // Precompilar acelera el primer arranque y evita escribir donde está instalada la app.
  run(python, ["-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", "-s", target, lib], { stdio: ["ignore", "ignore", "ignore"] });
  writeFileSync(stamp, wanted);
}

// El código del motor, limpio.
const engine = join(root, "build", "engine");
rmSync(engine, { recursive: true, force: true });
cpSync(join(root, "backend"), join(engine, "backend"), { recursive: true, filter: (f) => !f.includes("__pycache__") });
console.log(`Motor para ${os} listo`);
