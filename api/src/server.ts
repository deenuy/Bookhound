// The only service the browser talks to. It decides who the caller is, serves the library and reader state,
// and forwards search and questions to the Python service, which listens on localhost only.
import { timingSafeEqual } from "node:crypto";
import Fastify from "fastify";
import { account, signedIn } from "./account.ts";
import { activity } from "./activity.ts";
import { ai } from "./ai.ts";
import { add } from "./add.ts";
import { library } from "./library.ts";
import { notebooks } from "./notebooks.ts";
import { reader } from "./reader.ts";
import { reviews } from "./reviews.ts";
import { shelves } from "./shelves.ts";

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

const app = Fastify({ logger: { level: process.env.LOG_LEVEL ?? "warn" } });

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

app.setErrorHandler((err: Error & { statusCode?: number }, req, reply) => {
  const code = err.statusCode ?? 500;
  if (code >= 500) req.log.error(err);
  reply.code(code).send({ error: code >= 500 ? "The library service had a problem. Check the api log." : err.message });
});

await app.register(account, { prefix: "/api" });
await app.register(notebooks, { prefix: "/api" });
await app.register(library, { prefix: "/api" });
await app.register(reader, { prefix: "/api" });
await app.register(shelves, { prefix: "/api" });
await app.register(ai, { prefix: "/api" });
await app.register(add, { prefix: "/api" });
await app.register(activity, { prefix: "/api" });
await app.register(reviews, { prefix: "/api" });
await app.listen({ host: "127.0.0.1", port: Number(process.env.API_PORT ?? 4000) });
