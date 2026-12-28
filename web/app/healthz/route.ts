// The web's own answer for the Services page: that it serves, and its version. The version is already in every page's script.
export const dynamic = "force-dynamic";

export function GET() {
  return Response.json({ ok: true, version: process.env.VERSION ?? "unknown" });
}
