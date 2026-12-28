"use client";
import Link from "next/link";
import { useState } from "react";
import { Problem, useApi } from "@/components/ui";
import { api } from "@/lib";

const pct = (x: number | null | undefined) => (x == null ? "none yet" : `${Math.round(x * 100)}%`);
const ms = (x: number | null) => (x == null ? "none yet" : x < 1000 ? `${Math.round(x)} ms` : `${(x / 1000).toFixed(1)} s`);
const METRICS = ["recall@1", "recall@5", "recall@10", "mrr", "ndcg@10", "p50_ms", "p95_ms"], METHODS = ["keyword", "meaning", "hybrid"];
const STAGES = ["added", "identified", "extracted", "ready", "failed"];

export default function Quality() {
  const { data, error } = useApi<any>("/quality");
  const collections = useApi<{ name: string; ai_enabled: boolean; members: number; documents: number }[]>("/collections");
  const [problem, setProblem] = useState("");
  const suite = (n: string) => data?.evals.find((e: any) => e.suite === n);
  const r = suite("retrieval"), a = suite("answers"), d = suite("decisions"), c = suite("checker"), i = suite("identification");
  const range = (e: any, k: string) => e?.config.range?.[k] && <span className="quiet"> likely {pct(e.config.range[k][0])} to {pct(e.config.range[k][1])}</span>;
  if (!data) return <Problem text={error} />;
  const s = data.search;
  const counts = Object.fromEntries(data.stages.map((x: any) => [x.stage, x.n]));
  return (
    <div className="quality">
      <h1>Quality</h1>
      <section>
        <h2>Your searches, last 30 days</h2>
        <table><thead><tr><th>Searches</th><th>Led to a click</th><th>No results</th><th>Click rank score</th><th>Typical time</th><th>Slowest 5%</th></tr></thead>
          <tbody><tr><td>{s.searches}</td><td>{pct(s.click_rate)}</td><td>{pct(s.zero_rate)}</td><td>{s.click_mrr?.toFixed(2) ?? "none yet"}</td><td>{ms(s.p50)}</td><td>{ms(s.p95)}</td></tr></tbody></table>
        {data.missed.length > 0 && <><h3>Searches that never led to a click</h3><ul>{data.missed.map((m: any) => <li key={m.query}><Link href={`/search?q=${encodeURIComponent(m.query)}`}>{m.query}</Link>, {m.results ? `${m.results} results` : "nothing found"}</li>)}</ul></>}
      </section>
      {data.reports.length > 0 && <section>
        <h2>Documents people could not find, by cause</h2>
        <table><thead><tr><th>Cause</th><th>Reported</th><th>Fixed</th></tr></thead><tbody>{data.reports.map((x: any) => <tr key={x.cause}><th>{x.cause}</th><td>{x.reported}</td><td>{x.fixed}</td></tr>)}</tbody></table>
        <p className="quiet">The largest open cause is the next thing to work on. Run <code>bookhound eval reports</code> after a change to see which are fixed.</p>
      </section>}
      <section>
        <h2>Retrieval against reviewed questions</h2>
        {r ? <><table><thead><tr><th>Method</th>{METRICS.map((k) => <th key={k}>{k.replace("_", " ")}</th>)}</tr></thead>
          <tbody>{METHODS.map((m) => <tr key={m}><th>{m}</th>{METRICS.map((k) => { const x: number = r.metrics[m][k]; return <td key={k} className={!k.endsWith("ms") && x === Math.max(...METHODS.map((o) => r.metrics[o][k])) ? "best" : ""}>{x?.toFixed(k.endsWith("ms") ? 1 : 2)}</td>; })}</tr>)}</tbody></table>
          <p>Compared with keyword search alone, hybrid ranks the right page higher for {r.config.helped} questions and lower for {r.config.hurt.length}.</p>
          {r.config.hurt.length > 0 && <ul>{r.config.hurt.map((h: any) => <li key={h.question}>{h.question} <span className="quiet">from {h["keyword rank"]} to {h["hybrid rank"]}</span></li>)}</ul>}
          <p className="quiet">{r.config.questions} questions{r.config.range && <>, recall@5 of hybrid{range(r, "recall@5")}</>}, embeddings from {r.config.embed}, {new Date(r.created_at).toLocaleDateString()}</p></> : <p className="quiet">Run <code>bookhound eval retrieval</code> to fill this in.</p>}
      </section>
      <section>
        <h2>Answers, and what broke first when they failed</h2>
        {a ? <table><tbody>{Object.entries<any>(a.metrics).filter(([k]) => k !== "failure causes").map(([k, v]) => <tr key={k}><th>{k === "p50_ms" ? "typical time" : k}</th><td>{k === "p50_ms" ? ms(v) : pct(v)}{range(a, k)}</td></tr>)}
          {Object.entries<any>(a.metrics["failure causes"]).map(([k, v]) => <tr key={k}><th>failed at {k}</th><td>{v}</td></tr>)}</tbody></table> : <p className="quiet">Run <code>bookhound eval answers</code> to fill this in.</p>}
        <p><Link href="/review">Review answers</Link> <span className="quiet">Read what your library told you, and name what goes wrong.</span></p>
      </section>
      <section>
        <h2>Catalogue entries</h2>
        {i?.metrics.entries ? <><p>{Math.round(i.metrics["without a known fault"] * 100)}% of {i.metrics.entries.toLocaleString()} entries have no fault that code can see.</p>
          <table><thead><tr><th>Fault</th><th>Entries</th></tr></thead><tbody>{Object.entries(i.metrics.faults as Record<string, number>).map(([name, n]) => <tr key={name}><th>{name}</th><td>{n.toLocaleString()}</td></tr>)}</tbody></table>
          <p className="quiet">A person still has to read some: code can not see a wrong title that looks right.</p></>
          : <p className="quiet">Run <code>bookhound eval identification</code> to check what was worked out about each document.</p>}
      </section>
      <section>
        <h2>Can the checker be trusted?</h2>
        {c ? <table><tbody>{Object.entries<any>(c.metrics).map(([k, v]) => <tr key={k}><th>{k}</th><td>{v == null ? "none yet" : typeof v === "number" && !k.startsWith("labels") && !k.startsWith("claims") ? pct(v) : String(v)}</td></tr>)}</tbody></table>
          : <p className="quiet">Every statement in an answer is checked by a model. Run <code>bookhound eval checker</code> to compare it with your own judgement.</p>}
      </section>
      <section>
        <h2>Decision model</h2>
        {data.decisions.length > 0 && <table><thead><tr><th>Decision</th><th>Made</th><th>Settled without the LLM</th><th>Agreed with the LLM when escalated</th></tr></thead><tbody>{data.decisions.map((x: any) => <tr key={x.kind}><th>{x.kind.replace("_", " ")}</th><td>{x.n}</td><td>{pct(x.accepted)}</td><td>{pct(x.agreement)}</td></tr>)}</tbody></table>}
        {d ? <table><tbody>{Object.entries<any>(d.metrics).map(([k, v]) => <tr key={k}><th>{k}</th><td>{String(v)}</td></tr>)}</tbody></table> : <p className="quiet">Run <code>bookhound eval decisions</code> to measure its calibration.</p>}
      </section>
      <section>
        <h2>Model use, last 30 days</h2>
        <table><thead><tr><th>Step</th><th>Model</th><th>Calls</th><th>Tokens in</th><th>Tokens out</th><th>Typical time</th><th>Errors</th></tr></thead>
          <tbody>{data.usage.map((u: any) => <tr key={u.purpose + u.model}><th>{u.purpose.replace("_", " ")}</th><td>{u.model}</td><td>{u.calls.toLocaleString()}</td><td>{u.input_tokens.toLocaleString()}</td><td>{u.output_tokens.toLocaleString()}</td><td>{ms(u.p50)}</td><td>{u.errors}</td></tr>)}</tbody></table>
      </section>
      <section>
        <h2>Pipeline</h2>
        <table><thead><tr>{STAGES.map((x) => <th key={x}>{x}</th>)}</tr></thead><tbody><tr>{STAGES.map((x) => <td key={x}>{(counts[x] ?? 0).toLocaleString()}</td>)}</tr></tbody></table>
        {data.failed.length > 0 && <ul>{data.failed.map((f: any) => <li key={f.id}><Link href={`/doc/${f.id}`}>{f.title}</Link> <span className="quiet">{f.error}</span></li>)}</ul>}
      </section>
      <section>
        <h2>Collections</h2>
        <Problem text={problem || collections.error} />
        <table><thead><tr><th>Collection</th><th>Documents</th><th>Who can see it</th><th>AI</th></tr></thead><tbody>{collections.data?.map((c) => (
          <tr key={c.name}><th>{c.name}</th><td>{c.documents.toLocaleString()}</td><td>{c.members ? `${c.members} named people` : "Everyone allowed in"}</td>
            <td><label><input type="checkbox" checked={c.ai_enabled} onChange={() => {
              if (c.ai_enabled && !confirm(`Turn AI off for ${c.name}? Its vectors and AI summaries will be deleted. Keyword search keeps working.`)) return;
              api(`/collections/${encodeURIComponent(c.name)}`, { body: { ai_enabled: !c.ai_enabled } }).then(collections.reload, (e) => setProblem(e.message));
            }} /> {c.ai_enabled ? "Allowed" : "Keyword search only"}</label></td></tr>))}</tbody></table>
      </section>
    </div>
  );
}
