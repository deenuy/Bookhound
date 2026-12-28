// Passes /api through to the Node service, so the browser and Tailscale only ever see one port.
// The address is read when the server starts, which lets the desktop app pick a free port each time.
// Every request gets an id here, so a failure found in the log can be matched to the reference a reader quotes.
import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
const DROP = ["connection", "keep-alive", "transfer-encoding", "host", "expect", "upgrade"];
const SAFE_ID = /^[A-Za-z0-9_-]{8,64}$/;
const warned = new Map<string, number>();

function reference(req: NextRequest) {
  const given = req.headers.get("x-request-id") ?? "";
  return SAFE_ID.test(given) ? given : crypto.randomUUID().replace(/-/g, "").slice(0, 12);
}

// A line for the log. Only the first two parts of the path are written, because a later part can be a collection name.
function unreachable(req: NextRequest, id: string, ms: number, err: unknown) {
  const route = req.nextUrl.pathname.split("/").slice(0, 3).join("/");
  if (Date.now() - (warned.get(route) ?? 0) < 60_000) return; // the page asks again within seconds
  warned.set(route, Date.now());
  console.warn(JSON.stringify({ ts: new Date().toISOString(), level: "warn", service: "web", event: "upstream.unreachable", component: "api",
    route, method: req.method, status: 503, code: "API_UNREACHABLE", request_id: id, ms, detail: (err as Error)?.name ?? "" }));
}

async function pass(req: NextRequest) {
  const id = reference(req), started = Date.now();
  const headers = new Headers(req.headers);
  DROP.forEach((h) => headers.delete(h));
  headers.set("x-request-id", id);
  const target = (process.env.API_URL ?? "http://127.0.0.1:4000") + req.nextUrl.pathname + req.nextUrl.search;
  try {
    const res = await fetch(target, { method: req.method, headers, body: req.body, signal: req.signal, redirect: "manual", cache: "no-store", duplex: "half" } as RequestInit);
    const out = new Headers(res.headers);
    ["connection", "keep-alive", "transfer-encoding"].forEach((h) => out.delete(h));
    out.set("x-request-id", id);
    return new Response(res.body, { status: res.status, headers: out });
  } catch (e) {
    if (req.signal.aborted) return new Response(null, { status: 499 }); // the reader left, which is not a failure
    unreachable(req, id, Date.now() - started, e);
    return Response.json({ error: "The library service is not running yet.", code: "API_UNREACHABLE", request_id: id }, { status: 503, headers: { "x-request-id": id } });
  }
}

export { pass as DELETE, pass as GET, pass as PATCH, pass as POST, pass as PUT };
