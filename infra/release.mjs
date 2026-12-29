// The version is written in seven files. `node infra/release.mjs 0.4.0` sets them all, and `check` fails when they or the documents disagree.
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";

const root = resolve(import.meta.dirname, ".."), V = String.raw`(\d+\.\d+\.\d+)`;
const read = (f) => readFileSync(join(root, f), "utf8");
const PLACES = [
  ["package.json", new RegExp(`^(  "version": ")${V}`, "m")],
  ["package-lock.json", new RegExp(`((?:^  "version": "|"": \\{\\s+"name": "bookhound",\\s+"version": "))${V}`, "gm")],
  ["ai/pyproject.toml", new RegExp(`^(version = ")${V}`, "m")],
  ["ai/uv.lock", new RegExp(`(name = "bookhound-ai"\\nversion = ")${V}`)],
  ["desktop/package.json", new RegExp(`^(  "version": ")${V}`, "m")],
  ["desktop/package-lock.json", new RegExp(`((?:^  "version": "|"": \\{\\s+"name": "bookhound-desktop",\\s+"version": "))${V}`, "gm")],
  ["README.md", new RegExp(`(\\*\\*Status:\\*\\* version )${V}`)],
];
const HEADING = new RegExp(`^## What's New in Bookhound ${V} - \\d{4}-\\d{2}-\\d{2}$`, "m");
const SKIP = new Set(["node_modules", ".venv", ".git", ".next", ".dev", ".cache", "runtime", "dist", "pdfjs", "library-sample", "__pycache__", ".pytest_cache", ".idea", ".jbeval"]);
const TEXT = /\.(md|py|ts|tsx|js|cjs|mjs|css|html|sh|yml|sql|toml)$|^(Makefile|NOTICE|\.env\.example|\.gitignore)$/;

// Books, logs, databases and secrets. Nothing of a reader's library may be in the repository, not even by accident.
const PRIVATE = /\.(pdf|epub|mobi|azw3?|djvu|eml|log|dump|sqlite|db|pem|key|p12)$|(^|\/)\.env($|\.(?!example$))/i, LARGEST = 2_000_000;
const tracked = () => { try { return execFileSync("git", ["ls-files", "-z"], { cwd: root, encoding: "utf8" }).split("\0").filter(Boolean); } catch { return []; } };

function* files(dir = "") {
  for (const e of readdirSync(join(root, dir), { withFileTypes: true })) {
    const path = join(dir, e.name);
    if (e.isDirectory()) { if (!SKIP.has(e.name)) yield* files(path); }
    else if (e.isFile() && TEXT.test(e.name)) yield path;
  }
}

function check() {
  const wrong = [], version = JSON.parse(read("package.json")).version;
  for (const [file, pattern] of PLACES) {
    const found = [...read(file).matchAll(new RegExp(pattern, pattern.flags.includes("g") ? pattern.flags : pattern.flags + "g"))].map((m) => m[2]);
    if (!found.length) wrong.push(`${file}: no version found`);
    for (const v of found) if (v !== version) wrong.push(`${file}: version ${v}, but package.json says ${version}`);
  }
  const latest = HEADING.exec(read("CHANGELOG.md"))?.[1];
  if (latest !== version) wrong.push(`CHANGELOG.md: the newest entry is ${latest ?? "missing"}, but the version is ${version}`);
  if (read("CHANGELOG.md").includes("**What a reader notices.**")) wrong.push("CHANGELOG.md: the newest entry is not written yet");
  for (const file of tracked()) {
    if (PRIVATE.test(file)) wrong.push(`${file}: a book, a log, a database or a secret does not belong in the repository`);
    else if (existsSync(join(root, file)) && statSync(join(root, file)).size > LARGEST) wrong.push(`${file}: larger than 2 MB`);
  }
  for (const file of files()) {
    read(file).split("\n").forEach((line, i) => { if (/[\u2013\u2014]/.test(line)) wrong.push(`${file}:${i + 1}: em or en dash`); });
    if (file.endsWith(".md")) for (const [, link] of read(file).replace(/```[\s\S]*?```/g, "").matchAll(/\]\(([^)#\s]+)[^)]*\)/g))
      if (!/^[a-z]+:/.test(link) && !existsSync(join(root, dirname(file), decodeURI(link)))) wrong.push(`${file}: the link to ${link} leads nowhere`);
  }
  if (!read("docs/QUICKSTART.md").includes(read("infra/agent-prompt.txt").trim())) wrong.push("docs/QUICKSTART.md: the prompt for a coding agent is not the one in infra/agent-prompt.txt");
  if (wrong.length) { console.error(wrong.join("\n")); process.exit(1); }
  console.log(`Standards: version ${version} everywhere, links resolve, no em dashes, no books or logs`);
}

function set(next) {
  const now = JSON.parse(read("package.json")).version, rank = (v) => v.split(".").reduce((a, n) => a * 10_000 + Number(n), 0);
  if (rank(next) <= rank(now)) { console.error(`${next} is not newer than ${now}`); process.exit(1); }
  for (const [file, pattern] of PLACES) writeFileSync(join(root, file), read(file).replace(pattern, `$1${next}`));
  const today = new Date(), date = [today.getFullYear(), today.getMonth() + 1, today.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
  const log = read("CHANGELOG.md"), at = log.search(/^## What's New/m);
  writeFileSync(join(root, "CHANGELOG.md"), `${log.slice(0, at)}## What's New in Bookhound ${next} - ${date}\n\n### Fixed\n\n- **What a reader notices.** What was wrong, and what happens now.\n\n${log.slice(at)}`);
  console.log(`Version ${now} is now ${next}. Write the new entry at the top of CHANGELOG.md.`);
}

const [word] = process.argv.slice(2);
if (word === "check") check();
else if (/^\d+\.\d+\.\d+$/.test(word ?? "")) set(word);
else { console.error("Use: node infra/release.mjs check, or node infra/release.mjs 0.4.0"); process.exit(1); }
