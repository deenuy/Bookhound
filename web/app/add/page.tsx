"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { KINDS, upload, useUpload } from "@/adding";
import { useProgress } from "@/components/Drop";
import { Problem, Type, useApi, useHost } from "@/components/ui";
import { api, remote } from "@/lib";

const DOING: Record<string, string> = { added: "Reading the first pages of", identified: "Reading", extracted: "Indexing" };
const FOLDER: Record<string, string> = { waiting: "Waiting to be scanned", scanning: "Scanning", watching: "Watching for new files", missing: "Not found. The drive may be disconnected" };

export default function Add() {
  const { data: p, error, reload } = useProgress();
  const me = useApi<{ owner: boolean }>("/me");
  const up = useUpload();
  const picker = useRef<HTMLInputElement>(null);
  const [browsing, setBrowsing] = useState(false);
  const [problem, setProblem] = useState("");
  const act = (path: string, body: unknown = {}) => api(path, { method: "POST", body }).then(() => { setProblem(""); reload(); }, (e) => setProblem(e.message));
  async function choose() {
    // The native picker only sees this computer. A library on another computer is chosen with the browser below.
    if (!window.bookhound || window.bookhound.remote) return setBrowsing((b) => !b);
    const path = await window.bookhound.chooseFolder();
    if (path) await act("/folders", { path });
  }
  const c = p?.counts ?? {}, total = p?.total ?? 0, ready = c.ready ?? 0, failed = c.failed ?? 0;
  if (me.data && !me.data.owner) return <div className="adding"><h1>Add documents</h1><p className="empty">Only the owner of this library can add documents.</p></div>;
  return (
    <div className="adding">
      <h1>Add documents</h1>
      <Problem text={error || problem} />
      <section className="dropzone">
        <p>Drop files or whole folders anywhere in this window.</p>
        <p className="quiet">PDF, EPUB, web pages, text and saved email. Your files are never changed.</p>
        <div><button className="main" onClick={choose}>Choose a folder</button><button onClick={() => picker.current?.click()}>Choose files</button></div>
        <input ref={picker} type="file" multiple hidden accept={KINDS.join(",")} onChange={(e) => { void upload([...(e.target.files ?? [])].map((file) => ({ file, name: file.name }))).then(reload); e.target.value = ""; }} />
        {browsing && <Browse onAdd={(path) => act("/folders", { path }).then(() => setBrowsing(false))} />}
        {up && up.done < up.total && <Bar label={`Copying ${up.name}`} done={up.done} total={up.total} />}
        {up && up.done === up.total && (up.total > 0 || up.skipped > 0) && <p className="quiet">{up.total > 0 && `${count(up.total - (up.error ? Number.parseInt(up.error) || 0 : 0), "file")} copied. `}{up.skipped > 0 && `${up.skipped} skipped because their type is not supported.`}</p>}
        <Problem text={up?.error ?? ""} />
      </section>

      <Models />

      {p && total > 0 && (
        <section>
          <h2>Progress</h2>
          <Bar label={ready + failed === total ? "Everything is ready" : `${ready.toLocaleString()} of ${total.toLocaleString()} ready to search by meaning`} done={ready} total={total - failed} />
          <dl className="stages">
            <div><dt>Found</dt><dd>{total.toLocaleString()}</dd></div>
            <div><dt>Identified</dt><dd>{(total - (c.added ?? 0) - failed).toLocaleString()}</dd></div>
            <div><dt>Text read</dt><dd>{((c.extracted ?? 0) + ready).toLocaleString()}</dd></div>
            <div><dt>Ready</dt><dd>{ready.toLocaleString()}</dd></div>
          </dl>
          {p.waiting > 0 && <p className="now" aria-live="polite">{
            p.worker === "stopped" ? "The background worker is not running, so nothing is being processed."
              : p.worker === "waiting for models" ? "Waiting for the models above."
              : p.paused ? "Paused."
              : p.active[0] ? <>{DOING[p.active[0].stage]} <Link href={`/doc/${p.active[0].id}`}>{p.active[0].title}</Link>{p.active[0].page_count > 0 && `, ${p.active[0].page_count} ${p.active[0].page_count === 1 ? "page" : "pages"}`}</> : p.making_room ? "Waiting while you ask questions. It goes on three minutes after the last answer." : "Working"}
            {p.eta_seconds != null && !p.paused && <span className="quiet"> About {wait(p.eta_seconds)} of work left.</span>}</p>}
          {(p.waiting > 0 || p.paused) && <button onClick={() => act("/ingestion/pause", { paused: !p.paused })}>{p.paused ? "Resume" : "Pause"}</button>}
          {p.recent.length > 0 && <ul className="recent">{p.recent.map((d) => <li key={d.id}><Link href={`/doc/${d.id}`}>{d.title}</Link> <Type of={d.doc_type} /></li>)}</ul>}
        </section>
      )}

      {!!p?.problems.length && (
        <section>
          <h2>Needs attention</h2>
          <ul className="issues">{p.problems.map((x) => <li key={x.error}><p>{x.error}</p><p className="quiet">{x.titles.join(", ")}{x.n > x.titles.length && ` and ${x.n - x.titles.length} more`}</p></li>)}</ul>
          <button onClick={() => act("/ingestion/retry")}>Try these again</button>
        </section>
      )}

      {!!p?.incomplete.length && (
        <section>
          <h2>Ready, but not complete</h2>
          <p className="quiet">You can search these. Something was missing when their pages were checked.</p>
          <ul className="issues">{p.incomplete.map((d) => <li key={d.id}><p><Link href={`/doc/${d.id}`}>{d.title}</Link></p><p className="quiet">{d.faults.map((f) => FAULT[f] ?? f).join(", ")}</p></li>)}</ul>
        </section>
      )}

      {!!p?.folders.length && (
        <section>
          <h2>Folders</h2>
          <ul className="folders">{p.folders.map((f) => (
            <li key={f.path}><div><p>{f.label === "Added files" ? "Files you dropped or chose" : f.path}</p><p className="quiet">{FOLDER[f.status]}{f.files > 0 && `, ${count(f.files, "file")}`}</p>{notRead(f.skipped) && <p className="quiet">{notRead(f.skipped)}</p>}</div>
              <button onClick={() => confirm(`Remove ${f.label === "Added files" ? "these files" : f.path} from your library?\n\nIts documents, highlights and notes leave Bookhound. The files on disk stay where they are.`) && act("/folders/remove", { path: f.path })}>Remove</button></li>))}</ul>
        </section>
      )}
    </div>
  );
}

