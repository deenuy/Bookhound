// The account: name, location, time zone, picture, an optional password and the devices that are signed in.
// Identity still comes from Tailscale or the desktop app. The password keeps other people who use the same computer or device out.
import { createHash, randomBytes, scrypt, timingSafeEqual } from "node:crypto";
import { promisify } from "node:util";
import type { FastifyInstance, FastifyReply, FastifyRequest } from "fastify";
import { aiJson } from "./ai.ts";
import { canonicalZone } from "./clock.ts";
import { rows, VISIBLE } from "./db.ts";

const COOKIE = "bh_session", DAYS = 30, TRIES = 5, PAUSE = 30_000;
// The only things that answer before sign-in: what the sign-in page itself needs.
const OPEN = new Set(["GET /api/me", "GET /api/ready", "GET /api/account/photo", "POST /api/signin", "POST /api/signout"]);

const derive = promisify(scrypt) as (password: string, salt: string, length: number) => Promise<Buffer>;
const digest = (token: string) => createHash("sha256").update(token).digest("hex");
const cookie = (req: FastifyRequest) => /(?:^|;\s*)bh_session=([\w-]+)/.exec(req.headers.cookie ?? "")?.[1];

const matches = async (password: string, stored: string) => {
  const [salt, hash] = stored.split(":");
  return timingSafeEqual(await derive(password, salt, 32), Buffer.from(hash, "hex"));
};

const state = async (req: FastifyRequest) => {
  const token = cookie(req);
  const [a] = await rows(`SELECT name, location, photo IS NOT NULL AS photo, password,
      EXISTS (SELECT 1 FROM sessions s WHERE s.user_id = a.user_id AND s.token = $2 AND s.created_at > now() - make_interval(days => ${DAYS})) AS session
    FROM accounts a WHERE user_id = $1`, [req.user, token ? digest(token) : ""]);
  return a as { name: string; location: string; photo: boolean; password: string | null; session: boolean } | undefined;
};

export async function signedIn(req: FastifyRequest): Promise<boolean> {
  if (OPEN.has(`${req.method} ${req.routeOptions.url}`)) return true;
  const a = await state(req);
  return !a?.password || a.session;
}

const setCookie = (req: FastifyRequest, reply: FastifyReply, token: string) => {
  const secure = req.headers["x-forwarded-proto"] === "https" ? "; Secure" : "";
  reply.header("set-cookie", `${COOKIE}=${token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${token ? DAYS * 86400 : 0}${secure}`);
};
/** A short name for the browser, such as "Chrome on Mac", so that a reader can tell their devices apart. */
export const deviceOf = (agent: string): string => {
  const os = /Android/.test(agent) ? "Android" : /iPhone|iPad/.test(agent) ? "iPhone" : /Mac OS X|Macintosh/.test(agent) ? "Mac" : /Windows/.test(agent) ? "Windows" : /Linux/.test(agent) ? "Linux" : "";
  const app = /Electron\//.test(agent) ? "Bookhound app" : /Edg\//.test(agent) ? "Edge" : /Firefox\//.test(agent) ? "Firefox" : /Chrome\//.test(agent) ? "Chrome" : /Safari\//.test(agent) ? "Safari" : "Browser";
  return (os ? `${app} on ${os}` : app).slice(0, 80);
};

const startSession = async (req: FastifyRequest, reply: FastifyReply) => {
  const token = randomBytes(32).toString("base64url");
  await rows(`DELETE FROM sessions WHERE created_at < now() - make_interval(days => ${DAYS})`);
  await rows(`INSERT INTO sessions (token, user_id, device) VALUES ($1, $2, $3)`, [digest(token), req.user, deviceOf(String(req.headers["user-agent"] ?? ""))]);
  setCookie(req, reply, token);
};

