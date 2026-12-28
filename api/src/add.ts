// Adding documents: folders, uploads, processing progress and model setup. Only the owner may change anything here.
import { createHash } from "node:crypto";
import { createWriteStream } from "node:fs";
import { mkdir, rename, rm, stat } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, extname, join } from "node:path";
import { Transform, type Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import type { FastifyInstance, FastifyReply, FastifyRequest } from "fastify";
import { aiJson, forward } from "./ai.ts";
import { pool } from "./db.ts";
import { batchOf, fileArrived, fileFailed, sealBatch, type Batch } from "./notify.ts";

const SUPPORTED = new Set([".pdf", ".epub", ".txt", ".md", ".html", ".htm", ".eml"]);
const MAX_FILE = 2 * 1024 ** 3;
const DATA = (process.env.DATA_DIR ?? "~/.bookhound").replace(/^~(?=\/)/, homedir());

/** Keeps the folder structure of a dropped folder and nothing that could point outside it. */
export function safePath(name: string): string | null {
  const parts = name.normalize("NFC").split(/[\\/]+/).map((p) => p.replace(/[\x00-\x1f:*?"<>|]/g, " ").trim().slice(0, 150)).filter((p) => p && p !== ".");
  if (!parts.length || parts.length > 12 || parts.some((p) => p.startsWith("."))) return null;
  return SUPPORTED.has(extname(parts.at(-1)!).toLowerCase()) ? join(...parts) : null;
}

export async function add(app: FastifyInstance) {
  const ownerOnly = async (req: FastifyRequest, reply: FastifyReply) => {
    if (!req.owner) return reply.code(403).send({ error: "Only the owner of this library can add documents." });
  };

  app.get("/ingestion", async (req, reply) => {
    const res = await aiJson(req, "/ingestion");
    if (!res.ok) return reply.code(503).send({ error: "The library service is starting or has stopped.", code: "AI_UNREACHABLE", request_id: req.id });
    const data = res.data as Record<string, unknown>;
    return req.owner ? data : { ...data, folders: [] }; // paths on the owner's disk are nobody else's business
  });

  // Each file is recorded with its batch, so the bell can show one summary for the whole drop. A failure to record never fails the upload.
  const record = async (what: string, run: () => Promise<unknown>) => {
    try { await run(); } catch (e) { app.log.warn({ event: "notification.failed", job: what, code: (e as { code?: string }).code ?? "" }); }
  };
  const reasonOf = (e: unknown) => {
    const err = e as { statusCode?: number; code?: string };
    if (err.statusCode === 413) return "too_large";
    if (err.statusCode === 415) return "unsupported";
    return /PREMATURE|ABORT|RESET/i.test(err.code ?? "") ? "interrupted" : "write_failed";
  };

  // Uploads arrive as a raw stream and go straight to disk, so a large book never sits in memory.
  app.addContentTypeParser("application/octet-stream", (_req, payload, done) => done(null, payload));
  app.put<{ Querystring: { name?: string; batch?: string; n?: string; of?: string }; Body: Readable }>("/uploads", { onRequest: ownerOnly, bodyLimit: MAX_FILE }, async (req, reply) => {
    const batch: Batch = batchOf(req.query), name = req.query.name ?? "", shown = name.split(/[\\/]/).pop() || name;
    const fail = (reason: string) => record("upload", () => fileFailed(pool, req.user, batch, shown, reason));
    const safe = safePath(name);
    if (!safe) { await fail("unsupported"); return reply.code(415).send({ error: "This kind of file is not supported" }); }
    const target = join(DATA, "added", safe), part = `${target}.${process.pid}-${Date.now()}.part`;
    await mkdir(dirname(target), { recursive: true });
    let size = 0;
    const hash = createHash("sha256");
    const limit = new Transform({ transform(chunk, _enc, cb) { size += chunk.length; hash.update(chunk); cb(size > MAX_FILE ? Object.assign(new Error("This file is larger than 2 GB"), { statusCode: 413 }) : null, chunk); } });
    try {
      await pipeline(req.body, limit, createWriteStream(part));
      // Same name, different file: keep both. Identical content is recognised later by its hash.
      let free = target;
      for (let n = 2; (await stat(free).catch(() => null)) && n < 1000; n++) free = target.replace(/(\.[^.]+)$/, ` ${n}$1`);
      await rename(part, free);
    } catch (e) {
      await rm(part, { force: true });
      await fail(reasonOf(e));
      throw e;
    }
    await record("upload", () => fileArrived(pool, req.user, batch, shown, hash.digest("hex")));
    return { ok: true, batch: batch.id };
  });

  // The last file of a batch says so. Interim calls only start processing early.
  app.post<{ Body: { batch?: string; last?: boolean } }>("/uploads/done", { onRequest: ownerOnly }, async (req, reply) => {
    const b = req.body ?? {};
    if (b.last && typeof b.batch === "string") await record("upload", () => sealBatch(pool, req.user, b.batch!));
    return forward(() => "/folders/uploads")(req, reply);
  });

  const change = (path: string, to = path) => app.post(path, { onRequest: ownerOnly }, forward(() => to));
  change("/folders");
  change("/folders/remove");
  change("/ingestion/pause");
  change("/ingestion/retry");
  change("/models/download");
  app.get("/models", forward(() => "/models"));
  app.get<{ Querystring: { path?: string } }>("/folders/browse", { onRequest: ownerOnly }, forward((r) => `/folders/browse?path=${encodeURIComponent(r.query.path ?? "")}`));
}
