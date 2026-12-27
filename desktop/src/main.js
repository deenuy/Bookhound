import { readFileSync } from "node:fs";
import { join } from "node:path";
import { app, BrowserWindow, dialog, ipcMain, Menu, powerSaveBlocker, session, shell } from "electron";
import { Services } from "./services.js";

const here = import.meta.dirname;
if (process.env.BOOKHOUND_HOME) app.setPath("userData", process.env.BOOKHOUND_HOME); // a separate library, used by the tests

const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
let window = null, services = null, ready = false, quitting = false, awake = null, connecting = false;
/** The computer that keeps the library, when this app only shows it. Empty for an app that runs its own library. */
let server = "";

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", show);
  app.on("activate", show);
  app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); }); // on a Mac, files keep being added
  app.on("before-quit", (e) => {
    if (quitting || !services) return;
    e.preventDefault();
    quitting = true;
    services.stop().finally(() => app.quit());
  });
  for (const s of ["SIGINT", "SIGTERM"]) process.on(s, () => app.quit());
  app.whenReady().then(start);
}

/**
 * Set with BOOKHOUND_SERVER, or with a file named server.json in the app's data folder: {"url": "https://..."}.
 * Only https is accepted, or this Mac itself, so that the sign-in cookie never travels in clear text.
 */
function serverUrl() {
  let raw = process.env.BOOKHOUND_SERVER ?? "";
  if (!raw) {
    try { raw = JSON.parse(readFileSync(join(app.getPath("userData"), "server.json"), "utf8")).url ?? ""; }
    catch { /* no file: this app runs its own library */ }
  }
  try {
    const u = new URL(raw);
    if (u.protocol === "https:" || u.hostname === "127.0.0.1") return u.origin;
  } catch { /* not an address */ }
  return "";
}

/** The address the window may show: the server in remote mode, otherwise this app's own web server. */
const home = () => server || services?.url || "";
const ours = (url) => { try { const h = home(); return !!h && new URL(url).origin === new URL(h).origin; } catch { return false; } };

function show() {
  if (!app.isReady()) return;
  if (window) { if (window.isMinimized()) window.restore(); return window.focus(); }
  window = new BrowserWindow({
    width: 1360, height: 900, minWidth: 420, minHeight: 500, title: "Bookhound",
    webPreferences: { preload: join(here, "preload.cjs"), sandbox: true, contextIsolation: true, nodeIntegration: false, spellcheck: false },
  });
  window.on("closed", () => { window = null; });
  // A server on another computer can go away while the window is open. The window then says so and keeps trying.
  window.webContents.on("did-fail-load", (_, code, __, ___, isMainFrame) => {
    if (!server || !isMainFrame || quitting || code === -3) return; // -3 is a page the window stopped on purpose
    ready = false;
    window.loadFile(join(here, "offline.html"), { query: { host: new URL(server).hostname } });
    connectRemote();
  });
  // The window shows the library and nothing else. Web links open in the normal browser.
  const outside = (url) => { if (/^https?:|^mailto:/.test(url)) shell.openExternal(url); };
  window.webContents.setWindowOpenHandler(({ url }) => {
    if (ours(url)) return { action: "allow", overrideBrowserWindowOptions: { webPreferences: { preload: join(here, "preload.cjs"), sandbox: true, contextIsolation: true } } };
    outside(url);
    return { action: "deny" };
  });
  window.webContents.on("will-navigate", (e) => { if (!ours(e.url)) { e.preventDefault(); outside(e.url); } });
  if (ready) window.loadURL(home());
  else window.loadFile(join(here, "starting.html"));
}

const say = (text, failed = false) => window?.webContents.executeJavaScript(`window.say && say(${JSON.stringify(text)}, ${failed})`).catch(() => {});

