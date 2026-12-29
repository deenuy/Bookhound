// Find books online. The browser asks this server, which forwards to Python. Covers are served from here, never from the internet.
// Searching only happens when the reader presses the button, and only the words they typed are sent to the sources.
import type { FastifyInstance } from "fastify";
import { forward } from "./ai.ts";

const part = encodeURIComponent, number = (x: string) => Number(x) || 0;

export async function online(app: FastifyInstance) {
  app.get("/online/status", forward(() => "/online/status"));
  app.post("/online/search", forward(() => "/online/search"));
  app.get<{ Params: { folder: string; n: string } }>("/online/covers/:folder/:n", forward((r) => `/online/covers/${part(r.params.folder)}/${number(r.params.n)}`));
  app.delete<{ Params: { folder: string } }>("/online/covers/:folder", forward((r) => `/online/covers/${part(r.params.folder)}`));
  // What the reader did here: the last searches, the books they opened, and the ones saved to buy later
  app.get("/online/mine", forward(() => "/online/mine"));
  app.post<{ Params: { id: string } }>("/online/searches/:id/open", forward((r) => `/online/searches/${part(r.params.id)}/open`));
  app.delete("/online/searches", forward(() => "/online/searches"));
  app.delete<{ Params: { id: string } }>("/online/searches/:id", forward((r) => `/online/searches/${part(r.params.id)}`));
  app.post("/online/books", forward(() => "/online/books"));
  app.delete<{ Params: { id: string }; Querystring: { saved?: string } }>("/online/books/:id", forward((r) => `/online/books/${number(r.params.id)}?saved=${r.query.saved !== "false"}`));
  app.get<{ Params: { id: string } }>("/online/books/:id/cover", forward((r) => `/online/books/${number(r.params.id)}/cover`));
}