// The names come from LEAST in ai/bookhound/ingestion/check.py
const FAULT: Record<string, string> = {
  "pages with text": "many pages have no text", "words kept": "some words are missing", "layout kept": "code or tables lost lines", readable: "some letters could not be read",
  "with a vector": "part of it can not be found by meaning", "no passage": "no text to search", "a passage is too long": "a passage is too long",
};
/** Files of a kind that Bookhound can not read, so that nobody waits for them. Pictures and the like are left out. */
const notRead = (skipped: Record<string, number>) => {
  const kinds = Object.entries(skipped).filter(([k]) => k !== "other" && k !== "unreadable").map(([k, n]) => `${n.toLocaleString()} ${k}`);
  return [kinds.length ? `Not read, because Bookhound can not read this kind of file: ${kinds.join(", ")}.` : "", skipped.unreadable ? `${count(skipped.unreadable, "file")} could not be opened.` : ""].filter(Boolean).join(" ");
};
const count = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const wait = (s: number) => (s < 90 ? "a minute" : s < 5400 ? `${Math.round(s / 60)} minutes` : s < 172800 ? `${Math.round(s / 3600)} hours` : `${Math.round(s / 86400)} days`);

function Bar({ label, done, total }: { label: string; done: number; total: number }) {
  return <div className="bar-line"><p>{label}</p><progress value={done} max={Math.max(total, 1)} aria-label={label} /></div>;
}

/** Folder chooser for a browser. The folders are on the computer that runs Bookhound, not on this device. */
function Browse({ onAdd }: { onAdd: (path: string) => void }) {
  const [at, setAt] = useState("");
  const { data, error } = useApi<{ path: string; parent: string | null; folders: string[] }>(`/folders/browse?path=${encodeURIComponent(at)}`);
  return (
    <div className="chooser">
      <Problem text={error} />
      {data && <><p>{data.path}</p>
        <ul>{data.parent && <li><button onClick={() => setAt(data.parent!)}>Up one level</button></li>}{data.folders.map((f) => <li key={f}><button onClick={() => setAt(`${data.path}/${f}`)}>{f}</button></li>)}</ul>
        {data.parent && <button className="main" onClick={() => onAdd(data.path)}>Add this folder</button>}</>}
      <form onSubmit={(e) => { e.preventDefault(); onAdd(String(new FormData(e.currentTarget).get("path"))); }}><input name="path" required placeholder="Or type a full path" aria-label="Full path" /><button>Add</button></form>
    </div>
  );
}

type Status = { ready: boolean; server: boolean; can_download: boolean; offline: boolean; models: { name: string; use: string; installed: boolean }[] };

/** Shown until every model is there. After that there is nothing to say about models. */
function Models() {
  const host = useHost();
  const { data, error, reload } = useApi<Status>("/models");
  const [step, setStep] = useState<{ model?: string; done?: number; total?: number } | null>(null);
  const [problem, setProblem] = useState("");
  const missing = data && !data.offline && data.models.some((m) => !m.installed);
  useEffect(() => { if (missing && !step) { const t = setInterval(reload, 5000); return () => clearInterval(t); } }, [missing, step, reload]);
  async function download() {
    setProblem("");
    setStep({});
    try {
      const res = await fetch("/api/models/download", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
      if (!res.ok || !res.body) throw new Error("The download could not start.");
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        const parts = (buf += value).split("\n\n");
        buf = parts.pop()!;
        for (const x of parts) { const e = JSON.parse(x.slice(6)); if (e.error) throw new Error(e.error); setStep(e); }
      }
    } catch (e) { setProblem(`${(e as Error).message} Start again to continue where it stopped.`); }
    setStep(null);
    reload();
  }
  if (error) return <Problem text={error} />;
  if (!data || !missing) return null;
  return (
    <section className="models">
      <h2>Models</h2>
      {!data.server ? <>
        <p>Bookhound runs its AI on {host} with Ollama, which is not running there. {remote() ? "Start Ollama on that computer" : "Install it and open it once"}, and this page will continue by itself.</p>
        {!remote() && <a className="button main" href="https://ollama.com/download" target="_blank" rel="noreferrer">Get Ollama</a>}
      </> : <>
        <p>These run on {host}. Your documents are not sent anywhere.</p>
        <ul>{data.models.map((m) => <li key={m.name}><span>{m.name}</span><span className="quiet">{m.use}</span><span>{m.installed ? "Installed" : step?.model === m.name && step.total ? `${Math.round((step.done! / step.total) * 100)}%` : "Missing"}</span></li>)}</ul>
        {data.can_download && <button className="main" disabled={!!step} onClick={download}>{step ? "Downloading" : "Download models"}</button>}
      </>}
      <Problem text={problem} />
    </section>
  );
}
