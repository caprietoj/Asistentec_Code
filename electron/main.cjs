// Proceso principal: arranca el backend de Python, abre la ventana y se ocupa de lo que solo puede hacer el escritorio.
const { app, BrowserWindow, Menu, Notification, Tray, desktopCapturer, dialog, globalShortcut, ipcMain, powerSaveBlocker, screen, session, shell } = require("electron");
const { spawn } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } = require("node:fs");
const { homedir } = require("node:os");
const { dirname, join, resolve } = require("node:path");
const { createInterface } = require("node:readline");

const root = join(__dirname, "..");
const windows = process.platform === "win32";
// Instalada, el motor va junto a la app con su propio Python; en desarrollo usa el de .venv.
const engine = app.isPackaged ? process.resourcesPath : root;
const python = join(engine, app.isPackaged ? "runtime" : ".venv", ...(windows ? (app.isPackaged ? ["python.exe"] : ["Scripts", "python.exe"]) : ["bin", app.isPackaged ? "python3" : "python"]));
const shotFlag = process.argv.findIndex((a) => a === "--screenshot" || a.startsWith("--screenshot="));
const shot = shotFlag < 0 ? null : resolve(process.argv[shotFlag].split("=")[1] || process.argv[shotFlag + 1] || "screenshot.png");

// Abierta por el sistema al encender el ordenador: se queda en la bandeja, sin enseñar la ventana.
const HIDDEN = "--al-encender";
const quiet = (args) => args.includes(HIDDEN);

let win = null;
let panel = null; // la ventanita con el botón de parar, mientras maneja la pantalla
let tray = null;
let quitting = false;
let backend = null;
let settings = {};
const token = randomBytes(32).toString("hex");

// --- El icono y el nombre son siempre los elegidos ---

function firstLook() {
  // Se leen antes de abrir la ventana para que no aparezcan ni un instante otros.
  const look = { character: "robot", assistant_name: "Asistentec" };
  try {
    const { DatabaseSync } = require("node:sqlite");
    const base = windows ? process.env.LOCALAPPDATA || join(homedir(), "AppData/Local") : process.env.XDG_DATA_HOME || join(homedir(), ".local/share");
    // Igual que en backend/config.py: quien ya tenía datos con el primer nombre del programa los conserva.
    const custom = process.env.ASISTENTEC_DATA_DIR;
    const file = (custom ? [join(custom, "marlo.db"), join(custom, "asistentec.db")] : [join(base, "asistentec", "asistentec.db"), join(base, "marlo", "marlo.db")]).find(existsSync);
    const db = new DatabaseSync(file, { readOnly: true });
    for (const row of db.prepare("SELECT key, value FROM settings WHERE key IN ('character', 'assistant_name')").all()) look[row.key] = JSON.parse(row.value);
    db.close();
  } catch {
    // la primera vez todavía no hay ajustes
  }
  return look;
}

let { character, assistant_name: name } = firstLook();
function picture(kind = "") {
  const file = join(__dirname, "icons", `${character}${kind}.png`);
  return existsSync(file) ? file : join(__dirname, "icons", `robot${kind}.png`);
}

function dress(next) {
  if (next.character && next.character !== character) {
    character = next.character;
    win?.setIcon(picture());
    tray?.setImage(picture("-tray"));
  }
  if (next.assistant_name && next.assistant_name !== name) {
    name = next.assistant_name;
    win?.setTitle(name);
    tray?.setToolTip(name);
  }
}

// --- Backend ---

function startBackend() {
  return new Promise((done, fail) => {
    if (!existsSync(python)) return fail(new Error("Falta preparar el motor interno. Vuelve a construir la app."));
    backend = spawn(python, ["-X", "utf8", "-W", "ignore", "-m", "backend"], {
      cwd: engine,
      windowsHide: true,
      env: { ...process.env, ASISTENTEC_TOKEN: token, PYTHONUNBUFFERED: "1", ...(app.isPackaged ? { ASISTENTEC_PUBLIC: "1", PYTHONDONTWRITEBYTECODE: "1", PYTHONNOUSERSITE: "1" } : {}) },
      stdio: ["pipe", "pipe", "inherit"],
    });
    const timer = setTimeout(() => fail(new Error("El motor interno tardó demasiado en arrancar.")), 30000);
    const lines = createInterface({ input: backend.stdout });
    lines.once("line", (line) => {
      lines.on("line", told);
      clearTimeout(timer);
      try {
        done({ port: JSON.parse(line).port, token });
      } catch {
        fail(new Error("El motor interno no arrancó bien."));
      }
    });
    backend.once("error", () => fail(new Error("No se pudo abrir el motor interno.")));
    backend.once("exit", () => {
      clearTimeout(timer);
      fail(new Error("El motor interno se cerró al arrancar."));
      if (!quitting) win?.webContents.send("backend-down");
    });
  });
}

