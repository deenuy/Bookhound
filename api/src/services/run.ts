// Runs one program with a fixed file and fixed arguments. Never a shell, and nothing from a request reaches it.
// Every call has a timeout, so a stuck program can not hold the page.
import { execFile } from "node:child_process";
import { access } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";

export type Output = { code: number; stdout: string; stderr: string };
export type Run = (file: string, args: string[], opts: { timeoutMs: number }) => Promise<Output>;

/** The three ways a command can fail to answer at all. A non-zero exit is an answer, not an error. */
export class CommandError extends Error {
  kind: "timeout" | "missing";

  constructor(kind: "timeout" | "missing", message: string) {
    super(message);
    this.name = "CommandError";
    this.kind = kind;
  }
}

export const runCommand: Run = (file, args, { timeoutMs }) =>
  new Promise((resolve, reject) => {
    execFile(file, args, { timeout: timeoutMs, windowsHide: true, maxBuffer: 256 * 1024 }, (err, stdout, stderr) => {
      if (!err) return resolve({ code: 0, stdout: String(stdout), stderr: String(stderr) });
      if (err.killed) return reject(new CommandError("timeout", `${file} did not finish in ${timeoutMs} ms`));
      if (typeof err.code === "number") return resolve({ code: err.code, stdout: String(stdout), stderr: String(stderr) });
      reject(new CommandError(err.code === "ENOENT" ? "missing" : "timeout", `${file}: ${err.message}`));
    });
  });

// launchd: the user's agents live in the gui domain of the account that runs the api.
export const LAUNCHCTL = "/bin/launchctl";
export const launchTarget = (label: string) => `gui/${process.getuid?.() ?? 0}/${label}`;

/** The process id launchd has for a running agent, or null when it is not running or not loaded. */
export async function pidOf(run: Run, label: string): Promise<number | null> {
  try {
    const out = await run(LAUNCHCTL, ["print", launchTarget(label)], { timeoutMs: 3000 });
    if (out.code !== 0) return null;
    const m = /\bpid = (\d+)/.exec(out.stdout);
    return m ? Number(m[1]) : null;
  } catch {
    return null;
  }
}

/** A restart is offered only where launchd runs the agent: macOS with the agent's plist in place. */
export async function launchdInstalled(label: string): Promise<boolean> {
  if (process.platform !== "darwin") return false;
  return access(join(homedir(), "Library", "LaunchAgents", `${label}.plist`)).then(() => true, () => false);
}

const starts = new Map<number, string>(); // by process id, so ps runs once for each process

/** When the running process of an agent started, which is its last restart whoever asked for it. Null when it is not running. */
export async function startedAt(run: Run, label: string, now: () => number): Promise<string | null> {
  const pid = await pidOf(run, label);
  if (!pid) return null;
  if (!starts.has(pid)) {
    const out = await run("/bin/ps", ["-o", "etime=", "-p", String(pid)], { timeoutMs: 3000 }).catch(() => null);
    const m = /^(?:(?:(\d+)-)?(\d+):)?(\d+):(\d+)$/.exec(out?.stdout.trim() ?? ""); // [[days-]hours:]minutes:seconds
    if (!m) return null;
    const [days, hours, minutes, seconds] = m.slice(1).map((x) => Number(x ?? 0));
    starts.set(pid, new Date(now() - (((days * 24 + hours) * 60 + minutes) * 60 + seconds) * 1000).toISOString());
  }
  return starts.get(pid)!;
}