async function start() {
  if (!app.isPackaged) app.dock?.setIcon(join(here, "..", "build", "icon.png")); // a packaged app has its own
  server = serverUrl();
  const logs = process.env.BOOKHOUND_HOME ? join(process.env.BOOKHOUND_HOME, "logs") : app.getPath("logs");
  menu(logs);
  session.defaultSession.setPermissionRequestHandler((_, permission, done) => done(permission === "clipboard-sanitized-write" || permission === "fullscreen"));
  // The page asks these only in the desktop app. In remote mode there is no local key and no folder on this Mac that the server could see.
  ipcMain.on("remote-mode", (e) => { e.returnValue = Boolean(server); });
  ipcMain.handle("retry", () => { if (server) connectRemote(); });
  ipcMain.handle("choose-folder", async (e) => {
    if (server || !ours(e.senderFrame?.url ?? "")) return null;
    const r = await dialog.showOpenDialog(BrowserWindow.fromWebContents(e.sender), { properties: ["openDirectory"], buttonLabel: "Add folder", message: "Choose a folder of PDFs, EPUBs or notes" });
    return r.canceled ? null : r.filePaths[0];
  });
  if (server) {
    show();
    return connectRemote();
  }
  services = new Services({
    runtime: app.isPackaged ? join(process.resourcesPath, "runtime") : join(here, "..", "runtime"),
    home: join(app.getPath("userData"), "library-data"), logs,
    onFailure: (name) => {
      if (!ready) return; // the start screen reports it
      dialog.showMessageBox({ type: "error", message: "Part of Bookhound keeps stopping", detail: `The ${name} service stopped five times in a minute. Quit and open Bookhound again. Your files are not affected.`, buttons: ["Show logs", "OK"], defaultId: 1 })
        .then(({ response }) => { if (response === 0) shell.openPath(logs); });
    },
  });
  // Page scripts never see the key. It is added to requests for our own address on the way out.
  session.defaultSession.webRequest.onBeforeSendHeaders({ urls: ["http://127.0.0.1/*"] }, (d, done) => {
    if (ours(d.url)) d.requestHeaders["x-local-key"] = services.key;
    done({ requestHeaders: d.requestHeaders });
  });
  show();
  try {
    await services.start(say);
    ready = true;
    window?.loadURL(services.url);
    setInterval(stayAwake, 30_000);
  } catch (e) {
    if (quitting) return;
    console.error(e);
    say(e.message, true);
  }
}

/** Waits until the server answers, then shows its library. Runs again when the window reports that the server has gone. */
async function connectRemote() {
  if (connecting) return;
  connecting = true;
  ready = false;
  const name = new URL(server).hostname.split(".")[0];
  try {
    say(`Connecting to ${name}`);
    while (!quitting && !(await reachable())) await wait(3000);
    if (quitting) return;
    ready = true;
    window?.loadURL(server);
  } finally {
    connecting = false;
  }
}

/** A refusal counts as reachable, because the page knows how to explain it. A 503 means the library is still starting, so it waits. */
async function reachable() {
  try {
    const r = await fetch(`${server}/api/ready`, { signal: AbortSignal.timeout(4000) });
    return r.ok || r.status === 401 || r.status === 403;
  } catch {
    return false;
  }
}

/** A Mac that falls asleep stops adding files, so it is kept awake while there is work. */
async function stayAwake() {
  const busy = Boolean((await services.get("/api/ready").catch(() => null))?.busy);
  if (busy && awake === null) awake = powerSaveBlocker.start("prevent-app-suspension");
  if (!busy && awake !== null) { powerSaveBlocker.stop(awake); awake = null; }
}

function menu(logs) {
  const mac = process.platform === "darwin";
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(mac ? [{ role: "appMenu" }] : []),
    { label: "File", submenu: [
      { label: "Add documents", accelerator: "CmdOrCtrl+O", click: () => { show(); if (ready) window.loadURL(`${home()}/add`); } },
      { type: "separator" }, { role: mac ? "close" : "quit" }] },
    { role: "editMenu" },
    { label: "View", submenu: [{ role: "reload" }, { role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" }, { type: "separator" }, { role: "togglefullscreen" }, { role: "toggleDevTools" }] },
    { label: "Go", submenu: [
      { label: "Back", accelerator: "CmdOrCtrl+[", click: () => window?.webContents.navigationHistory.goBack() },
      { label: "Forward", accelerator: "CmdOrCtrl+]", click: () => window?.webContents.navigationHistory.goForward() }] },
    { role: "windowMenu" },
    { role: "help", submenu: [{ label: "Show logs", click: () => shell.openPath(logs) }] },
  ]));
}
