// The install script and the push hook, with small stand-ins for the app and for make.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, test } from "node:test";

const here = import.meta.dirname, INSTALL = join(here, "../scripts/install.sh"), HOOK = join(here, "../../.githooks/pre-push");
let root, app, home, made;

function run(command, args, options) {
  const r = spawnSync(command, args, { encoding: "utf8", ...options });
  assert.equal(r.status, 0, r.stdout + r.stderr);
  return r.stdout.trim();
}

function make(path, build, id = "com.deenugengiti.bookhound") {
  mkdirSync(join(path, "Contents/MacOS"), { recursive: true });
  writeFileSync(join(path, "Contents/Info.plist"), `<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleIdentifier</key><string>${id}</string>
    <key>CFBundleExecutable</key><string>Bookhound</string><key>CFBundlePackageType</key><string>APPL</string><key>CFBundleVersion</key><string>${build}</string></dict></plist>`);
  writeFileSync(join(path, "Contents/MacOS/Bookhound"), "#!/bin/sh\n", { mode: 0o755 });
  run("codesign", ["-s", "-", path]);
}

const install = (...words) => spawnSync("/bin/bash", [INSTALL, ...words], { encoding: "utf8", env: { PATH: `${join(root, "bin")}:/usr/bin:/bin:/usr/sbin:/sbin`, HOME: root, BOOKHOUND_APP: app, BOOKHOUND_HOME: home, BOOKHOUND_NEW: made } });
const build = () => run("/usr/libexec/PlistBuddy", ["-c", "Print :CFBundleVersion", join(app, "Contents/Info.plist")]);
const apps = () => run("find", [join(root, "Applications"), home, "-name", "*.app"]);

beforeEach(() => {
  root = realpathSync(mkdtempSync(join(tmpdir(), "bookhound-install-")));
  app = join(root, "Applications/Bookhound.app"); home = join(root, "data"); made = join(root, "made/Bookhound.app");
  for (const d of ["bin", "Applications"]) mkdirSync(join(root, d));
  writeFileSync(join(root, "bin/osascript"), `#!/bin/bash\nkill "$(cat "${root}/pid")"`, { mode: 0o755 });
  writeFileSync(join(root, "bin/open"), `#!/bin/bash\necho "$*" >> "${root}/opened"`, { mode: 0o755 });
});
afterEach(() => rmSync(root, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }));

test("the first install keeps the address, and leaves one app", () => {
  make(made, 5);
  assert.equal(install("https://books.example/").status, 0);
  assert.equal(build(), "5");
  assert.deepEqual(JSON.parse(readFileSync(join(home, "server.json"), "utf8")), { url: "https://books.example" });
  assert.equal(statSync(join(home, "server.json")).mode & 0o777, 0o600);
  assert.equal(apps(), app); assert.equal(existsSync(made), false);
  assert.equal(install("http://books.example").status, 2, "only https");
});

test("a later one overwrites it, in the same folder, and rollback goes back and forth", () => {
  make(app, 5); const folder = statSync(app).ino;
  assert.equal(install("rollback").status, 1);
  make(made, 6); assert.equal(install().status, 0); assert.equal(build(), "6");
  assert.match(install("status").stdout, /build 6, earlier build kept: yes/);
  assert.equal(install("rollback").status, 0); assert.equal(build(), "5");
  assert.equal(install("rollback").status, 0); assert.equal(build(), "6");
  assert.equal(statSync(app).ino, folder); assert.equal(apps(), app);
  assert.equal(run("ls", ["-A", join(root, "Applications")]), "Bookhound.app");
});

test("a damaged app or another one is refused", () => {
  make(app, 5);
  make(made, 6); writeFileSync(join(made, "Contents/MacOS/Bookhound"), "#!/bin/sh\necho changed\n");
  assert.equal(install().status, 1); assert.equal(build(), "5");
  rmSync(made, { recursive: true }); make(made, 7, "com.example.other");
  assert.equal(install().status, 1); assert.equal(build(), "5");
});

test("an open app is closed first and opened again", async () => {
  make(app, 5); make(made, 6);
  const open = spawn("/bin/bash", ["-c", `exec -a "${app}/Contents/MacOS/Bookhound" sleep 60`]);
  writeFileSync(join(root, "pid"), String(open.pid));
  await new Promise((ok) => setTimeout(ok, 300));
  const r = spawn("/bin/bash", [INSTALL], { env: { PATH: `${join(root, "bin")}:/usr/bin:/bin:/usr/sbin:/sbin`, HOME: root, BOOKHOUND_APP: app, BOOKHOUND_HOME: home, BOOKHOUND_NEW: made } });
  assert.equal(await new Promise((ok) => r.once("exit", ok)), 0);
  assert.equal(build(), "6"); assert.match(readFileSync(join(root, "opened"), "utf8"), /Bookhound\.app/);
});

