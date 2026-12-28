// The only service the browser talks to. It decides who the caller is, serves the library and reader state,
// and forwards search and questions to the Python service, which listens on localhost only.
import { timingSafeEqual } from "node:crypto";
import Fastify, { LogController } from "fastify";
import { account, signedIn } from "./account.ts";
import { activity } from "./activity.ts";
import { ai } from "./ai.ts";
import { add } from "./add.ts";
import { feedback } from "./feedback.ts";
import { library } from "./library.ts";
import { logSearchPlugin } from "./logsearch.ts";
import { notebooks } from "./notebooks.ts";
import { notify } from "./notify.ts";
import { startNotifications } from "./notify-jobs.ts";
import { online } from "./online.ts";
import { reader } from "./reader.ts";
import { reviews } from "./reviews.ts";
import { servicesPlugin } from "./services.ts";
import { shelves } from "./shelves.ts";
import { pool } from "./db.ts";
import { acceptId, loggerOptions, newId, QUIET, userRef } from "./log.ts";
import { usage } from "./usage.ts";

declare module "fastify" {
  interface FastifyRequest {
    user: string;
    owner: boolean;
    fullName: string;
  }
}

const allowed = (process.env.ALLOWED_USERS ?? "").split(",").map((s) => s.trim()).filter(Boolean);
const devUser = process.env.DEV_USER ?? "";
if (!allowed.length && !devUser) throw new Error("Set ALLOWED_USERS, or DEV_USER for local development");

// The first allowed user looks after the library: folders, uploads and models.
const owner = allowed[0] ?? devUser;
// The desktop app sets a key so that no other program or web page on the computer can use this server.
const localKey = Buffer.from(process.env.LOCAL_KEY ?? "");

// Every request has an id: the one the caller sent when it is well formed, otherwise a new one. It is returned in a header
// and quoted in any error, so that a reader can give it to whoever looks at the log.
const app = Fastify({ logger: loggerOptions(), logController: new LogController({ disableRequestLogging: true, requestIdLogLabel: "request_id" }), genReqId: (req) => acceptId(req.headers["x-request-id"]) ?? newId() });

// Tailscale Serve sets this header and strips any copy the client sends. It is only trustworthy
// because this server binds to localhost, so nothing else on the network can reach it.
app.decorateRequest("user", "");
app.decorateRequest("owner", false);
app.decorateRequest("fullName", "");
app.addHook("onRequest", async (req, reply) => {
  const key = Buffer.from(String(req.headers["x-local-key"] ?? ""));
  if (localKey.length && (key.length !== localKey.length || !timingSafeEqual(key, localKey))) return reply.code(403).send({ error: "Not allowed" });
  const login = String(req.headers["tailscale-user-login"] ?? "") || devUser;
  if (!login || (allowed.length && !allowed.includes(login) && login !== devUser))
    return reply.code(403).send({ error: "This Tailscale account does not have access to the library." });
  req.user = login;
  req.owner = login === owner;
  req.fullName = String(req.headers["tailscale-user-name"] ?? "") || (process.env.ACCOUNT_NAME ?? "");
  if (!(await signedIn(req))) return reply.code(401).send({ error: "Sign in to continue." });
});

app.addHook("onSend", async (req, reply, payload) => {
  reply.header("x-request-id", req.id);
  return payload;
});

// One line per request. Polled routes are left out unless they fail or are slow, and a 5xx was logged with its error.
app.addHook("onResponse", async (req, reply) => {
  const route = req.routeOptions?.url ?? "unmatched", status = reply.statusCode, ms = Math.round(reply.elapsedTime);
  if (status >= 500) return;
  if (QUIET.has(route) && status < 400) {
    if (ms > 2000) req.log.warn({ event: "request.slow", route, method: req.method, status, ms });
    return;
  }
  req.log.info({ event: "request.done", route, method: req.method, status, ms, user: userRef(req.user) });
});

app.setErrorHandler((err: Error & { statusCode?: number }, req, reply) => {
  const status = err.statusCode ?? 500;
  if (status >= 500) {
    req.log.error({ event: "request.failed", err, route: req.routeOptions?.url ?? "unmatched", method: req.method, status, code: "INTERNAL" });
    return reply.code(500).send({ error: "Something went wrong. Quote the reference when you ask for help.", code: "INTERNAL", request_id: req.id });
  }
  reply.code(status).send({ error: err.message, request_id: req.id });
});

// A bug that reaches the top is logged as one line, and the process exits so that launchd starts it again clean.
const crashed = (err: unknown, detail: string) => {
  app.log.error({ event: "process.crashed", err, detail });
  setTimeout(() => process.exit(1), 100);
};
process.on("uncaughtException", (err) => crashed(err, "uncaught exception"));
process.on("unhandledRejection", (reason) => crashed(reason, "unhandled rejection"));

// launchd and the desktop app send SIGTERM. Requests in progress get a few seconds, then the process ends anyway.
for (const signal of ["SIGTERM", "SIGINT"] as const) {
  process.once(signal, () => {
    app.log.info({ event: "service.stopping", signal });
    const force = setTimeout(() => process.exit(0), 4000);
    app.close().then(() => pool.end()).catch((err) => app.log.warn({ event: "service.close_failed", detail: String(err?.message ?? err) })).finally(() => { clearTimeout(force); process.exit(0); });
  });
}

await app.register(account, { prefix: "/api" });
await app.register(notebooks, { prefix: "/api" });
await app.register(library, { prefix: "/api" });
await app.register(reader, { prefix: "/api" });
await app.register(shelves, { prefix: "/api" });
await app.register(ai, { prefix: "/api" });
await app.register(add, { prefix: "/api" });
await app.register(activity, { prefix: "/api" });
await app.register(reviews, { prefix: "/api" });
await app.register(feedback, { prefix: "/api" });
await app.register(usage, { prefix: "/api" });
await app.register(online, { prefix: "/api" });
await app.register(notify, { prefix: "/api" });
startNotifications(app, { owner });
await app.register(servicesPlugin(), { prefix: "/api" });
await app.register(logSearchPlugin(), { prefix: "/api" });
const port = Number(process.env.API_PORT ?? 4000);
await app.listen({ host: "127.0.0.1", port });
app.log.info({ event: "service.started", pid: process.pid, port });
