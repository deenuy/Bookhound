// What each component answers right now. "Up" means a probe got an answer, not merely that a process exists.
// Probes run in parallel, each with its own timeout, and the result is kept for a few seconds, so a busy page costs nothing extra.
import { connect } from "node:net";
import { rows } from "../db.ts";
import { API_VERSION, KEYS, type Key, type Program, URLS } from "./components.ts";
import { CommandError, type Run } from "./run.ts";

export type State = "up" | "down" | "starting" | "off" | "unknown";
export type Reading = { state: State; version: string | null; detail: string; runtime?: string | null; checked_at: string };

export type Deps = {
  fetch: typeof fetch;
  run: Run;
  query: (sql: string) => Promise<Record<string, unknown>[]>;
  localKey: string;
  now: () => number;
  timeoutMs: number;
};

export const CACHE_MS = 5000;
const CAP_MS = 2500; // a hard cap per probe, even for one that ignores its own timeout

const reason = (err: unknown) => {
  const e = err as { name?: string; cause?: { code?: string } };
  if (e?.name === "TimeoutError" || e?.name === "AbortError") return "did not answer in time";
  if (e?.cause?.code === "ECONNREFUSED") return "not running";
  return "not reachable";
};

const reading = (d: Deps, state: State, version: string | null, detail: string, runtime?: string | null): Reading =>
  ({ state, version, detail, runtime, checked_at: new Date(d.now()).toISOString() });

type Http = { error: string | null; status: number; version: string | null; runtime: string | null };

/** A probe answers when the server says yes, or asks for a sign-in. A reply without the version it always gives is another program on the same port. */
async function http(d: Deps, url: string, headers: Record<string, string>, read: (body: any) => { version?: string | null; runtime?: string | null } = () => ({})): Promise<Http> {
  let res: Response;
  try {
    res = await d.fetch(url, { headers, signal: AbortSignal.timeout(d.timeoutMs), cache: "no-store" });
  } catch (err) {
    return { error: reason(err), status: 0, version: null, runtime: null };
  }
  if (!res.ok && res.status !== 401) return { error: `answered with an error (${res.status})`, status: res.status, version: null, runtime: null };
  const body = await res.json().catch(() => null);
  const got = read(body);
  if (res.ok && !got.version && !got.runtime) return { error: "another program is answering on its port", status: res.status, version: null, runtime: null };
  return { error: null, status: res.status, version: got.version ?? null, runtime: got.runtime ?? null };
}

const tcp = (host: string, port: number, ms: number) =>
  new Promise<boolean>((resolve) => {
    const socket = connect({ host, port });
    const done = (ok: boolean) => { socket.destroy(); resolve(ok); };
    socket.setTimeout(ms, () => done(false));
    socket.once("connect", () => done(true));
    socket.once("error", () => done(false));
  });

const versionIn = (text: string) => /v?(\d+\.\d+(?:\.\d+)?)/.exec(text)?.[1] ?? null;

/** One probe, now. The restart flow uses this to see when a component answers again. */
export async function probeOne(d: Deps, key: Key, ai: { version: string | null } = { version: null }): Promise<Reading> {
  return probe(d, key, ai);
}

