// The update script, with small stand-ins for the app and for the GitHub command.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, test } from "node:test";

const SCRIPT = join(import.meta.dirname, "../scripts/update.sh");
let root, app, home;

function run(command, args, options) {
  const r = spawnSync(command, args, { encoding: "utf8", ...options });
  assert.equal(r.status, 0, r.stderr);
  return r.stdout.trim();
}

function make(path, build, id = "com.deenugengiti.bookhound") {
  mkdirSync(join(path, "Contents/MacOS"), { recursive: true });
  writeFileSync(join(path, "Contents/Info.plist"), `<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleIdentifier</key><string>${id}</string>
    <key>CFBundleExecutable</key><string>Bookhound</string><key>CFBundlePackageType</key><string>APPL</string><key>CFBundleVersion</key><string>${build}</string></dict></plist>`);
  writeFileSync(join(path, "Contents/MacOS/Bookhound"), "#!/bin/sh\n", { mode: 0o755 });
  run("codesign", ["-s", "-", path]);
}

/** Puts build n on the stand-in for GitHub. */
function publish(n, { id, inside = n, damaged = false } = {}) {
  const made = join(root, `made-${n}/Bookhound.app`);
  make(made, inside, id);
  if (damaged) writeFileSync(join(made, "Contents/MacOS/Bookhound"), "#!/bin/sh\necho changed\n");
  run("ditto", ["-c", "-k", "--keepParent", made, join(root, `github/Bookhound-mac-arm64-${n}.zip`)]);
  writeFileSync(join(root, "github/latest"), String(n));
}

const update = (word, env = {}) => spawnSync("/bin/bash", [SCRIPT, ...(word ? [word] : [])],
  { encoding: "utf8", env: { PATH: `${join(root, "bin")}:/usr/bin:/bin`, HOME: root, FAKE: join(root, "github"), BOOKHOUND_APP: app, BOOKHOUND_HOME: home, ...env } });
const build = (path = app) => run("/usr/libexec/PlistBuddy", ["-c", "Print :CFBundleVersion", join(path, "Contents/Info.plist")]);
const calls = () => (existsSync(join(root, "github/calls")) ? readFileSync(join(root, "github/calls"), "utf8") : "");

beforeEach(() => {
  root = realpathSync(mkdtempSync(join(tmpdir(), "bookhound-update-")));
  app = join(root, "Applications/Bookhound.app"); home = join(root, "data");
  for (const d of ["bin", "github"]) mkdirSync(join(root, d));
  writeFileSync(join(root, "bin/gh"), `#!/bin/bash
echo "gh $*" >> "$FAKE/calls"
case "$1 $2" in
  "api "*) [ -z "$OFFLINE" ] && cat "$FAKE/latest" ;;
  "release download") while [ "$1" != -D ]; do [ "$1" != -p ] || name="$2"; shift; done; cp "$FAKE/$name" "$2/" ;;
  "attestation verify") [ -z "$FORGED" ] ;;
esac`, { mode: 0o755 });
  writeFileSync(join(root, "bin/open"), `#!/bin/bash\necho "open $*" >> "$FAKE/calls"`, { mode: 0o755 });
  make(app, 5);
});
afterEach(() => rmSync(root, { recursive: true, force: true }));

test("a newer build is proved, installed, and not fetched twice", () => {
  publish(6);
  const r = update();
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.equal(build(), "6");
  assert.match(calls(), /attestation verify .*Bookhound-mac-arm64-6\.zip .*--signer-workflow deenuy\/Bookhound\/\.github\/workflows\/mac-app\.yml --source-ref refs\/heads\/main --deny-self-hosted-runners/);
  assert.equal(update().status, 0);
  assert.equal(calls().match(/release download/g).length, 1);
  assert.equal(existsSync(join(home, "update/ready.json")), false);
});

