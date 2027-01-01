// CVE counts for each component. A scan reads the lock files and the versions the programs report, asks a free public source
// for the advisories that match those exact versions, and writes one file atomically. The page only reads that file.
// Only public package names and versions leave this computer. Workspace and local packages are never sent.
import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { join } from "node:path";
import type { FastifyBaseLogger } from "fastify";
import { COMPONENTS, KEYS, type Key, type Program, ROOT } from "./components.ts";

export type Severity = "critical" | "high" | "medium" | "low" | "unrated";
export type Counts = Record<Severity, number>;
export type SourceUse = { name: "OSV"; scope: string; queried: number; note?: string };
export type Entry = {
  scanned_at: string | null; // when the counts below were last read successfully
  counts: Counts | null;
  sources: SourceUse[];
  attempt: { at: string; status: "ok" | "failed"; code: string | null } | null; // the most recent try, which may be newer
};
export type ScanFile = { schema: 1; finished_at: string; components: Partial<Record<Key, Entry>> };
export type Advisory = { id: string; severity: Severity };
export type ScanCode = "inventory_missing" | "inventory_unreadable" | "version_unknown" | "rate_limited" | "source_unreachable" | "source_error" | "scan_failed";

export class ScanError extends Error {
  code: ScanCode;

  constructor(code: ScanCode, message: string) {
    super(message);
    this.name = "ScanError";
    this.code = code;
  }
}

// ---- Inventories: what the lock files say is installed. Local packages are dropped, so private names never leave.

export function npmPackages(lock: string): { name: string; version: string }[] {
  const data = JSON.parse(lock) as { packages?: Record<string, { name?: string; version?: string; resolved?: string; link?: boolean }> };
  const seen = new Map<string, { name: string; version: string }>();
  for (const [path, p] of Object.entries(data.packages ?? {})) {
    if (!path || p.link || !p.version || !p.resolved?.startsWith("https://")) continue; // the root, workspace links and local folders have no registry address
    const name = p.name ?? path.replace(/^.*node_modules\//, "");
    if (name === "bookhound" || name.startsWith("@bookhound/")) continue;
    seen.set(`${name}@${p.version}`, { name, version: p.version });
  }
  return [...seen.values()];
}

export function pythonPackages(toml: string): { name: string; version: string }[] {
  const seen = new Map<string, { name: string; version: string }>();
  for (const block of toml.split(/^\[\[package\]\]\s*$/m).slice(1)) {
    if (/^source = \{ (editable|virtual) =/m.test(block)) continue; // this project, not a published package
    const name = /^name = "([^"]+)"/m.exec(block)?.[1], version = /^version = "([^"]+)"/m.exec(block)?.[1];
    if (!name || !version || name === "bookhound") continue;
    seen.set(`${name}@${version}`, { name, version });
  }
  return [...seen.values()];
}

async function readLock(file: string): Promise<string> {
  try {
    return await readFile(join(ROOT, file), "utf8");
  } catch (err) {
    throw new ScanError("inventory_missing", `${file} could not be read: ${(err as NodeJS.ErrnoException).code ?? "error"}`);
  }
}

// ---- Severity: a label is used when the source gives one. Otherwise the advisory counts as unrated, never as low.

const LABELS: Record<string, Severity> = { CRITICAL: "critical", HIGH: "high", MODERATE: "medium", MEDIUM: "medium", LOW: "low" };
export const fromOsv = (v: OsvVuln): Advisory => ({
  id: v.aliases?.find((a) => a.startsWith("CVE-")) ?? v.id,
  severity: LABELS[String(v.database_specific?.severity ?? "").toUpperCase()] ?? "unrated",
});
export function count(advisories: Advisory[]): Counts {
  const out: Counts = { critical: 0, high: 0, medium: 0, low: 0, unrated: 0 };
  const byId = new Map<string, Advisory>();
  for (const a of advisories) {
    const old = byId.get(a.id);
    if (!old || (old.severity === "unrated" && a.severity !== "unrated")) byId.set(a.id, a);
  }
  for (const a of byId.values()) out[a.severity] += 1;
  return out;
}

// ---- Sources. Each call has a timeout, and a rate limit answer becomes a typed error.

const UA = { "user-agent": "bookhound-services-check/1" };
const OSV = "https://api.osv.dev/v1";
async function call(fetchFn: typeof fetch, url: string, init: RequestInit = {}) {
  let res: Response;
  try {
    res = await fetchFn(url, { ...init, headers: { ...UA, ...(init.headers ?? {}) }, signal: AbortSignal.timeout(20_000) });
  } catch (err) {
    throw new ScanError("source_unreachable", `${new URL(url).host} did not answer: ${(err as Error).name}`);
  }
  if (res.status === 429) throw new ScanError("rate_limited", `${new URL(url).host} asked to slow down`);
  if (!res.ok) throw new ScanError("source_error", `${new URL(url).host} answered ${res.status}`);
  return res.json() as Promise<any>;
}

type Pkg = { name: string; ecosystem: string; version: string };

/** Some Go advisories carry no label, but their GitHub alias does. That record is read once more, and the CVE id is kept. */
async function labelled(fetchFn: typeof fetch, v: OsvVuln): Promise<OsvVuln> {
  if (fromOsv(v).severity !== "unrated") return v;
  const ghsa = v.aliases?.find((a) => a.startsWith("GHSA-"));
  if (!ghsa || ghsa === v.id) return v;
  const full = await call(fetchFn, `${OSV}/vulns/${encodeURIComponent(ghsa)}`) as OsvVuln;
  return { ...v, database_specific: full.database_specific ?? v.database_specific };
}

type OsvVuln = { id: string; aliases?: string[]; database_specific?: { severity?: string } };

/** OSV querybatch gives ids only, so each new advisory is read once more for its severity. */
async function osvLock(fetchFn: typeof fetch, pkgs: Pkg[]): Promise<Advisory[]> {
  const ids = new Map<string, Set<string>>();
  for (let i = 0; i < pkgs.length; i += 500) {
    const chunk = pkgs.slice(i, i + 500);
    const body = await call(fetchFn, `${OSV}/querybatch`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ queries: chunk.map((p) => ({ package: { name: p.name, ecosystem: p.ecosystem }, version: p.version })) }) });
    body.results.forEach((r: { vulns?: { id: string }[] }, n: number) => {
      for (const v of r.vulns ?? []) ids.set(v.id, (ids.get(v.id) ?? new Set()).add(chunk[n].name));
    });
  }
  const out: Advisory[] = [];
  for (const id of ids.keys()) out.push(fromOsv(await labelled(fetchFn, await call(fetchFn, `${OSV}/vulns/${encodeURIComponent(id)}`, {}))));
  return out;
}