test("a swap that a power cut stopped is put right", () => {
  make(app, 5); make(made, 6);
  mkdirSync(join(root, "Applications/.Bookhound-update"));
  run("mv", [join(app, "Contents"), join(root, "Applications/.Bookhound-update/old")]);
  assert.equal(install().status, 0); assert.equal(build(), "6");
  assert.equal(install("rollback").status, 0); assert.equal(build(), "5");
});

test("only a push that changes desktop/ rebuilds the app, and a failed build stops the push", () => {
  const work = join(root, "work"), env = { ...process.env, BOOKHOUND_MAKE: join(root, "bin/fake-make"), GIT_CONFIG_GLOBAL: "/dev/null" };
  for (const k of Object.keys(env)) if (/^GIT_(DIR|WORK_TREE|INDEX_FILE|PREFIX)$/.test(k)) delete env[k];
  const git = (...a) => spawnSync("git", ["-c", "user.name=t", "-c", "user.email=t@example.com", "-C", work, ...a], { encoding: "utf8", env });
  const made = () => (existsSync(join(root, "made.log")) ? readFileSync(join(root, "made.log"), "utf8").trim().split("\n").length : 0);
  const change = (file, text = String(Math.random())) => { mkdirSync(join(work, file, ".."), { recursive: true }); writeFileSync(join(work, file), text); git("add", "."); git("commit", "-qm", "x"); };
  writeFileSync(join(root, "bin/fake-make"), `#!/bin/bash\necho "$*" >> "${root}/made.log"; exit "$(cat "${root}/result" 2>/dev/null || echo 0)"`, { mode: 0o755 });
  run("git", ["init", "-q", "--bare", join(root, "server")]); run("git", ["init", "-q", "-b", "main", work]);
  git("remote", "add", "origin", join(root, "server"));
  mkdirSync(join(work, ".githooks")); cpSync(HOOK, join(work, ".githooks/pre-push")); chmodSync(join(work, ".githooks/pre-push"), 0o755);
  change("desktop/a"); assert.equal(git("push", "-q", "origin", "main").status, 0);
  git("config", "core.hooksPath", ".githooks");

  git("switch", "-qc", "one"); change("web/a");
  assert.equal(git("push", "-q", "origin", "one").status, 0); assert.equal(made(), 0, "web/ needs no new app");
  change("desktop/a");
  assert.equal(git("push", "-q", "origin", "one").status, 0); assert.equal(made(), 1); assert.equal(readFileSync(join(root, "made.log"), "utf8"), "mac-app-deploy\n");
  change("web/b"); git("push", "-q", "origin", "one"); assert.equal(made(), 1, "it was built with the push before");

  git("switch", "-qc", "two", "main"); change("desktop/b"); writeFileSync(join(root, "result"), "1");
  const stopped = git("push", "-q", "origin", "two");
  assert.notEqual(stopped.status, 0); assert.match(stopped.stdout + stopped.stderr, /nothing was pushed/);
  assert.equal(git("ls-remote", "origin", "two").stdout, ""); assert.equal(made(), 2);
  writeFileSync(join(work, "desktop/b"), "not in a commit");
  assert.equal(git("push", "-q", "origin", "two").status, 0); assert.equal(made(), 2, "what is on the disk is not what is pushed");
  assert.equal(git("push", "-q", "origin", "--delete", "two").status, 0); assert.equal(made(), 2);

  // A private file stops the push, also when a later commit has removed it, because the history keeps it.
  git("switch", "-qf", "main"); git("switch", "-qc", "three"); change("notes/My Book.pdf"); git("rm", "-q", "notes/My Book.pdf"); git("commit", "-qm", "gone");
  const kept = git("push", "-q", "origin", "three");
  assert.notEqual(kept.status, 0); assert.match(kept.stdout + kept.stderr, /My Book\.pdf/); assert.equal(git("ls-remote", "origin", "three").stdout, "");
  git("switch", "-qf", "main"); git("switch", "-qc", "four"); change(".env.example"); change("web/logs/page.tsx");
  assert.equal(git("push", "-q", "origin", "four").status, 0, "a page about logs is not a log");
});
