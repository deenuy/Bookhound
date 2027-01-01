// The Services page: what runs, what each one answers, its version and CVE counts, and two owner actions.
// Restart a component, and scan now. Non-owners see names and status words only. Versions and CVE counts help an attacker choose a target, so they stay with the owner.
// Every route here is behind the same sign-in and identity check as the rest of the api. Changes also need a JSON body, which a form on another site can not send.
import { spawn } from "node:child_process";
import { join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import type { FastifyInstance, FastifyReply, FastifyRequest } from "fastify";
import { COMPONENTS, DATA, KEYS, type Key } from "./services/components.ts";
import { ServiceError } from "./services/errors.ts";
import { collect, liveDeps, probeOne, type Deps, type State, versionsOf } from "./services/status.ts";
import { createRestarter, NOT_HERE } from "./services/restart.ts";
import { noted } from "./egress.ts";
import { runCommand, launchdInstalled, startedAt, type Run } from "./services/run.ts";
import { type Entry, readScan, scanAll, type ScanDeps } from "./services/scan.ts";

export type ServicesOptions = {
  run?: Run; fetch?: typeof fetch; now?: () => number; sleep?: (ms: number) => Promise<void>; dataDir?: string; daily?: boolean;
  query?: Deps["query"]; probeTimeoutMs?: number; localKey?: string;
  available?: (key: Key) => Promise<boolean>; cooldownMs?: number; delayMs?: number; pollMs?: number; detach?: (file: string, args: string[]) => void;
};

const DAY = 86_400_000;

/** Turns a typed error into its status and a JSON body. Anything else is a bug and goes to the global handler. */
function fail(reply: FastifyReply, err: unknown) {
  if (!(err instanceof ServiceError)) throw err;
  if (err.retryAfter) reply.header("retry-after", String(err.retryAfter));
  return reply.code(err.status).send({ error: err.message, code: err.code });
}

export function servicesPlugin(opts: ServicesOptions = {}) {
  return async function services(app: FastifyInstance) {
    const run = opts.run ?? runCommand;
    const now = opts.now ?? (() => Date.now());
    const dataDir = opts.dataDir ?? DATA;
    const scanFile = join(dataDir, "services", "cve-scan.json");
    const live = liveDeps(run);
    const deps: Deps = { ...live, now, fetch: opts.fetch ?? fetch, query: opts.query ?? live.query, timeoutMs: opts.probeTimeoutMs ?? live.timeoutMs, localKey: opts.localKey ?? live.localKey };
    const sleep = opts.sleep ?? ((ms: number) => pause(ms));
    const available = opts.available ?? (async (key: Key) => { const c = COMPONENTS[key]; return c.restart ? launchdInstalled(c.restart.label) : false; });

    const restarter = createRestarter({
      run,
      available,
      alive: async (key) => (await probeOne(deps, key)).state === "up",
      detach: opts.detach ?? ((file, args) => {
        const child = spawn(file, args, { detached: true, stdio: "ignore" });
        child.on("error", (err) => app.log.error({ event: "service.restart", outcome: "spawn_failed", err }));
        child.unref();
      }),
      sleep,
      now,
      self: process.pid,
      pollMs: opts.pollMs ?? 1000,
      cooldownMs: opts.cooldownMs ?? 30_000,
      delayMs: opts.delayMs ?? 300,
      markerFile: join(dataDir, "services", "restart.json"),
    });
    await restarter.adopt(app.log);

    // One scan at a time. The scan writes its file once at the end, so the page never reads a half-finished scan.
    let scanning: { started_at: string; who: string; key: Key | null } | null = null;
    const scanDeps = (): ScanDeps => ({
      fetch: noted(deps.fetch, (err) => app.log.warn({ event: "record.failed", component: "scan", err })), now, log: app.log, file: scanFile,
      state: async () => versionsOf(await collect(deps)),
    });
    function startScan(who: string, key: Key | null = null) {
      if (scanning) throw new ServiceError("scan_in_progress", 409, "A scan is already running. Wait for it to finish.");
      scanning = { started_at: new Date(now()).toISOString(), who, key };
      scanAll(scanDeps(), key ?? undefined)
        .catch((err) => app.log.error({ event: "service.scan", outcome: "failed", code: "scan_failed", err }))
        .finally(() => { scanning = null; });
    }
    if (opts.daily !== false) {
      const daily = async () => {
        const file = await readScan(scanFile);
        const last = file.state === "ok" ? Date.parse(file.data.finished_at) || 0 : 0;
        if (!scanning && now() - last > DAY) startScan("schedule");
      };
      setTimeout(daily, 10 * 60_000).unref(); // a few minutes after start, so a restart does not start a scan at once
      setInterval(daily, 60 * 60_000).unref();
    }

    /** The owner sees everything. Anyone else sees the names and the words up, down and so on. */
    async function view(owner: boolean) {
      const readings = await collect(deps);
      const file = await readScan(scanFile);
      const components = await Promise.all(KEYS.map(async (key) => {
        const c = COMPONENTS[key], r = readings.get(key)!;
        // While a restart is under way the component is starting, whatever the last probe said.
        const state = restarter.snapshot(key)?.state === "restarting" ? "starting" : r.state;
        const base = { key, label: c.label, what: c.what, state, checked_at: r.checked_at };
        if (!owner) return base;
        const entry = file.state === "ok" ? file.data.components[key] : undefined;
        return { ...base, version: r.version, detail: r.detail, needs: c.needs.map((n) => COMPONENTS[n].label), started_at: c.restart ? await startedAt(run, c.restart.label, now) : null, restart: await restartView(key), cve: cveView(c, entry, file.state === "unreadable" ? file.code : null, state) };
      }));
      return {
        owner,
        checked_at: new Date(now()).toISOString(),
        components,
        ...(owner ? { plan: restarter.plan(), scan: { running: scanning, file: file.state === "ok" ? { finished_at: file.data.finished_at } : { state: file.state, code: file.state === "unreadable" ? file.code : null } } } : {}),
      };
    }

    async function restartView(key: Key) {
      const c = COMPONENTS[key];
      const job = restarter.snapshot(key);
      if (!c.restart) return { offered: false, refusal: c.refusal, note: null, job };
      if (!(await available(key))) return { offered: false, refusal: NOT_HERE, note: c.restart.note, job };
      return { offered: true, refusal: null, note: c.restart.note, job };
    }

    function cveView(c: (typeof COMPONENTS)[Key], entry: Entry | undefined, unreadable: string | null, state: State) {
      if (!c.cve.length) return { state: "not_covered", reason: c.cveNote };
      if (state === "off" && !entry) return { state: "off", reason: "Off on purpose, so there is nothing to scan." };
      if (unreadable) return { state: "unreadable", reason: `The scan file could not be read (${unreadable}). Press Scan to write a new one.` };
      if (!entry) return { state: "not_scanned", reason: "Not scanned yet. Press Scan to read the advisories." };
      if (!entry.counts) return { state: "failed", reason: `The last scan failed (${entry.attempt?.code ?? "unknown"}), so there are no counts. This is not zero.`, attempt: entry.attempt };
      return { state: entry.attempt?.status === "failed" ? "stale" : "ok", counts: entry.counts, scanned_at: entry.scanned_at, sources: entry.sources, attempt: entry.attempt };
    }

    const guard = async (req: FastifyRequest, reply: FastifyReply) => {
      if (!req.owner) return reply.code(403).send({ error: "Only the owner of this library can do that.", code: "owner_only" });
      const site = req.headers["sec-fetch-site"];
      if (site && site !== "same-origin" && site !== "none") return reply.code(403).send({ error: "This request came from another site, so it was refused.", code: "cross_site" });
      if (!String(req.headers["content-type"] ?? "").startsWith("application/json")) return reply.code(415).send({ error: "Send the request as JSON.", code: "bad_request" });
    };

    app.get("/services", async (req) => view(req.owner));

    app.post<{ Params: { key: string } }>("/services/:key/restart", {
      onRequest: guard,
      schema: {
        params: { type: "object", required: ["key"], properties: { key: { type: "string", maxLength: 32 } } },
        body: { type: "object", additionalProperties: false },
      },
    }, async (req, reply) => {
      try {
        const job = await restarter.request(req.params.key, req.user, req.log);
        return reply.code(202).send({ job, plan: job ? null : restarter.plan() });
      } catch (err) {
        return fail(reply, err);
      }
    });

    app.post("/services/restart", { onRequest: guard, schema: { body: { type: "object", additionalProperties: false } } }, async (req, reply) => {
      try {
        return reply.code(202).send({ plan: await restarter.requestAll(req.user, req.log) });
      } catch (err) {
        return fail(reply, err);
      }
    });

    const scannable = KEYS.filter((k) => COMPONENTS[k].cve.length);
    app.post<{ Body: { key?: Key } }>("/services/scan", {
      onRequest: guard,
      schema: { body: { type: "object", additionalProperties: false, properties: { key: { type: "string", enum: scannable } } } },
    }, async (req, reply) => {
      try {
        startScan(req.user, req.body.key ?? null);
        return reply.code(202).send({ scanning: true });
      } catch (err) {
        return fail(reply, err);
      }
    });
  };
}