/** One program at one version, from OSV. Node.js, Python and PostgreSQL are read from its Bitnami records, which give exact version ranges. */
async function programAdvisories(fetchFn: typeof fetch, program: Program, version: string): Promise<{ advisories: Advisory[]; source: SourceUse }> {
  const osv = OSV_PROGRAMS[program];
  const v = `${osv.prefix ?? ""}${version}`;
  const body = await call(fetchFn, `${OSV}/query`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ version: v, package: { name: osv.name, ecosystem: osv.ecosystem } }) });
  const vulns: OsvVuln[] = [];
  for (const x of body.vulns ?? []) vulns.push(await labelled(fetchFn, x));
  const advisories = vulns.map(fromOsv);
  const note = advisories.length === 0 ? WEAK[program] : undefined;
  return { advisories, source: { name: "OSV", scope: `${osv.name} ${v}`, queried: 1, note } };
}

const OSV_PROGRAMS: Record<Program, { ecosystem: string; name: string; prefix?: string }> = {
  node: { ecosystem: "Bitnami", name: "node" },
  python: { ecosystem: "Bitnami", name: "python" },
  postgres: { ecosystem: "Bitnami", name: "postgresql" },
  ollama: { ecosystem: "Go", name: "github.com/ollama/ollama", prefix: "v" },
  nats: { ecosystem: "Go", name: "github.com/nats-io/nats-server/v2", prefix: "v" },
  opensearch: { ecosystem: "Maven", name: "org.opensearch:opensearch" },
};
// Where the free sources are known to be thin. A zero there says the source has no record, and is shown with this note.
const WEAK: Partial<Record<Program, string>> = {
  opensearch: "OSV lists no advisory for this version. Treat that as unknown, not as clean.",
};

export type ScanDeps = {
  fetch: typeof fetch;
  now: () => number;
  log: FastifyBaseLogger;
  file: string;
  /** The versions the programs report, and the components that are off on purpose, which are not scanned. */
  state: () => Promise<{ versions: Partial<Record<Program, string | null>>; off: Key[] }>;
};

