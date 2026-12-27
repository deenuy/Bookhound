// Passes /api through to the Node service, so the browser and Tailscale only ever see one port.
// The address is read when the server starts, which lets the desktop app pick a free port each time.
import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
const DROP = ["connection", "keep-alive", "transfer-encoding", "host", "expect", "upgrade"];

async function pass(req: NextRequest) {
  const headers = new Headers(req.headers);
  DROP.forEach((h) => headers.delete(h));
  const target = (process.env.API_URL ?? "http://127.0.0.1:4000") + req.nextUrl.pathname + req.nextUrl.search;
  try {
    const res = await fetch(target, { method: req.method, headers, body: req.body, signal: req.signal, redirect: "manual", cache: "no-store", duplex: "half" } as RequestInit);
    const out = new Headers(res.headers);
    ["connection", "keep-alive", "transfer-encoding"].forEach((h) => out.delete(h));
    return new Response(res.body, { status: res.status, headers: out });
  } catch (e) {
    if (req.signal.aborted) return new Response(null, { status: 499 });
    return Response.json({ error: "The library service is not running yet." }, { status: 503 });
  }
}

export { pass as DELETE, pass as GET, pass as PATCH, pass as POST, pass as PUT };