// Lo que el motor cuenta por su cuenta: pasa algo que ha pedido un teléfono unido.
function told(line) {
  let what;
  try {
    what = JSON.parse(line);
  } catch {
    return console.log(line);
  }
  stayAwake();
  if (what.event === "awake") return;
  if (what.event === "rest") {
    clearInterval(resting);
    resting = setInterval(stillResting, 20000);
    return;
  }
  if (what.event === "control") openPanel().catch((e) => console.error(e));
  if (what.event === "joined") notify("Teléfono unido", `${what.name} ya puede dar órdenes a este ordenador.`);
  if (what.event) win?.webContents.send("changed");
}

// Un ordenador despertado por la red se vuelve a dormir enseguida, porque nadie toca el teclado. Con esto espera un rato.
const AWAKE = 10 * 60 * 1000;
let blocker = null;
let sleepy = 0;
function stayAwake() {
  if (blocker === null) blocker = powerSaveBlocker.start("prevent-app-suspension");
  clearTimeout(sleepy);
  sleepy = setTimeout(() => {
    if (panel) return stayAwake();
    powerSaveBlocker.stop(blocker);
    blocker = null;
  }, AWAKE);
}

// Descansando: la sesión está bloqueada y la pantalla apagada, pero el ordenador no se duerme hasta que alguien la abre.
let resting = null;
async function stillResting() {
  const now = await call("/power").catch(() => null);
  if (now?.locked) return stayAwake();
  if (!now) return;
  clearInterval(resting);
  resting = null;
}

const ready = startBackend();
ready.catch(() => {});