/** Reads the file, or says why it can not be used. A broken file never breaks the page. */
export async function readScan(file: string): Promise<{ state: "ok"; data: ScanFile } | { state: "missing" } | { state: "unreadable"; code: string }> {
  // Any read error, such as a folder in place of the file or no permission, is "unreadable". It must not reject, or the page and the daily scan would fail.
  let raw: string;
  try {
    raw = await readFile(file, "utf8");
  } catch (err) {
    const code = (err as NodeJS.ErrnoException).code;
    return code === "ENOENT" ? { state: "missing" } : { state: "unreadable", code: code ?? "read_failed" };
  }
  try {
    const data = JSON.parse(raw) as ScanFile;
    if (data.schema !== 1 || typeof data.components !== "object" || data.components === null) return { state: "unreadable", code: "wrong_shape" };
    return { state: "ok", data };
  } catch {
    return { state: "unreadable", code: "not_json" };
  }
}

/** Writes to a temporary file, then renames it, so a reader sees the old file or the new one, never half of one. */
export async function writeScan(file: string, data: ScanFile) {
  await mkdir(join(file, ".."), { recursive: true });
  const tmp = `${file}.${process.pid}.tmp`;
  await writeFile(tmp, JSON.stringify(data, null, 2));
  await rename(tmp, file);
}

/** Scans every component, or only the one named, whose neighbours then stay as they were. A component that fails keeps its last good counts and records the failed attempt. */
export async function scanAll(d: ScanDeps, only?: Key): Promise<{ ok: number; failed: number }> {
  const started = d.now();
  const last = await readScan(d.file).then((r) => (r.state === "ok" ? r.data : null), () => null);
  const prior: Partial<Record<Key, Entry>> = last?.components ?? {};
  const { versions, off } = await d.state();
  const memo = new Map<string, Promise<unknown>>();
  const once = <T>(k: string, make: () => Promise<T>) => (memo.has(k) ? memo.get(k)! : (memo.set(k, make()), memo.get(k)!)) as Promise<T>;
  const components: Partial<Record<Key, Entry>> = {};
  let ok = 0, failed = 0;

  for (const key of KEYS) {
    const spec = COMPONENTS[key].cve;
    if (!spec.length) continue; // not covered: the page says why, and no count is written
    if (off.includes(key) || (only && key !== only)) { // off on purpose, or not asked for: the last counts are kept as they were
      if (prior[key]) components[key] = prior[key];
      continue;
    }
    const at = new Date(d.now()).toISOString();
    try {
      const advisories: Advisory[] = [];
      const sources: SourceUse[] = [];
      for (const s of spec) {
        if ("lock" in s) {
          const file = s.lock === "npm" ? "package-lock.json" : "ai/uv.lock";
          const pkgs = await once(`lock:${s.lock}`, async () => {
            const text = await readLock(file);
            try {
              return s.lock === "npm" ? npmPackages(text) : pythonPackages(text);
            } catch {
              throw new ScanError("inventory_unreadable", `${file} could not be parsed`);
            }
          });
          const ecosystem = s.lock === "npm" ? "npm" : "PyPI";
          const found = await once(`osv:${s.lock}`, () => osvLock(d.fetch, pkgs.map((p) => ({ ...p, ecosystem }))));
          advisories.push(...found);
          sources.push({ name: "OSV", scope: `${s.lock === "npm" ? "npm packages in package-lock.json" : "Python packages in ai/uv.lock"}`, queried: pkgs.length });
        } else {
          const version = versions[s.program];
          if (!version) throw new ScanError("version_unknown", `The ${s.program} version could not be read`);
          const r = await once(`program:${s.program}:${version}`, () => programAdvisories(d.fetch, s.program, version));
          advisories.push(...r.advisories);
          sources.push(r.source);
        }
      }
      const counts = count(advisories);
      components[key] = { scanned_at: at, counts, sources, attempt: { at, status: "ok", code: null } };
      ok += 1;
    } catch (err) {
      failed += 1;
      const code: ScanCode = err instanceof ScanError ? err.code : "scan_failed";
      d.log.warn({ event: "service.scan", component: key, outcome: "failed", code, err: err as Error });
      const old = prior[key];
      components[key] = { scanned_at: old?.scanned_at ?? null, counts: old?.counts ?? null, sources: old?.sources ?? [], attempt: { at, status: "failed", code } };
    }
  }
  await writeScan(d.file, { schema: 1, finished_at: only ? last?.finished_at ?? new Date(0).toISOString() : new Date(d.now()).toISOString(), components }); // the daily scan goes by the last full one
  d.log.info({ event: "service.scan", ...(only ? { component: only } : {}), outcome: failed ? "partial" : "ok", ms: d.now() - started, components_ok: ok, components_failed: failed });
  return { ok, failed };
}

