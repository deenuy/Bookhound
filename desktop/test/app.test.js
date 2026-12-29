// Runs the built light app with a data folder of its own, against a stand-in for the library, and looks at its window through the debugging port.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

const APP = process.env.BOOKHOUND_APP ?? join(import.meta.dirname, "../dist/light/mac-arm64/Bookhound.app");
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const tidy = [];
after(async () => {
  const wrong = [];
  for (const f of tidy.reverse()) await Promise.resolve().then(f).catch((e) => wrong.push(e)); // all of them, or an app stays open
  if (wrong.length) throw wrong[0];
});

async function until(what, ask, seconds = 30) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await wait(200)) {
    const got = await Promise.resolve().then(ask).catch(() => null);
    if (got) return got;
  }
  assert.fail(`${what} did not happen within ${seconds} seconds`);
}

async function library(port = 0) {
  const s = createServer((q, r) => {
    if (q.url === "/api/ready") return r.setHeader("content-type", "application/json").end("{}");
    r.setHeader("content-type", "text/html").end("<title>Library</title><h1>The library</h1>");
  });
  await new Promise((ok) => s.listen(port, "127.0.0.1", ok));
  const close = () => new Promise((ok) => { s.close(ok); s.closeAllConnections(); });
  tidy.push(() => s.listening && close());
  return { url: `http://127.0.0.1:${s.address().port}`, port: s.address().port, close };
}

function folder() {
  const home = mkdtempSync(join(tmpdir(), "bookhound-app-"));
  tidy.push(() => rmSync(home, { recursive: true, force: true }));
  return home;
}

async function open(home) {
  const port = 20_000 + Math.floor(Math.random() * 20_000);
  const child = spawn(join(APP, "Contents/MacOS/Bookhound"), [`--remote-debugging-port=${port}`], { env: { ...process.env, BOOKHOUND_HOME: home, BOOKHOUND_SERVER: "", BOOKHOUND_QUIET: "1" }, stdio: ["ignore", "ignore", "pipe"] });
  const gone = new Promise((ok) => child.once("exit", (code, signal) => ok([code, signal])));
  let said = "";
  child.stderr.on("data", (d) => { said = (said + d).slice(-2000); });
  /** It has to close by itself and without an error, also one that comes only while it quits. */
  const quit = async () => {
    child.kill("SIGTERM");
    const slow = setTimeout(() => child.kill("SIGKILL"), 10_000), [code, signal] = await gone;
    clearTimeout(slow);
    assert.deepEqual([code, signal], [0, null], `the app did not quit cleanly: ${said}`);
  };
  tidy.push(quit);
  /** Runs a line of code in the page that the window shows now. */
  const page = async (code) => {
    const [target] = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).filter((t) => t.type === "page");
    const socket = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((ok, no) => { socket.onopen = ok; socket.onerror = no; });
    const answer = new Promise((ok) => { socket.onmessage = (m) => ok(JSON.parse(m.data)); });
    socket.send(JSON.stringify({ id: 1, method: "Runtime.evaluate", params: { expression: code, awaitPromise: true, returnByValue: true } }));
    const { result } = await answer;
    socket.close();
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
    return result.result.value;
  };
  const shows = (text, seconds) => until(`"${text}" on the page`, async () => (await page("document.body.innerText")).includes(text), seconds);
  return { page, shows, quit };
}

const type = (address) => `document.forms[0].address.value = ${JSON.stringify(address)}; document.forms[0].requestSubmit(); 1`;

test("the first start asks for the address, refuses a bad one, and remembers a good one", async () => {
  const home = folder(), lib = await library(), app = await open(home);
  await app.shows("Where is your library?");
  await app.page(type("http://books.example"));
  await app.shows("Enter the address of your library");
  await app.page(type("https://127.0.0.1:1"));
  await app.shows("Nothing answers at 127.0.0.1");
  assert.equal(existsSync(join(home, "server.json")), false);
  await app.page(type(lib.url));
  await app.shows("The library");
  assert.deepEqual(JSON.parse(readFileSync(join(home, "server.json"), "utf8")), { url: lib.url });
  assert.equal(statSync(join(home, "server.json")).mode & 0o777, 0o600);
  await app.quit();
  assert.ok(existsSync(join(home, "window.json")), "the place of the window is kept");
  await (await open(home)).shows("The library");
});

test("a page of the library cannot choose another server, and has no way into Node", async () => {
  const home = folder(), lib = await library(), other = await library();
  writeFileSync(join(home, "server.json"), JSON.stringify({ url: lib.url }));
  const app = await open(home);
  await app.shows("The library");
  assert.equal(await app.page("window.bookhound.remote"), true);
  if (process.platform === "darwin") assert.equal(await app.page("document.documentElement.dataset.frame"), "inset"); // the page leaves room for the buttons of the window
  assert.equal(await app.page(`window.bookhound.connect(${JSON.stringify(other.url)})`), "");
  assert.equal(await app.page("window.bookhound.chooseFolder()"), null);
  assert.equal(await app.page("typeof require + typeof process"), "undefinedundefined");
  assert.deepEqual(JSON.parse(readFileSync(join(home, "server.json"), "utf8")), { url: lib.url });
});

test("the window says when the library is away, and opens it again by itself", async () => {
  const home = folder(), lib = await library();
  writeFileSync(join(home, "server.json"), JSON.stringify({ url: lib.url }));
  const app = await open(home);
  await app.shows("The library");
  await lib.close();
  await app.page("setTimeout(() => location.reload()); 1");
  await app.shows("reach 127.0.0.1");
  await library(lib.port);
  await app.shows("The library");
});
