// Restarts one component by asking launchd to kick its agent. The request is answered first, then the work runs in the background.
// A restart is confirmed only when launchd shows a new process and the health probe answers, so "done" means the new one is serving.
// Several components restart one after another, and each must answer before the next. What a component needs comes first.
// The api can not wait for itself, so it hands the restart to a detached launchctl and records a marker; the next api start logs the result
// and carries on with the components that were still waiting.
import { mkdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import type { FastifyBaseLogger } from "fastify";
import { COMPONENTS, KEYS, RESTART_ORDER, type Key } from "./components.ts";
import { ServiceError } from "./errors.ts";
import { userRef } from "../log.ts";
import { launchTarget, LAUNCHCTL, pidOf, type Run } from "./run.ts";

export type Outcome = "ok" | "failed" | "timeout";
export type Job = { key: Key; who: string; requested_at: string; state: "restarting" | "done"; outcome: Outcome | null; finished_at: string | null; code: string | null };

export type Step = { key: Key; state: "waiting" | "restarting" | "ok" | "failed" | "skipped" };
export type Plan = { who: string; started_at: string; state: "running" | "done"; steps: Step[] };
const PLAN_LIMIT_MS = 10 * 60_000; // a plan older than this was lost, so it no longer blocks a new one

export type RestartDeps = {
  run: Run;
  available: (key: Key) => Promise<boolean>;
  alive: (key: Key) => Promise<boolean>;
  detach: (file: string, args: string[]) => void;
  sleep: (ms: number) => Promise<void>;
  now: () => number;
  self: number;
  pollMs: number;
  cooldownMs: number;
  delayMs: number;
  markerFile: string;
};

export const NOT_HERE = "Restart is not available on this computer. Bookhound runs here without background services, so stop it and start it again from the terminal.";
const BUSY = "is already restarting.";

export function createRestarter(d: RestartDeps) {
  const jobs = new Map<Key, Job>();
  const finished = new Map<Key, number>(); // when each component last finished, for the cooldown
  const running = new Map<Key, Promise<void>>();

  let plan: Plan | null = null;
  let planRun: Promise<void> = Promise.resolve();
  const planBusy = () => plan?.state === "running" && d.now() - Date.parse(plan.started_at) < PLAN_LIMIT_MS;

  const snapshot = (key: Key) => (jobs.get(key) ? { ...jobs.get(key)! } : null);

  function coolingDown(keys: Key[], what: string) {
    const wait = Math.ceil(Math.max(0, ...keys.map((k) => d.cooldownMs - (d.now() - (finished.get(k) ?? -Infinity)))) / 1000);
    if (wait > 0) throw new ServiceError("restart_cooldown", 429, `${what} restarted a moment ago. Wait ${wait} seconds, then try again.`, wait);
  }

  /** What is needed and does not answer, in the order to bring it up. A shared part, such as Postgres, is never restarted from here, so it refuses. */
  async function missing(key: Key): Promise<Key[]> {
    const wanted = new Set<Key>();
    const add = (k: Key) => COMPONENTS[k].needs.forEach((n) => { wanted.add(n); add(n); });
    add(key);
    const down: Key[] = [];
    await Promise.all([...wanted].map(async (k) => {
      if (await d.alive(k)) return;
      await d.sleep(d.pollMs); // one slow answer is not an outage
      if (!(await d.alive(k))) down.push(k);
    }));
    const shared = down.find((k) => !COMPONENTS[k].restart);
    if (shared) throw new ServiceError("needs_down", 409, `${COMPONENTS[key].label} needs ${COMPONENTS[shared].label}, which does not answer. It is shared with other projects, so start it yourself first.`);
    return RESTART_ORDER.filter((k) => down.includes(k));
  }

  /** Restarts the keys one after another. The first that does not come back stops the rest, because they would fail too. */
  async function follow(p: Plan, log: FastifyBaseLogger) {
    for (const step of p.steps) {
      if (step.state !== "waiting") continue;
      step.state = "restarting";
      const job = begin(step.key, p.who, log);
      await execute(job, log, p);
      if (job.state !== "done") return; // the api handed over, and the next one carries on from the record
      step.state = job.outcome === "ok" ? "ok" : "failed";
      if (step.state === "failed") break;
    }
    close(p, log);
  }

  function close(p: Plan, log: FastifyBaseLogger) {
    for (const s of p.steps) if (s.state === "waiting") s.state = "skipped";
    p.state = "done";
    const failed = p.steps.filter((s) => s.state !== "ok").length;
    log[failed ? "error" : "info"]({ event: "service.restart.all", outcome: failed ? "failed" : "ok", components_ok: p.steps.length - failed, components_failed: failed, ms: d.now() - Date.parse(p.started_at), user: userRef(p.who) });
  }

  function startPlan(keys: Key[], who: string, log: FastifyBaseLogger): Plan {
    const p: Plan = { who, started_at: new Date(d.now()).toISOString(), state: "running", steps: keys.map((key) => ({ key, state: "waiting" })) };
    plan = p;
    planRun = new Promise<void>((resolve) => setTimeout(resolve, d.delayMs)).then(() => follow(p, log));
    return p;
  }

  function begin(key: Key, who: string, log: FastifyBaseLogger): Job {
    const job: Job = { key, who, requested_at: new Date(d.now()).toISOString(), state: "restarting", outcome: null, finished_at: null, code: null };
    jobs.set(key, job);
    log.info({ event: "service.restart.requested", component: key, user: userRef(who) });
    return job;
  }

  /** Restarts everything Bookhound runs here, in order. */
  async function requestAll(who: string, log: FastifyBaseLogger): Promise<Plan> {
    const here = await Promise.all(RESTART_ORDER.map((k) => d.available(k)));
    const keys = RESTART_ORDER.filter((_, i) => here[i]);
    if (!keys.length) throw new ServiceError("not_available", 409, NOT_HERE);
    if (!(await d.alive("postgres"))) throw new ServiceError("needs_down", 409, "Bookhound needs PostgreSQL, which does not answer. It is shared with other projects, so start it yourself first.");
    if (planBusy() || keys.some((k) => jobs.get(k)?.state === "restarting")) throw new ServiceError("restart_in_progress", 409, "A restart is already under way. Wait for it to finish.");
    coolingDown(keys, "The services were");
    return structuredClone(startPlan(keys, who, log));
  }

  /** Checks everything that can refuse, then answers. The restart itself starts after the answer has been sent. */
  async function request(key: string, who: string, log: FastifyBaseLogger): Promise<Job | null> {
    if (!(KEYS as readonly string[]).includes(key)) throw new ServiceError("unknown_component", 404, "There is no service with that name.");
    const c = COMPONENTS[key as Key];
    if (!c.restart) throw new ServiceError("not_restartable", 409, c.refusal ?? "This service is not restarted from this page.");
    if (!(await d.available(c.key))) throw new ServiceError("not_available", 409, NOT_HERE);
    const first = await missing(c.key);
    if (planBusy()) throw new ServiceError("restart_in_progress", 409, "A restart is already under way. Wait for it to finish.");
    if (jobs.get(c.key)?.state === "restarting") throw new ServiceError("restart_in_progress", 409, `${c.label} ${BUSY}`);
    coolingDown([c.key], `${c.label} was`);
    if (first.length) { startPlan([...first, c.key], who, log); return null; } // the page follows the plan
    const job = begin(c.key, who, log);
    running.set(c.key, new Promise<void>((resolve) => setTimeout(resolve, d.delayMs)).then(() => execute(job, log)));
    return { ...job };
  }

  async function execute(job: Job, log: FastifyBaseLogger, p?: Plan) {
    const c = COMPONENTS[job.key];
    const label = c.restart!.label;
    const started = d.now();
    try {
      const before = await pidOf(d.run, label);
      if (job.key === "api") {
        await mark({ component: "api", who: job.who, requested_at: job.requested_at, before_pid: before, plan: p });
        d.detach(LAUNCHCTL, ["kickstart", "-k", launchTarget(label)]);
        log.info({ event: "service.restart", component: "api", outcome: "handed_over", user: userRef(job.who), ms: d.now() - started });
        return; // this process is about to be replaced; the new one writes the result
      }
      const out = await d.run(LAUNCHCTL, ["kickstart", "-k", launchTarget(label)], { timeoutMs: 20_000 });
      if (out.code !== 0) return finish(job, log, started, "failed", "launchctl_failed", new Error(out.stderr.trim().slice(0, 300) || `launchctl exited ${out.code}`));
      const deadline = d.now() + c.restart!.waitSeconds * 1000;
      while (d.now() < deadline) {
        await d.sleep(d.pollMs);
        const pid = await pidOf(d.run, label);
        if (pid && pid !== before && (await d.alive(c.key))) return finish(job, log, started, "ok", null);
      }
      return finish(job, log, started, "timeout", "restart_timeout");
    } catch (err) {
      const code = (err as { kind?: string }).kind === "timeout" ? "command_timeout" : "restart_failed";
      return finish(job, log, started, "failed", code, err as Error);
    }
  }

  function finish(job: Job, log: FastifyBaseLogger, started: number, outcome: Outcome, code: string | null, err?: Error) {
    const now = d.now();
    Object.assign(job, { state: "done", outcome, code, finished_at: new Date(now).toISOString() });
    finished.set(job.key, now);
    const line = { event: "service.restart", component: job.key, outcome, ms: now - started, user: userRef(job.who) };
    if (outcome === "ok") log.info(line);
    else if (err) log.error({ ...line, err });
    else log.error(line);
  }

  /** The restart's own record on disk, written before the api goes down and read when it comes back. */
  async function mark(m: { component: string; who: string; requested_at: string; before_pid: number | null; plan?: Plan }) {
    await mkdir(dirname(d.markerFile), { recursive: true });
    const tmp = `${d.markerFile}.${process.pid}.tmp`;
    await writeFile(tmp, JSON.stringify(m));
    await rename(tmp, d.markerFile);
  }

  /** Called once at start. If this api was restarted from the page, it records the outcome the old one could not. */
  async function adopt(log: FastifyBaseLogger) {
    const raw = await readFile(d.markerFile, "utf8").catch(() => null);
    if (!raw) return;
    await rm(d.markerFile, { force: true });
    let m: { component?: string; who?: string; requested_at?: string; before_pid?: number | null; plan?: Plan };
    try { m = JSON.parse(raw); } catch (err) { log.warn({ event: "service.restart", outcome: "unreadable_marker", err: err as Error }); return; }
    if (m.component !== "api") return;
    const ok = m.before_pid !== d.self; // a different process id means the agent was replaced
    const ms = d.now() - Date.parse(m.requested_at ?? "") || 0;
    const outcome: Outcome = ok ? "ok" : "failed";
    jobs.set("api", { key: "api", who: m.who ?? "", requested_at: m.requested_at ?? "", state: "done", outcome, finished_at: new Date(d.now()).toISOString(), code: ok ? null : "restart_failed" });
    finished.set("api", d.now());
    log[ok ? "info" : "error"]({ event: "service.restart", component: "api", outcome, ms, user: userRef(m.who ?? "") });

    const known = Array.isArray(m.plan?.steps) && m.plan.steps.every((s) => RESTART_ORDER.includes(s?.key)); // the file only ever names components on the list
    if (!known || !(d.now() - Date.parse(m.plan!.started_at) < PLAN_LIMIT_MS)) return;
    const p: Plan = { who: m.who ?? "", started_at: m.plan!.started_at, state: "running", steps: m.plan!.steps.map((s) => (s.key === "api" ? { key: s.key, state: ok ? "ok" : "failed" } : { key: s.key, state: s.state })) };
    plan = p;
    if (!ok) return close(p, log);
    planRun = d.sleep(2000).then(() => follow(p, log)); // by then this api answers, which the web needs
  }

  /** The status of every component's restart, as the page reads it. */
  const all = (): Job[] => [...jobs.values()].map((j) => ({ ...j }));

  const currentPlan = (): Plan | null => (plan ? { ...structuredClone(plan), state: planBusy() ? "running" : "done" } : null);

  return { request, requestAll, snapshot, all, adopt, plan: currentPlan, wait: (key: Key) => running.get(key) ?? Promise.resolve(), waitPlan: () => planRun };
}
