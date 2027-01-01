"use client";
import { Fragment, useEffect, useState } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { Tip } from "@/components/Tip";
import { Problem, useApi } from "@/components/ui";

type Job = { key: string; state: "restarting" | "done"; outcome: string | null; code: string | null; requested_at: string; finished_at: string | null; who: string };
type Restart = { offered: boolean; refusal: string | null; note: string | null; job: Job | null };
type Counts = { critical: number; high: number; medium: number; low: number; unrated: number };
type Cve = { state: "ok" | "stale" | "failed" | "not_scanned" | "not_covered" | "unreadable" | "off"; reason?: string; counts?: Counts; scanned_at?: string | null; sources?: { name: string; scope: string; queried: number; note?: string }[]; attempt?: { at: string; status: string; code: string | null } | null };
type Row = { key: string; label: string; what: string; state: "up" | "down" | "starting" | "off" | "unknown"; checked_at: string; version?: string | null; detail?: string; needs?: string[]; started_at?: string | null; restart?: Restart; cve?: Cve };
type Plan = { started_at: string; state: "running" | "done"; steps: { key: string; state: "waiting" | "restarting" | "ok" | "failed" | "skipped" }[] };
type View = { plan?: Plan | null; owner: boolean; checked_at: string; components: Row[]; scan?: { running: { started_at: string; who: string; key: string | null } | null; file: { finished_at: string } | { state: string; code: string | null } } };

const STATE: Record<Row["state"], { icon: IconName; word: string }> = {
  up: { icon: "up", word: "Up" },
  down: { icon: "down", word: "Down" },
  starting: { icon: "recent", word: "Starting" },
  off: { icon: "pause", word: "Off" },
  unknown: { icon: "alert", word: "Unknown" },
};
const PART: Record<string, IconName> = { web: "globe", api: "braces", ai: "spark", worker: "gear", ollama: "chip", stream: "stream", mcp: "plug", postgres: "database", colima: "container", langfuse: "trace", opensearch: "search" };
const STEP: Record<Plan["steps"][number]["state"], { icon: IconName; word: string; look: string }> = {
  waiting: { icon: "recent", word: "Waiting", look: "" },
  restarting: { icon: "recent", word: "Restarting", look: "starting" },
  ok: { icon: "up", word: "Answering", look: "up" },
  failed: { icon: "down", word: "Did not come back", look: "down" },
  skipped: { icon: "pause", word: "Not restarted", look: "" },
};
const LEVELS = ["critical", "high", "medium", "low"] as const;
const WHY: Record<string, string> = {
  launchctl_failed: "launchd refused the restart. The Bookhound log has the reason.",
  command_timeout: "launchd did not answer in time. Nothing was restarted.",
  restart_timeout: "It did not come back in time. The Bookhound log has what it printed.",
  restart_failed: "The restart failed. The Bookhound log has the reason.",
};
const WAIT_LIMIT = 150_000;
const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : "");
const omit = <T,>(o: Record<string, T>, k: string) => Object.fromEntries(Object.entries(o).filter(([x]) => x !== k));

