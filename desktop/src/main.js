import { join } from "node:path";
import { app, BrowserWindow, dialog, ipcMain, Menu, powerSaveBlocker, session, shell } from "electron";
import { Services } from "./services.js";

const here = import.meta.dirname;
if (process.env.BOOKHOUND_HOME) app.setPath("userData", process.env.BOOKHOUND_HOME); // a separate library, used by the tests

let window = null, services = null, ready = false, quitting = false, awake = null;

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

const ours = (url) => { try { return new URL(url).origin === services?.url; } catch { return false; } };

function show() {
  if (!app.isReady()) return;
  if (window) { if (window.isMinimized()) window.restore(); return window.focus(); }
  window = new BrowserWindow({
    width: 1360, height: 900, minWidth: 420, minHeight: 500, title: "Bookhound",
    webPreferences: { preload: join(here, "preload.cjs"), sandbox: true, contextIsolation: true, nodeIntegration: false, spellcheck: false },
  });
  window.on("closed", () => { window = null; });
  // The window shows the library and nothing else. Web links open in the normal browser.
  const outside = (url) => { if (/^https?:|^mailto:/.test(url)) shell.openExternal(url); };
  window.webContents.setWindowOpenHandler(({ url }) => {
    if (ours(url)) return { action: "allow", overrideBrowserWindowOptions: { webPreferences: { preload: join(here, "preload.cjs"), sandbox: true, contextIsolation: true } } };
    outside(url);
    return { action: "deny" };
  });
  window.webContents.on("will-navigate", (e) => { if (!ours(e.url)) { e.preventDefault(); outside(e.url); } });
  if (ready) window.loadURL(services.url);
  else window.loadFile(join(here, "starting.html"));
}

const say = (text, failed = false) => window?.webContents.executeJavaScript(`window.say && say(${JSON.stringify(text)}, ${failed})`).catch(() => {});

async function start() {
  if (!app.isPackaged) app.dock?.setIcon(join(here, "..", "build", "icon.png")); // a packaged app has its own
  const logs = process.env.BOOKHOUND_HOME ? join(process.env.BOOKHOUND_HOME, "logs") : app.getPath("logs");
  menu(logs);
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
  session.defaultSession.setPermissionRequestHandler((_, permission, done) => done(permission === "clipboard-sanitized-write" || permission === "fullscreen"));
  ipcMain.handle("choose-folder", async (e) => {
    if (!ours(e.senderFrame?.url ?? "")) return null;
    const r = await dialog.showOpenDialog(BrowserWindow.fromWebContents(e.sender), { properties: ["openDirectory"], buttonLabel: "Add folder", message: "Choose a folder of PDFs, EPUBs or notes" });
    return r.canceled ? null : r.filePaths[0];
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
      { label: "Add documents", accelerator: "CmdOrCtrl+O", click: () => { show(); if (ready) window.loadURL(`${services.url}/add`); } },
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
