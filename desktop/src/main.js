import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { app, BrowserWindow, dialog, ipcMain, Menu, Notification, powerSaveBlocker, screen, session, shell } from "electron";

const here = import.meta.dirname, quiet = Boolean(process.env.BOOKHOUND_QUIET); // the tests: no window and no icon in the Dock
if (quiet) app.setActivationPolicy?.("accessory");
if (process.env.BOOKHOUND_HOME) app.setPath("userData", process.env.BOOKHOUND_HOME); // a separate library, used by the tests

const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
let window = null, services = null, ready = false, quitting = false, awake = null, connecting = false, logs = "";
/** The computer that keeps the library, when this app only shows it. Empty for an app that runs its own library. */
let server = "";
/** Postgres, Python and the services. The light app does not have them, so it can only show a library kept on another computer. */
const runtime = app.isPackaged ? join(process.resourcesPath, "runtime") : join(here, "..", "runtime");
const about = JSON.parse(readFileSync(join(here, "..", "package.json"), "utf8")); // the build adds its number and commit
const data = (name) => join(app.getPath("userData"), name);
const readJson = (name) => { try { return JSON.parse(readFileSync(data(name), "utf8")); } catch { return {}; } };

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", show);
  app.on("activate", show);
  app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); }); // on a Mac, files keep being added
  app.on("will-quit", () => { if (offered && !restarting) askToInstall("quit"); });
  app.on("before-quit", (e) => {
    if (quitting || !services) return;
    e.preventDefault();
    quitting = true;
    services.stop().finally(() => app.quit());
  });
  for (const s of ["SIGINT", "SIGTERM"]) process.on(s, () => app.quit());
  app.whenReady().then(start);
}

/** Only https is accepted, or this Mac itself, so that the sign-in cookie never travels in clear text. */
function origin(raw) {
  try {
    const u = new URL(raw);
    if (u.protocol === "https:" || (u.protocol === "http:" && u.hostname === "127.0.0.1")) return u.origin;
  } catch { /* not an address */ }
  return "";
}

/** Set with BOOKHOUND_SERVER, or with a file named server.json in the app's data folder: {"url": "https://..."}. The connect page writes that file. */
const serverUrl = () => origin(process.env.BOOKHOUND_SERVER || readJson("server.json").url || "");

/** The address the window may show: the server in remote mode, otherwise this app's own web server. */
const home = () => server || services?.url || "";
const ours = (url) => { try { const h = home(); return !!h && new URL(url).origin === new URL(h).origin; } catch { return false; } };

function show() {
  if (!app.isReady()) return;
  if (window) { if (window.isMinimized()) window.restore(); return window.focus(); }
  window = new BrowserWindow({
    width: 1360, height: 900, ...place(), show: !quiet, minWidth: 420, minHeight: 500, title: "Bookhound",
    webPreferences: { preload: join(here, "preload.cjs"), sandbox: true, contextIsolation: true, nodeIntegration: false, spellcheck: false },
  });
  window.on("close", () => { try { writeFileSync(data("window.json"), JSON.stringify(window.getNormalBounds())); } catch { /* it opens in the usual place */ } });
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
  else window.loadFile(join(here, server || services ? "starting.html" : "connect.html"));
}

/** Where the window was last time, unless that screen is gone. */
function place() {
  const b = readJson("window.json");
  if (![b.x, b.y, b.width, b.height].every(Number.isInteger)) return {};
  const on = screen.getDisplayMatching(b).workArea;
  return b.x < on.x + on.width - 80 && b.x + b.width > on.x + 80 && b.y >= on.y - 1 && b.y < on.y + on.height - 80 ? b : {};
}

const say = (text, failed = false) => window?.webContents.executeJavaScript(`window.say && say(${JSON.stringify(text)}, ${failed})`).catch(() => {});

