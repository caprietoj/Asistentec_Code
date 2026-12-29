const { contextBridge, ipcRenderer } = require("electron");

const listen = (channel) => (fn) => {
  const handler = (_event, data) => fn(data);
  ipcRenderer.on(channel, handler);
  return () => ipcRenderer.removeListener(channel, handler);
};

contextBridge.exposeInMainWorld("asistentec", {
  platform: process.platform === "win32" ? "windows" : "linux",
  backend: () => ipcRenderer.invoke("backend"),
  captureScreen: () => ipcRenderer.invoke("capture-screen"),
  pickFolder: () => ipcRenderer.invoke("pick-folder"),
  openLink: (url) => ipcRenderer.invoke("open-link", url),
  settingsChanged: (settings) => ipcRenderer.invoke("settings-changed", settings),
  control: () => ipcRenderer.invoke("control"),
  placePanel: (place) => ipcRenderer.invoke("place-panel", place),
  autostart: (on) => ipcRenderer.invoke("autostart", on),
  showApp: () => ipcRenderer.invoke("show-app"),
  onDue: listen("due"),
  onTalk: listen("talk"),
  onChanged: listen("changed"),
  onBackendDown: listen("backend-down"),
});