async function call(path, method = "GET") {
  const { port } = await ready;
  // El puerto se anuncia justo antes de aceptar conexiones: se reintenta un momento.
  for (let i = 0; ; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${port}${path}`, { method, headers: { Authorization: `Bearer ${token}` } });
      return await r.json();
    } catch (e) {
      if (i >= 40) throw e;
      await new Promise((r) => setTimeout(r, 150));
    }
  }
}

// --- Ventana ---

function show() {
  if (!win) return createWindow();
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

let shown = false;
function createWindow() {
  const area = screen.getPrimaryDisplay().workAreaSize;
  win = new BrowserWindow({
    width: Math.min(1280, area.width),
    height: Math.min(820, area.height),
    minWidth: 760,
    minHeight: 540,
    show: false,
    icon: picture(),
    title: name,
    backgroundColor: "#101a3d",
    autoHideMenuBar: true,
    webPreferences: {
      preload: join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false,
      autoplayPolicy: "no-user-gesture-required",
    },
  });
  const hide = !shot && !shown && quiet(process.argv);
  shown = true;
  win.once("ready-to-show", () => (shot ? win.showInactive() : hide ? null : win.show()));
  win.webContents.setWindowOpenHandler(({ url }) => {
    openLink(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event) => event.preventDefault());
  win.on("page-title-updated", (event) => event.preventDefault()); // el título es el nombre elegido, no el de la página
  win.on("close", (event) => {
    if (!quitting && !shot && tray && settings.run_in_background) {
      event.preventDefault();
      win.hide();
    }
  });
  win.on("closed", () => {
    win = null;
    panel?.close();
  });
  win.loadFile(join(root, "dist", "index.html"));
  if (shot) win.webContents.once("did-finish-load", () => takeShot().catch(failShot));
}

async function takeShot() {
  await call("/state").catch(() => {});
  await new Promise((r) => setTimeout(r, 2300));
  const image = await win.webContents.capturePage();
  if (image.isEmpty()) throw new Error("La imagen salió vacía");
  mkdirSync(dirname(shot), { recursive: true });
  writeFileSync(shot, image.toPNG());
  app.quit();
}

function failShot(error) {
  console.error(error);
  quitting = true;
  backend?.stdin.end();
  app.exit(1);
}

function openLink(url) {
  if (/^https:\/\//.test(url)) shell.openExternal(url);
}

// --- Recordatorios y alertas ---

async function checkDue() {
  try {
    const due = await call("/due", "POST");
    for (const t of due.tasks) notify("Recordatorio", t.title);
    for (const a of due.alerts) notify("Alerta de seguridad", a.title);
    if (due.tasks.length || due.alerts.length) win?.webContents.send("due", due);
  } catch {
    // El backend puede estar cerrándose; se vuelve a intentar en la siguiente vuelta.
  }
}

function notify(title, body) {
  if (!Notification.isSupported()) return;
  const n = new Notification({ title, body, icon: picture() });
  n.on("click", show);
  n.show();
}

// --- Puente con la página ---

const fromPage = (event) => [win, panel].some((w) => w && event.sender === w.webContents && event.senderFrame === w.webContents.mainFrame);

function handle(channel, fn) {
  ipcMain.handle(channel, (event, ...args) => {
    if (!fromPage(event)) throw new Error("Origen no permitido");
    return fn(...args);
  });
}

handle("backend", async () => {
  try {
    const info = await ready;
    await call("/state");
    return info;
  } catch (e) {
    return { error: e.message };
  }
});

handle("capture-screen", async () => {
  const { size, scaleFactor } = screen.getPrimaryDisplay();
  const scale = Math.min(1, 1600 / (size.width * scaleFactor));
  const [source] = await desktopCapturer.getSources({
    types: ["screen"],
    thumbnailSize: { width: Math.round(size.width * scaleFactor * scale), height: Math.round(size.height * scaleFactor * scale) },
  });
  if (!source || source.thumbnail.isEmpty()) return null;
  return source.thumbnail.toJPEG(82).toString("base64");
});

handle("pick-folder", async () => {
  const r = await dialog.showOpenDialog(win, { properties: ["openDirectory", "createDirectory"], title: "Elige una carpeta" });
  return r.canceled ? null : r.filePaths[0];
});

handle("open-link", openLink);
handle("settings-changed", (next) => {
  settings = next;
  dress(next);
});

// --- Abrirse al encender el ordenador ---

const autostartFile = () => join(process.env.XDG_CONFIG_HOME || join(homedir(), ".config"), "autostart", "asistentec.desktop");
function autostartEntry() {
  const command = process.env.APPIMAGE ? [process.env.APPIMAGE] : app.isPackaged ? [process.execPath] : [process.execPath, root];
  const quoted = [...command, HIDDEN].map((a) => `"${a.replace(/[\\"`$]/g, "\\$&").replace(/\\/g, "\\\\").replace(/%/g, "%%")}"`).join(" ");
  return `[Desktop Entry]\nType=Application\nName=Asistentec\nExec=${quoted}\nIcon=asistentec\nX-GNOME-Autostart-enabled=true\n`;
}

const starts = () => (windows ? app.getLoginItemSettings({ args: [HIDDEN] }).openAtLogin : existsSync(autostartFile()));
handle("autostart", (on) => {
  if (typeof on === "boolean") {
    if (windows) app.setLoginItemSettings({ openAtLogin: on, args: [HIDDEN] });
    else if (on) {
      mkdirSync(dirname(autostartFile()), { recursive: true });
      writeFileSync(autostartFile(), autostartEntry());
    } else rmSync(autostartFile(), { force: true });
  }
  return starts();
});

// Si la app cambió de sitio (un AppImage nuevo, por ejemplo), la próxima vez se abre esta.
function followMe() {
  try {
    if (!windows && app.isPackaged && starts() && readFileSync(autostartFile(), "utf8") !== autostartEntry()) writeFileSync(autostartFile(), autostartEntry());
  } catch (e) {
    console.error(e);
  }
}

// --- Manejar la pantalla ---

const PANEL = { width: 360, gap: 16 };
const STOP_KEYS = "Control+Alt+P"; // Ctrl+Alt+Esc no vale: en Cinnamon reinicia el escritorio

