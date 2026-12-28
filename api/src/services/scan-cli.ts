// The CVE scan as a command: npm run scan -w api. The api runs the same scan daily and on "Scan", so this is for a
// one-off run, such as after a version change. It writes the same file, atomically, and exits with 1 when any component failed.
import { join } from "node:path";
import Fastify from "fastify";
import { pool } from "../db.ts";
import { SERVICES_DIR } from "./components.ts";
import { runCommand } from "./run.ts";
import { collect, liveDeps, versionsOf } from "./status.ts";
import { scanAll } from "./scan.ts";

const app = Fastify({ logger: { level: process.env.LOG_LEVEL ?? "info" } });
await app.ready();
const deps = liveDeps(runCommand);
try {
  const result = await scanAll({
    fetch,
    now: () => Date.now(),
    log: app.log,
    file: join(SERVICES_DIR, "cve-scan.json"),
    state: async () => versionsOf(await collect(deps)),
  });
  process.exitCode = result.failed ? 1 : 0;
} catch (err) {
  app.log.error({ event: "service.scan", outcome: "failed", code: "scan_failed", err: err as Error });
  process.exitCode = 1;
} finally {
  await app.close();
  await pool.end();
}