export async function account(app: FastifyInstance) {
  const wrong = new Map<string, { n: number; at: number }>();
  /** Throws unless the password is right. Five wrong ones in a row mean a half-minute wait. */
  const check = async (req: FastifyRequest, password: unknown, stored: string) => {
    const w = wrong.get(req.user) ?? { n: 0, at: 0 };
    if (w.n >= TRIES && Date.now() - w.at < PAUSE) throw Object.assign(new Error("Too many tries. Wait half a minute, then try again."), { statusCode: 429 });
    wrong.set(req.user, { n: w.n + 1, at: Date.now() }); // counted before the slow check, so tries can not be run side by side
    if (typeof password !== "string" || password.length > 200 || !(await matches(password, stored)))
      throw Object.assign(new Error("That password is not right."), { statusCode: 403 });
    wrong.delete(req.user);
  };

  app.get("/me", async (req) => {
    const a = await state(req);
    return { user: req.user, owner: req.owner, name: a?.name || req.fullName || req.user, location: a?.location ?? "", photo: !!a?.photo, password: !!a?.password, signed_in: !a?.password || a.session };
  });

  // HOST_LABEL names the computer that keeps the library ("the Mac mini"). It is empty on a computer that is not a server.
  const host = process.env.HOST_LABEL ?? "";

  // The Library part of the account page. The counts are the reader's own, so they show whose history this is. The collections are those the reader may see.
  app.get("/account", async (req) => {
    const [p] = await rows(`SELECT
        (SELECT count(*)::int FROM agent_runs WHERE user_id = $1) AS questions,
        (SELECT count(*)::int FROM searches WHERE user_id = $1) AS searches,
        (SELECT count(DISTINCT e.document_id)::int FROM events e JOIN documents d ON d.id = e.document_id WHERE e.user_id = $1 AND e.kind = 'read' AND ${VISIBLE}) AS books,
        (SELECT count(*)::int FROM collections WHERE members = '{}' OR $1 = ANY(members)) AS collections,
        least((SELECT min(created_at) FROM accounts WHERE user_id = $1), (SELECT min(created_at) FROM agent_runs WHERE user_id = $1),
              (SELECT min(created_at) FROM searches WHERE user_id = $1), (SELECT min(created_at) FROM events WHERE user_id = $1)) AS since`, [req.user]);
    return { ...p, computer: host };
  });

  // The devices that are signed in. The token never leaves the server, and only this device is marked.
  app.get("/account/sessions", async (req) => ({
    sessions: await rows(`SELECT device, created_at AS started, token = $2 AS current FROM sessions
      WHERE user_id = $1 AND created_at > now() - make_interval(days => ${DAYS}) ORDER BY created_at DESC`, [req.user, digest(cookie(req) ?? "")]),
  }));

  // Signs out every other device. This device stays signed in.
  app.delete("/account/sessions", async (req) => {
    const gone = await rows(`DELETE FROM sessions WHERE user_id = $1 AND token <> $2 RETURNING token`, [req.user, digest(cookie(req) ?? "")]);
    return { ok: true, signed_out: gone.length };
  });

  // For the desktop app and the page's connection line: is everything running, and where is the library kept?
  app.get("/ready", async (req, reply) => {
    const res = await aiJson(req, "/ingestion");
    if (!res.ok) return reply.code(503).send({ ok: false, host });
    const p = res.data as { waiting: number; paused: boolean; worker: string; active: unknown[] };
    return { ok: true, host, busy: p.waiting > 0 && !p.paused && p.worker !== "stopped" && p.active.length > 0 };
  });

  app.post<{ Body: { password?: string } }>("/signin", async (req, reply) => {
    const a = await state(req);
    if (a?.password) { await check(req, req.body?.password, a.password); await startSession(req, reply); }
    return { ok: true };
  });

  app.post("/signout", async (req, reply) => {
    await rows(`DELETE FROM sessions WHERE token = $1`, [digest(cookie(req) ?? "")]);
    setCookie(req, reply, "");
    return { ok: true };
  });

  const profile = async (req: FastifyRequest) => {
    const a = await state(req);
    const [p] = await rows(`SELECT prefs->>'zone' AS zone FROM notification_prefs WHERE user_id = $1`, [req.user]);
    // The zone is null until one is chosen, so that nobody is told they chose UTC
    return { login: req.user, name: a?.name || req.fullName || req.user, location: a?.location ?? "", zone: (p?.zone ?? null) as string | null, photo: !!a?.photo };
  };
  app.get("/account/profile", profile);

  // Saves the profile and answers with what is now stored. A field that is left out keeps its value. An empty location and a picture of null remove them.
  // Everything is checked before anything is written. The zone is kept with the notification settings, which use it for quiet hours and the digest.
  app.post<{ Body: { name?: string; location?: string; zone?: string; jpeg?: string | null } }>("/account/profile", { bodyLimit: 400_000 }, async (req, reply) => {
    const { name: n, location: l, zone: z, jpeg } = req.body ?? {};
    const line = (v: unknown) => (v == null ? null : String(v).replace(/\s+/g, " ").trim().slice(0, 80));
    const name = line(n), location = line(l), zone = z == null ? null : canonicalZone(String(z));
    if (name === "") return reply.code(400).send({ error: "Enter a name." });
    if (z != null && !zone) return reply.code(400).send({ error: "Choose a time zone from the list." });
    const photo = jpeg == null ? null : Buffer.from(String(jpeg), "base64");
    if (photo && (photo.length < 4 || photo.readUInt16BE(0) !== 0xffd8)) return reply.code(400).send({ error: "That picture could not be read." });
    await rows(`INSERT INTO accounts (user_id, name, location, photo) VALUES ($1, coalesce($2, ''), coalesce($3, ''), $4)
      ON CONFLICT (user_id) DO UPDATE SET name = coalesce($2, accounts.name), location = coalesce($3, accounts.location),
        photo = CASE WHEN $5 THEN $4 ELSE accounts.photo END`, [req.user, name, location, photo, jpeg !== undefined]);
    if (zone) await rows(`INSERT INTO notification_prefs (user_id, prefs) VALUES ($1, jsonb_build_object('zone', $2::text))
      ON CONFLICT (user_id) DO UPDATE SET prefs = notification_prefs.prefs || jsonb_build_object('zone', $2::text), updated_at = now()`, [req.user, zone]);
    return profile(req);
  });

  app.get("/account/photo", async (req, reply) => {
    const [a] = await rows(`SELECT photo FROM accounts WHERE user_id = $1 AND photo IS NOT NULL`, [req.user]);
    if (!a) return reply.code(404).send({ error: "No picture" });
    return reply.header("cache-control", "private, no-cache").type("image/jpeg").send(a.photo);
  });

  // An empty new password removes it. Either way every other device has to sign in again.
  app.post<{ Body: { current?: string; password?: string } }>("/account/password", async (req, reply) => {
    const a = await state(req), next = req.body?.password ?? "";
    if (a?.password) await check(req, req.body?.current, a.password);
    if (typeof next !== "string" || next.length > 200 || (next && next.length < 8)) return reply.code(400).send({ error: "Use at least 8 characters." });
    const salt = randomBytes(16).toString("hex");
    const stored = next ? `${salt}:${(await derive(next, salt, 32)).toString("hex")}` : null;
    await rows(`INSERT INTO accounts (user_id, password) VALUES ($1, $2) ON CONFLICT (user_id) DO UPDATE SET password = $2`, [req.user, stored]);
    await rows(`DELETE FROM sessions WHERE user_id = $1`, [req.user]);
    if (stored) await startSession(req, reply); else setCookie(req, reply, "");
    return { ok: true };
  });
}