function placePanel({ height, side }) {
  if (!panel) return;
  const { x, y, width: w, height: h } = screen.getPrimaryDisplay().workArea;
  const tall = Math.max(90, Math.min(Math.round(height), h - 2 * PANEL.gap));
  panel.setBounds({ x: side === "left" ? x + PANEL.gap : x + w - PANEL.width - PANEL.gap, y: y + h - tall - PANEL.gap, width: PANEL.width, height: tall });
}

const stopControl = () => call("/control/stop", "POST").catch(() => {});

// Aparta la ventana de Asistentec y deja a la vista el panel. El motor no toca nada hasta que el panel está puesto.
async function openPanel() {
  stayAwake();
  const old = panel;
  panel = null;
  old?.destroy();
  const mine = (panel = new BrowserWindow({
    width: PANEL.width,
    height: 150,
    show: false,
    frame: false,
    minimizable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    icon: picture(),
    title: `${name}, control de la pantalla`,
    backgroundColor: "#101a3d",
    webPreferences: { preload: join(__dirname, "preload.cjs"), contextIsolation: true, nodeIntegration: false, sandbox: true, backgroundThrottling: false },
  }));
  mine.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  mine.webContents.on("will-navigate", (event) => event.preventDefault());
  mine.on("page-title-updated", (event) => event.preventDefault());
  mine.webContents.on("render-process-gone", stopControl);
  mine.on("closed", () => {
    if (panel !== mine) return;
    panel = null;
    globalShortcut.unregister(STOP_KEYS);
    stopControl();
  });
  const keys = globalShortcut.register(STOP_KEYS, stopControl);
  mine.setVisibleOnAllWorkspaces(true);
  await mine.loadFile(join(root, "dist", "index.html"), { hash: keys ? "panel-atajo" : "panel" });
  placePanel({ height: 150, side: "right" });
  mine.showInactive();
  if (win?.isVisible()) win.minimize();
  await new Promise((r) => setTimeout(r, 700)); // que termine la animación de minimizar
  if (panel === mine) await call("/control/begin", "POST");
}
handle("control", openPanel);
handle("place-panel", placePanel);
handle("show-app", show);

// --- Arranque ---

app.setName("Asistentec");
{
  const now = join(app.getPath("appData"), "Asistentec"), before = join(app.getPath("appData"), "Marlo");
  if (app.getPath("userData") === now && !existsSync(join(now, "Local Storage")) && existsSync(join(before, "Local Storage"))) app.setPath("userData", before);
}
if (windows) app.setAppUserModelId("app.asistentec"); // para que los avisos salgan con su nombre
app.commandLine.appendSwitch("enable-speech-dispatcher"); // voces del sistema como respaldo
if (shot) app.commandLine.appendSwitch("disable-renderer-backgrounding");

if (!shot && !app.requestSingleInstanceLock()) {
  quitting = true;
  backend?.stdin.end();
  app.quit();
} else {
  app.on("second-instance", (_event, args) => quiet(args) || show());
  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    // La página solo puede pedir micrófono y cámara; cualquier otro permiso se niega.
    session.defaultSession.setPermissionRequestHandler((contents, permission, done) => done(contents === win?.webContents && permission === "media"));
    session.defaultSession.setPermissionCheckHandler((contents, permission) => contents === win?.webContents && permission === "media");
    createWindow();
    if (shot) return;
    try {
      tray = new Tray(picture("-tray"));
      tray.setToolTip(name);
      tray.setContextMenu(Menu.buildFromTemplate([
        { label: "Abrir", click: show },
        { label: "Hablar", click: () => { show(); win?.webContents.send("talk"); } },
        ...(windows ? [] : [{ label: "Descansar, atento al teléfono", click: () => call("/power/rest", "POST").catch((e) => console.error(e)) }]),
        { type: "separator" },
        { label: "Salir", click: () => app.quit() },
      ]));
      tray.on("click", show);
    } catch {
      tray = null;
      if (!win?.isVisible()) show(); // sin bandeja no habría forma de llegar a ella
    }
    followMe();
    globalShortcut.register("Control+Alt+Space", () => { show(); win?.webContents.send("talk"); });
    settings = (await call("/state").catch(() => ({}))).settings || {};
    dress(settings);
    checkDue();
    setInterval(checkDue, 15000);
  });
}

app.on("before-quit", () => (quitting = true));
app.on("window-all-closed", () => app.quit());
app.on("will-quit", () => {
  globalShortcut.unregisterAll();
  backend?.stdin.end();
});