export default function Services() {
  const { data, error, reload } = useApi<View>("/services");
  const [confirm, setConfirm] = useState<string | null>(null);
  // Restarts this page asked for. "before" is the last job seen at the press, so a new job is recognised even when the connection was lost.
  const [asked, setAsked] = useState<Record<string, { before: string | null; since: number }>>({});
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [scanNote, setScanNote] = useState("");
  const [all, setAll] = useState(false), [allNote, setAllNote] = useState("");
  const busy = data?.plan?.state === "running" || !!data?.scan?.running || Object.keys(asked).length > 0 || !!data?.components.some((c) => c.restart?.job?.state === "restarting");

  // Polls while anything is moving. The api can be the thing restarting, so a failed poll just tries again.
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(reload, 2000);
    return () => clearInterval(t);
  }, [busy, reload]);

  // A restart is confirmed when launchd shows a new process and the probe answers, which the api reports as a finished job.
  useEffect(() => {
    if (!data) return;
    for (const [key, a] of Object.entries(asked)) {
      const job = data.components.find((c) => c.key === key)?.restart?.job;
      if (job?.state === "done" && job.requested_at !== a.before) {
        setAsked((s) => omit(s, key));
        setNotes((n) => ({ ...n, [key]: job.outcome === "ok" ? "Restarted." : WHY[job.code ?? ""] ?? "The restart did not finish." }));
      } else if (data.plan?.state === "done" && Date.parse(data.plan.started_at) >= a.since - 5000 && data.plan.steps.some((x) => x.key === key && x.state === "skipped")) {
        setAsked((s) => omit(s, key));
        setNotes((n) => ({ ...n, [key]: "Not restarted, because something it needs did not come back." }));
      } else if (Date.now() - a.since > WAIT_LIMIT) {
        setAsked((s) => omit(s, key));
        setNotes((n) => ({ ...n, [key]: "Still not confirmed after 2.5 minutes. Look again later, or check the Bookhound log." }));
      }
    }
  }, [data, asked]);

  async function restart(row: Row) {
    setConfirm(null);
    setNotes((n) => omit(n, row.key));
    const before = row.restart?.job?.requested_at ?? null;
    try {
      const res = await fetch(`/api/services/${row.key}/restart`, { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
      const body = await res.json().catch(() => null);
      if (!res.ok) return setNotes((n) => ({ ...n, [row.key]: body?.error ?? "The restart was not started." }));
    } catch {
      // The api may be the thing restarting, so a lost connection is expected. The page keeps asking.
    }
    setAsked((s) => ({ ...s, [row.key]: { before, since: Date.now() } }));
    reload();
  }

  async function restartAll() {
    setAll(false); setAllNote(""); setNotes({});
    try {
      const res = await fetch("/api/services/restart", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
      if (!res.ok) setAllNote((await res.json().catch(() => null))?.error ?? "The restart was not started.");
    } catch {
      setAllNote("The connection was lost. The restart may still be running.");
    }
    reload();
  }

  async function scan(key?: string) {
    setScanNote("");
    try {
      const res = await fetch("/api/services/scan", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ key }) });
      if (!res.ok) return setScanNote((await res.json().catch(() => null))?.error ?? "The scan did not start.");
    } catch {
      setScanNote("The connection was lost. The scan may still be running.");
    }
    reload();
  }

  if (!data) return <div className="services"><h1>Services</h1>{error ? <Problem text={error} /> : <p className="quiet" role="status">Checking the services.</p>}</div>;
  const owner = data.owner;
  const planning = data.plan?.state === "running";
  const name = (key: string) => data.components.find((c) => c.key === key)?.label ?? key;
  const order = ["ollama", "stream", "ai", "api", "web", "worker", "mcp"].filter((k) => data.components.find((c) => c.key === k)?.restart?.offered);
  const cols = owner ? 9 : 2;
  const file = data.scan?.file;
  // On a computer without background services no part can be restarted. That is said once, not in every row.
  const nowhere = owner && !data.components.some((c) => c.restart?.offered) ? data.components.find((c) => c.restart?.note)?.restart?.refusal : null;
  return (
    <div className="services">
      <h1>Services</h1>
      <p className="quiet">What runs on this computer and whether it answers. Up means a check got an answer, not only that a process exists. Checked {when(data.checked_at)}.</p>
      <ul className="tally" aria-label="Summary">
        {(Object.keys(STATE) as Row["state"][]).map((k) => [k, data.components.filter((c) => c.state === k).length] as const).filter(([, n]) => n).map(([k, n]) => (
          <li key={k} className={`svc ${k}`}><Icon name={STATE[k].icon} /> <b>{n}</b> {STATE[k].word.toLowerCase()}</li>
        ))}
        {owner && data.components.some((c) => c.restart?.offered) && <li className="end"><button onClick={() => setAll(!all)} aria-expanded={all} disabled={planning}><Icon name="again" /> Restart all</button></li>}
      </ul>
      {all && (
        <div className="confirm" role="group" aria-label="Confirm restart of everything">
          <p>Restarts everything Bookhound needs, one after another: {order.map((k) => name(k)).join(", ")}. Each one must answer before the next begins, and a failure stops the rest. Pages lose their connection for a few seconds. PostgreSQL, Colima, Langfuse and OpenSearch are left alone.</p>
          <button className="main" onClick={restartAll}>Restart all</button> <button onClick={() => setAll(false)}>Cancel</button>
        </div>
      )}
      <Problem text={allNote} />
      {data.plan && (
        <ol className="plan" aria-label="Progress of the restart">
          {data.plan.steps.map((s) => <li key={s.key} className={`svc ${STEP[s.state].look}`}><Icon name={STEP[s.state].icon} /> <span><b>{name(s.key)}</b> {STEP[s.state].word.toLowerCase()}</span></li>)}
        </ol>
      )}
      {error && <p className="problem" role="status">Reconnecting to the service. The page keeps trying.</p>}

      {nowhere && <p className="quiet">{nowhere}</p>}

      {/* Scan and Restart are the last columns, so a narrow screen must scroll this box rather than clip them. */}
      <div className="wide" role="region" aria-label="Services" tabIndex={0} style={{ overflowX: "auto" }}>
      <table>
        <thead>
          <tr>
            <th>Component</th><th>Status</th>
            {owner && <><th>Version</th><th>Critical</th><th>High</th><th>Medium</th><th>Low</th><th>Scan</th><th>Restart</th></>}
          </tr>
        </thead>
        <tbody>
          {data.components.map((row) => {
            const s = STATE[row.state];
            const r = row.restart;
            const pending = !!asked[row.key] || r?.job?.state === "restarting";
            return (
              <Fragment key={row.key}>
                <tr>
                  <th scope="row"><div className="part"><span className="tile" data-part={row.key}><Icon name={PART[row.key] ?? "services"} /></span><span>{row.label}<br /><small className="quiet">{row.what}</small></span></div></th>
                  <td><span className={`svc ${row.state}`}><Icon name={s.icon} /> <b>{s.word}</b></span>{row.detail && <><br /><small className="quiet">{row.detail}</small></>}</td>
                  {owner && <>
                    <td>{row.version ?? <span className="quiet">not reported</span>}</td>
                    <CveCells row={row} running={data.scan?.running ?? null} scan={() => scan(row.key)} />
                    <td>
                      {pending && <span role="status">Restarting</span>}
                      {!pending && r?.offered && <span className="act"><button onClick={() => setConfirm(row.key)} disabled={planning} aria-label={`Restart ${row.label}`}>Restart</button>
                        <Tip label={`About the last restart of ${row.label}`}>{row.started_at ? `Running since ${when(row.started_at)}.` : "It is not running."}{!!row.needs?.length && ` Needs ${row.needs.join(", ")} first.`}</Tip></span>}
                      {!pending && !r?.offered && <small className="quiet">{r?.refusal === nowhere ? "Not here" : r?.note && row.state === "off" ? "Off, so there is nothing to restart." : r?.refusal}</small>}
                      {!pending && !notes[row.key] && r?.job?.state === "done" && r.job.outcome !== "ok" && <><br /><small>{WHY[r.job.code ?? ""] ?? "The last restart did not finish."}</small></>}
                      {notes[row.key] && <><br /><small role="status">{notes[row.key]}</small></>}
                    </td>
                  </>}
                </tr>
                {owner && confirm === row.key && r?.offered && (
                  <tr><td colSpan={cols}>
                    <div className="confirm" role="group" aria-label={`Confirm restart of ${row.label}`}>
                      <p>{r.note}{!!row.needs?.length && ` It needs ${row.needs.join(", ")}. Any of these that is not answering is started first.`}</p>
                      <button className="main" onClick={() => restart(row)}>Restart {row.label}</button> <button onClick={() => setConfirm(null)}>Cancel</button>
                    </div>
                  </td></tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
      </div>

      {owner && (
        <section>
          <h2>CVE counts</h2>
          <p>
            <button onClick={() => scan()} disabled={!!data.scan?.running}>Scan all</button>{" "}
            <span className="quiet" role="status">
              {data.scan?.running ? `Scanning since ${when(data.scan.running.started_at)}.`
                : file && "finished_at" in file ? Date.parse(file.finished_at) ? `Everything was last scanned ${when(file.finished_at)}.` : "Not everything has been scanned yet."
                : file && "code" in file && file.state === "unreadable" && file.code !== "missing" ? `The scan file could not be read (${file.code ?? file.state}). Scan all to write a new one.`
                : "Not scanned yet."}
            </span>
          </p>
          {scanNote && <Problem text={scanNote} />}
          {data.components.filter((c) => c.cve?.state === "stale").map((c) => (
            <p key={c.key} className="quiet">{c.label}: the counts are from {when(c.cve?.scanned_at)}. The last attempt failed ({c.cve?.attempt?.code ?? "unknown"}), so they may be out of date.</p>
          ))}
          {data.components.filter((c) => c.cve?.sources?.some((x) => x.note)).map((c) => <p key={c.key} className="quiet">{c.label}: {c.cve!.sources!.find((x) => x.note)!.note}</p>)}
          <p className="quiet">
            A count is an advisory that names the installed version of a package or program. It is not proof that the advisory can be used against this computer.
            When the source has not given a severity yet, the note beside Scan says how many are not rated. They are never counted as low.
            All counts come from OSV.dev, matched by exact version.
            Colima and Langfuse are not covered, because no free source matches their containers.
          </p>
        </section>
      )}

      {!owner && <p className="quiet">Versions and CVE counts are shown to the owner of this library only.</p>}
    </div>
  );
}

function CveCells({ row, running, scan }: { row: Row; running: { key: string | null } | null; scan: () => void }) {
  const cve = row.cve;
  if (!cve) return <td colSpan={5} />;
  const text = cve.state === "failed" ? "Scan failed. No counts, which is not zero." : cve.state === "not_covered" ? "Not covered" : cve.state === "not_scanned" ? "Not scanned yet" : cve.state === "unreadable" ? "Scan file unreadable" : cve.state === "off" ? "Off on purpose" : "Not available";
  const fixed = cve.state === "not_covered" || row.state === "off"; // nothing here can be scanned
  const now = !!running && (running.key === null || running.key === row.key);
  return (
    <>
      {cve.counts ? LEVELS.map((k) => <td key={k} className={cve.counts![k] && (k === "critical" || k === "high") ? "count bad" : "count"} aria-label={`${k} ${cve.counts![k]}`}>{cve.counts![k]}</td>)
        : <td colSpan={fixed ? 5 : 4}><b>{text}</b>{cve.reason && <><br /><small className="quiet">{cve.reason}</small></>}</td>}
      {(!fixed || cve.counts) && (
        <td>
          <span className="act">
            {!fixed && <button onClick={scan} disabled={!!running} aria-label={`Scan ${row.label} for known vulnerabilities`}>{now ? "Scanning" : "Scan"}</button>}
            <Tip label={`About the last scan of ${row.label}`}>{cve.scanned_at ? `Last scan: ${when(cve.scanned_at)}.` : "Not scanned yet."}{!!cve.counts?.unrated && ` ${cve.counts.unrated} more not rated yet by the source.`}</Tip>
          </span>
          {cve.state === "stale" && <><br /><small>The last try failed, so these may be out of date.</small></>}
        </td>
      )}
    </>
  );
}