test("the same build, an older one, or no answer changes nothing", () => {
  publish(5); assert.equal(update().status, 0);
  publish(4); assert.equal(update().status, 0);
  publish(9); assert.equal(update("", { OFFLINE: "1" }).status, 0);
  assert.equal(build(), "5");
  assert.doesNotMatch(calls(), /release download/);
});

test("a build that is forged, damaged, another app, or wrongly numbered is refused", () => {
  publish(6);
  const forged = update("", { FORGED: "1" });
  assert.equal(forged.status, 1);
  assert.match(forged.stdout, /was not proved/);
  publish(7, { damaged: true }); assert.equal(update().status, 1);
  publish(8, { id: "com.example.other" }); assert.equal(update().status, 1);
  publish(9, { inside: 3 }); assert.equal(update().status, 1);
  assert.equal(build(), "5");
  assert.equal(existsSync(join(home, "update/ready.zip")), false);
});

test("an open app is left alone, and replaced and opened again when it asks", async () => {
  publish(6);
  const open = spawn("/bin/bash", ["-c", `exec -a "${app}/Contents/MacOS/Bookhound" sleep 60`]);
  try {
    const r = update();
    assert.match(r.stdout, /build 6 waits until Bookhound is closed/);
    assert.equal(build(), "5");
    assert.deepEqual(JSON.parse(readFileSync(join(home, "update/ready.json"), "utf8")), { build: 6 });
    writeFileSync(join(home, "update/request"), "reopen");
    setTimeout(() => open.kill(), 0);
    await new Promise((ok) => open.once("exit", ok));
    assert.equal(update().status, 0);
    assert.equal(build(), "6");
    assert.match(calls(), /open .*Bookhound\.app/);
    assert.equal(readFileSync(join(home, "update/request"), "utf8"), "", "it is opened once");
  } finally { open.kill(); }
});

test("a waiting build that was changed on disk is not installed", () => {
  mkdirSync(join(home, "update"), { recursive: true });
  publish(6, { damaged: true });
  run("cp", [join(root, "github/Bookhound-mac-arm64-6.zip"), join(home, "update/ready.zip")]);
  writeFileSync(join(home, "update/ready.json"), '{"build": 6}\n');
  assert.equal(update().status, 1);
  assert.equal(build(), "5");
  rmSync(join(root, "made-6"), { recursive: true }); publish(6);
  assert.equal(update().status, 0);
  assert.equal(build(), "6");
});

test("there is never a second Bookhound.app, and the folder that the Dock points to stays the same", () => {
  const apps = () => run("find", [join(root, "Applications"), home, "-name", "*.app"]).split("\n");
  const folder = statSync(app).ino;
  publish(6); update();
  publish(7);
  const open = spawn("/bin/bash", ["-c", `exec -a "${app}/Contents/MacOS/Bookhound" sleep 60`]);
  try { run("sleep", ["0.3"]); update(); assert.deepEqual(apps(), [app], "while a build waits"); } finally { open.kill("SIGKILL"); }
  run("sleep", ["0.3"]); update();
  assert.equal(build(), "7");
  update("rollback");
  assert.equal(build(), "6");
  assert.deepEqual(apps(), [app]);
  assert.equal(statSync(app).ino, folder);
  assert.deepEqual(run("ls", ["-A", join(root, "Applications")]), "Bookhound.app");
});

test("a swap that a power cut stopped is put right", () => {
  mkdirSync(join(root, "Applications/.Bookhound-update"));
  run("mv", [join(app, "Contents"), join(root, "Applications/.Bookhound-update/old")]);
  publish(5);
  assert.equal(update().status, 0);
  assert.equal(build(), "5");
});

test("rollback brings the earlier build back, and only a newer one replaces it", () => {
  assert.equal(update("rollback").status, 1);
  publish(6); update();
  const r = update("rollback");
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.equal(build(), "5");
  update(); assert.equal(build(), "5");
  publish(7); update(); assert.equal(build(), "7");
});
