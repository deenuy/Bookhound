// Find books online. The browser asks this server, which forwards to Python. Covers are served from here, never from the internet.
// Searching only happens when the reader presses the button, and only the words they typed are sent to the sources.
import type { FastifyInstance } from "fastify";
import { forward } from "./ai.ts";

export async function online(app: FastifyInstance) {
  app.get("/online/status", forward(() => "/online/status"));
  app.post("/online/search", forward(() => "/online/search"));
  app.get<{ Params: { key: string } }>("/online/covers/:key", forward((r) => `/online/covers/${encodeURIComponent(r.params.key)}`));
}
