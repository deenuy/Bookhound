// One JSON line per event, with the same fields as the Python service. Text is never logged: a question, a title or a
// path is scrubbed from every message, and a login is written only as the same short hash that the Python service uses.
import { createHash, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";

export const SERVICE = "api";
export const VERSION = (() => {
  try { return JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8")).version ?? "unknown"; } catch { return "unknown"; }
})();

// Polled every few seconds, or written on every click: logged only when they fail or are slow.
export const QUIET = new Set(["/api/ready", "/api/me", "/api/ingestion", "/api/ingestion/books", "/api/clicks", "/api/services"]);

// A file name can hold spaces, so a path runs to the end of its segment: to a quote, a bracket or a line end. Too much is removed, on purpose.
const PATH = /(?:\/Users|\/Volumes|\/private|\/home|\/tmp|\/var|\/opt|\/mnt|\/media|\/srv|\/usr|\/etc|\/Library|\/Applications|\/app|\/code|\/data|\/projects)\/[^\n'"()[\]]*|~\/[^\n'"()[\]]*/g;
// Whole URLs go with their query strings, then mail, host names, addresses and tokens. The same rules as ai/bookhound/log.py.
const URL_ = /[A-Za-z][A-Za-z0-9+.-]*:\/\/\S+/g;
const EMAIL = /[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g;
const HOST = /\b[\w-]+(?:\.[\w-]+)*\.(?:ts\.net|local|lan|internal)\b/g;
const ADDRESS = /\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b/g;
const TOKEN = /\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{24,}\b/g;
const QUOTED = /'([^']*)'|"([^"]*)"/g;
const PLAIN = /^[A-Za-z_][\w.]*$/;
const HOME = /\/Users\/[^/\s]+/g;

/** Removes what may be private from a message: paths, and quoted text unless it is a plain name such as 'TypeError'. */
export function scrub(text: unknown, limit = 300): string {
  const out = String(text).replace(URL_, "[url]").replace(PATH, "[path]").replace(QUOTED, (m, a, b) => (PLAIN.test(a ?? b) && (a ?? b).length < 60 ? m : "'...'"))
    .replace(EMAIL, "[email]").replace(HOST, "[host]").replace(ADDRESS, "[address]").replace(TOKEN, "[token]");
  return out.slice(0, limit);
}

/** One line for code that runs outside a request, such as the database pool. The same shape as the server's lines. */
export function line(level: "info" | "warn" | "error", fields: Record<string, unknown>) {
  const out = { ts: new Date().toISOString(), level, service: SERVICE, version: VERSION, ...fields };
  process.stdout.write(JSON.stringify(out, (_k, v) => (v instanceof Error ? { type: v.name, message: scrub(v.message) } : v)) + "\n");
}

/** The same short hash of a login that the Python service uses. A login is never written in a log. */
export const userRef = (login: string) => (login ? createHash("sha256").update(login).digest("hex").slice(0, 12) : "");

/** A request id is accepted from the edge when it has a safe shape, and made here otherwise. */
export const acceptId = (value: unknown): string | undefined =>
  typeof value === "string" && /^[A-Za-z0-9_-]{8,64}$/.test(value) ? value : undefined;
export const newId = () => randomBytes(6).toString("hex");

const errorFields = (err: any) => ({
  type: err?.constructor?.name ?? err?.name ?? "Error",
  message: scrub(err?.message ?? err),
  // Only the frames. The lines above them repeat the message, which can hold a title or a question.
  ...(err?.stack ? { stack: String(err.stack).split("\n").filter((l) => /^\s+at /.test(l)).join("\n").replace(HOME, "~").slice(0, 4000) } : {}),
});

/** Options for Fastify's logger. Fastify's own request lines are off, because server.ts writes one line that is shorter. */
// Typed loosely on purpose: Fastify's own logger types do not describe the hooks and serializers used here.
export function loggerOptions(): any {
  return {
    level: process.env.LOG_LEVEL ?? "info",
    messageKey: "event",
    base: { service: SERVICE, version: VERSION },
    timestamp: () => `,"ts":"${new Date().toISOString()}"`,
    formatters: { level: (label: string) => ({ level: label }) },
    // A string message becomes the event name, so that every line has one.
    hooks: { logMethod(this: any, args: any[], method: Function) {
      return method.apply(this, typeof args[0] === "string" ? [{ event: args[0] }, ...args.slice(1)] : args);
    } },
    serializers: { err: errorFields },
    redact: { paths: ["*.password", "*.token", "*.cookie", "*.authorization", "*.local_key", "*.secret"], censor: "[redacted]" },
  };
}