async function start() {
  if (!app.isPackaged) app.dock?.setIcon(join(here, "..", "build", "icon.png")); // a packaged app has its own
  server = serverUrl();
  logs = process.env.BOOKHOUND_HOME ? join(process.env.BOOKHOUND_HOME, "logs") : app.getPath("logs");
  menu();
  app.setAboutPanelOptions({ applicationVersion: about.version, version: about.number !== undefined ? `build ${about.number}, ${about.commit}` : "built by hand" });
  session.defaultSession.setPermissionRequestHandler((_, permission, done) => done(permission === "clipboard-sanitized-write" || permission === "fullscreen"));
  // The page asks these only in the desktop app. In remote mode there is no local key and no folder on this Mac that the server could see.
  ipcMain.on("remote-mode", (e) => { e.returnValue = Boolean(server); });
  ipcMain.handle("retry", () => { if (server) connectRemote(); });
  ipcMain.handle("connect", (e, address) => (e.senderFrame?.url.split("?")[0] === CONNECT ? choose(String(address)) : "")); // no other page may name a server
  ipcMain.handle("choose-folder", async (e) => {
    if (server || !ours(e.senderFrame?.url ?? "")) return null;
    const r = await dialog.showOpenDialog(BrowserWindow.fromWebContents(e.sender), { properties: ["openDirectory"], buttonLabel: "Add folder", message: "Choose a folder of PDFs, EPUBs or notes" });
    return r.canceled ? null : r.filePaths[0];
  });
  offerUpdate();
  setInterval(offerUpdate, 30_000);
  if (server || !existsSync(runtime)) {
    show();
    return server ? connectRemote() : undefined;
  }
  const { Services } = await import("./services.js"); // not in the light app
  services = new Services({
    runtime, home: data("library-data"), logs,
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

const CONNECT = pathToFileURL(join(here, "connect.html")).href;

/** Tries the address that the reader typed. Returns what is wrong with it, or nothing when the library opens. */
async function choose(typed) {
  const text = typed.trim(), url = origin(/^[a-z]+:\/\//i.test(text) ? text : `https://${text}`);
  if (!text || !url) return "Enter the address of your library. It starts with https.";
  if (!(await reachable(url))) return `Nothing answers at ${new URL(url).hostname}. Check the address, and that Tailscale is on.`;
  mkdirSync(app.getPath("userData"), { recursive: true });
  writeFileSync(data("server.json"), JSON.stringify({ url }), { mode: 0o600 });
  server = url;
  connectRemote();
  return "";
}

/** The update script has a newer app ready, and puts it in place as soon as this one has quit. */
let offered = 0, notice = null; // kept, or the message is forgotten before it is clicked
function offerUpdate() {
  const build = Number(readJson("update/ready.json").build);
  if (!(build > Number(about.number ?? 0)) || build === offered) return;
  offered = build;
  menu();
  if (quiet) return;
  notice = new Notification({ title: "A new Bookhound is ready", body: "It is installed when you quit. Click to restart now." });
  notice.on("click", restart);
  notice.show();
}
let restarting = false;
function restart() {
  restarting = true;
  askToInstall("reopen");
  app.quit();
}
/** The updater watches this file, so a waiting update goes in at once and not at its next check. */
function askToInstall(then) {
  try { writeFileSync(data("update/request"), then); } catch { /* the next check installs it */ }
}

/** Waits until the server answers, then shows its library. Runs again when the window reports that the server has gone. */
async function connectRemote() {
  if (connecting) return;
  connecting = true;
  ready = false;
  const name = new URL(server).hostname.split(".")[0];
  try {
    say(`Connecting to ${name}`);
    while (!quitting && server && !(await reachable())) await wait(3000);
    if (quitting || !server) return;
    ready = true;
    window?.loadURL(server);
  } finally {
    connecting = false;
  }
}

/** A refusal counts as reachable, because the page knows how to explain it. A 503 means the library is still starting, so it waits. */
async function reachable(at = server) {
  try {
    const r = await fetch(`${at}/api/ready`, { signal: AbortSignal.timeout(4000) });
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

function menu() {
  const mac = process.platform === "darwin", update = offered ? [{ label: "Restart to update", click: restart }, { type: "separator" }] : [];
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(mac ? [{ role: "appMenu", submenu: [{ role: "about" }, { type: "separator" }, ...update, { role: "services" }, { type: "separator" },
      { role: "hide" }, { role: "hideOthers" }, { role: "unhide" }, { type: "separator" }, { role: "quit" }] }] : []),
    { label: "File", submenu: [
      { label: "Add documents", accelerator: "CmdOrCtrl+O", click: () => { show(); if (ready) window.loadURL(`${home()}/add`); } },
      ...(!server && existsSync(runtime) ? [] : [{ label: "Library address", click: () => { ready = false; server = ""; show(); window.loadFile(join(here, "connect.html"), { query: { now: readJson("server.json").url ?? "" } }); } }]),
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