async function probe(d: Deps, key: Key, ai: { version: string | null }): Promise<Reading> {
  const t = (state: State, version: string | null, detail: string, runtime?: string | null) => reading(d, state, version, detail, runtime);
  switch (key) {
    case "web": {
      const r = await http(d, `${URLS.web}/healthz`, {}, (b) => ({ version: b?.version ?? null }));
      return r.error !== null ? t("down", null, r.error ?? "") : t("up", r.version, "answering");
    }
    case "api":
      return t("up", API_VERSION, "answering");
    case "ai": {
      const r = await http(d, `${URLS.ai}/health`, { "x-local-key": d.localKey }, (b) => ({ version: b?.version ?? null, runtime: b?.python ?? null }));
      return r.error !== null ? t("down", null, r.error ?? "") : t("up", r.version, "answering", r.runtime);
    }
    case "worker": {
      // The worker has no port. It writes a heartbeat to Postgres every loop, and the AI service reports how old it is.
      const r = await http(d, `${URLS.ai}/ingestion`, { "x-local-key": d.localKey, "x-user": "services" }, (b) => ({ version: null, runtime: b?.worker ?? null }));
      if (r.error !== null) return t("unknown", ai.version, `Heartbeat unreadable: the AI service ${r.error}`);
      if (r.runtime === "stopped" || !r.runtime) return t("down", ai.version, "No heartbeat in the last 30 seconds");
      return t("up", ai.version, "Heartbeat seen in the last 30 seconds");
    }
    case "ollama": {
      const r = await http(d, `${URLS.ollama}/api/version`, {}, (b) => ({ version: b?.version ?? null }));
      return r.error !== null ? t("down", null, r.error ?? "") : t("up", r.version, "answering");
    }
    case "stream": {
      if (!URLS.nats) return t("off", null, "Off on purpose: NATS_URL is not set, so clicks go straight to Postgres");
      const u = new URL(URLS.nats.replace(/^nats:/, "http:"));
      const open = await tcp(u.hostname, Number(u.port || 4222), d.timeoutMs);
      return open ? t("up", null, "Port answering") : t("down", null, "Port not answering");
    }
    case "mcp": {
      // Only the port is tried: a request without a credential would be refused, and would fill the log with refusals.
      if (!URLS.mcp) return t("off", null, "Off on purpose: MCP_SERVER is not on, so no other tool can search the library");
      const u = new URL(URLS.mcp);
      const open = await tcp(u.hostname, Number(u.port), d.timeoutMs);
      return open ? t("up", API_VERSION, "Port answering, on this computer only") : t("down", null, "Port not answering");
    }
    case "postgres": {
      try {
        const [r] = await d.query(`SELECT current_setting('server_version') AS version,
          (SELECT extversion FROM pg_extension WHERE extname = 'vector') AS vector`);
        return t("up", String(r.version), r.vector ? `pgvector ${r.vector}` : "pgvector not installed in this database");
      } catch {
        return t("down", null, "The database did not answer a query"); // the error itself is not shown to anyone
      }
    }
    case "colima": {
      try {
        const st = await d.run("colima", ["status"], { timeoutMs: d.timeoutMs });
        if (st.code !== 0) return t("down", null, "Not running");
        const v = await d.run("colima", ["version"], { timeoutMs: d.timeoutMs }).catch(() => null);
        return t("up", v ? versionIn(v.stdout) : null, "Running");
      } catch (err) {
        if (err instanceof CommandError && err.kind === "missing") return t("unknown", null, "Colima is not installed, or not on the PATH of the service");
        return t("unknown", null, "The status command did not answer in time");
      }
    }
    case "langfuse": {
      const r = await http(d, `${URLS.langfuse}/api/public/health`, {}, (b) => ({ version: b?.version ?? null }));
      return r.error !== null ? t("down", null, r.error ?? "") : t("up", r.version, "answering");
    }
    case "opensearch": {
      const r = await http(d, URLS.opensearch, {}, (b) => ({ version: b?.version?.number ?? null }));
      if (r.error === "not running") return t("off", null, "Not running. Bookhound does not need it"); // stopped is a choice, not a fault
      return r.error !== null ? t("down", null, r.error ?? "") : t("up", r.version, r.status === 401 ? "answering; sign-in required" : "answering");
    }
  }
}

/** Probes every component at once. Each one is capped, so the slowest sets the time, not the sum. */
async function probeAll(d: Deps): Promise<Map<Key, Reading>> {
  const ai = { version: null as string | null };
  const aiReading = await withCap(d, probe(d, "ai", ai));
  ai.version = aiReading.version;
  const all = await Promise.all(KEYS.filter((k) => k !== "ai").map(async (k) => [k, await withCap(d, probe(d, k, ai))] as const));
  return new Map<Key, Reading>([["ai", aiReading], ...all]);
}

async function withCap(d: Deps, p: Promise<Reading>): Promise<Reading> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const cap = new Promise<Reading>((resolve) => { timer = setTimeout(() => resolve(reading(d, "unknown", null, "The check did not finish in time")), CAP_MS); });
  try {
    return await Promise.race([p.catch((err) => reading(d, "unknown", null, `The check failed: ${(err as Error).message}`)), cap]);
  } finally {
    clearTimeout(timer);
  }
}

/** The numeric part of a version, so "17.11 (Homebrew)" becomes "17.11". A source that needs a plain number is then given one. */
const numeric = (v: string | null | undefined) => (v ? /\d+(?:\.\d+)+/.exec(v)?.[0] ?? null : null);

/** Program versions the scan needs, taken from the readings above, and the components that are off on purpose. */
export function versionsOf(map: Map<Key, Reading>): { versions: Partial<Record<Program, string | null>>; off: Key[] } {
  const v = (k: Key) => map.get(k)?.version ?? null;
  const off = KEYS.filter((k) => map.get(k)?.state === "off");
  return {
    versions: {
      node: numeric(process.version),
      python: numeric(map.get("ai")?.runtime),
      postgres: numeric(v("postgres")),
      ollama: numeric(v("ollama")),
      nats: numeric(v("stream")),
      opensearch: numeric(v("opensearch")),
    },
    off,
  };
}

let cache: { at: number; map: Map<Key, Reading> } | null = null;
let inFlight: Promise<Map<Key, Reading>> | null = null;

/** The current readings. Concurrent callers share one pass, and a pass is reused for a few seconds. */
export function collect(d: Deps): Promise<Map<Key, Reading>> {
  if (cache && d.now() - cache.at < CACHE_MS) return Promise.resolve(cache.map);
  if (!inFlight) {
    inFlight = probeAll(d)
      .then((map) => { cache = { at: d.now(), map }; return map; })
      .finally(() => { inFlight = null; });
  }
  return inFlight;
}

/** The deps the server uses. Tests build their own. */
export const liveDeps = (run: Run): Deps => ({
  fetch,
  run,
  query: (sql) => rows(sql),
  localKey: process.env.LOCAL_KEY ?? "",
  now: () => Date.now(),
  timeoutMs: 1500,
});

