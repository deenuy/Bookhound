"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { Tip } from "@/components/Tip";
import { DECISION_NAMES, DEFINE, DEV, FAILED_AT_NAME, METHODS, METRIC_NAMES, millis, plural, rate, readiness, retrievalColumns, suite, when, type Quality, type Suite } from "./model";
import { Badge, Dev, Empty, Stat } from "./parts";

const COUNTS = new Set(["labels to improve it", "labels held out", "claims in real answers", "labels", "labelled"]);
const questionCount = (run: Suite) => (run.config.questions === undefined ? "" : plural(run.config.questions, "question"));

/** Whether a run used questions nobody reviewed. Runs from before the flag was kept say so, and are not called reviewed. */
function Reviewed({ run }: { run: Suite }) {
  if (run.config.unreviewed === true) return <Badge tone="warn">Includes questions nobody has reviewed</Badge>;
  if (run.config.unreviewed === false) return <Badge tone="ok">Reviewed questions only</Badge>;
  return <Badge tone="warn">Review status not recorded for this run</Badge>;
}

/** A 95% range for a share, written as percentages. */
const band = (r: [number, number] | undefined) => (r ? `${rate(r[0])} to ${rate(r[1])}` : null);

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return <section id={id} aria-labelledby={`${id}-title`}><h2 id={`${id}-title`}>{title}</h2>{children}</section>;
}

function Retrieval({ q }: { q: Quality }) {
  const run = suite(q, "retrieval");
  if (!run) return <Empty title="Search has not been tested" text="The test asks every question, then checks whether the right page comes first, in the top 5, and so on, for keyword search, meaning search and both together." command={DEV.retrieval} />;
  const n: number = run.config.questions ?? 0, cols = retrievalColumns(run), k = Number(cols[2].key.split("@")[1]);
  const hurt: { question: string; "keyword rank": number; "hybrid rank": number }[] = run.config.hurt ?? [];
  const best = (key: string) => Math.max(...Object.keys(METHODS).map((m) => run.metrics[m]?.[key] ?? -Infinity));
  const found = run.metrics.hybrid?.["recall@5"];
  const range = band(run.config.range?.["recall@5"]);
  const place = (r: number) => (r > k ? `not in the top ${k}` : `rank ${r}`);
  return (
    <>
      <p className="quiet">{questionCount(run)}, run {when(run.created_at)}, embeddings from {run.config.embed}. <Reviewed run={run} /></p>
      <div className="qp-scroll">
        <table>
          <thead><tr><th scope="col">Method</th>{cols.map((c) => <th scope="col" key={c.key}>{c.name} <Tip label={`What ${c.name} means`}>{c.note}</Tip></th>)}</tr></thead>
          <tbody>
            {Object.entries(METHODS).map(([m, label]) => (
              <tr key={m}>
                <th scope="row">{label}</th>
                {cols.map((c) => {
                  const x: number | undefined = run.metrics[m]?.[c.key];
                  const top = !c.latency && x !== undefined && x === best(c.key);
                  const text = x == null ? "none yet" : c.latency ? millis(x) : c.key.startsWith("recall@") ? `${rate(x)} (${Math.round(x * n)} of ${n})` : x.toFixed(2);
                  return <td key={c.key} className={`qp-num${top ? " best" : ""}`}>{text}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>Compared with keyword search alone, hybrid ranks the right page higher for {run.config.helped} questions and lower for {hurt.length}.</p>
      {found != null && range && <p className="quiet">Hybrid finds the right page in the top 5 for {Math.round(found * n)} of {n} questions. The 95% range for that share is {range}.</p>}
      {hurt.length > 0 && <ul className="qp-list">{hurt.map((h) => <li key={h.question}>{h.question} <span className="quiet">from {place(h["keyword rank"])} to {place(h["hybrid rank"])}</span></li>)}</ul>}
      {run.failures.length > 0 && <>
        <h3>Questions hybrid search missed</h3>
        <ul className="qp-list">{run.failures.map((f) => <li key={f.question}>{f.question}</li>)}</ul>
      </>}
      <Dev><p>Run <code>uv run bookhound eval retrieval</code>. It uses only the questions a person has reviewed.</p></Dev>
    </>
  );
}

function Answers({ q }: { q: Quality }) {
  const run = suite(q, "answers");
  if (!run) return <Empty title="Answers have not been tested" text="The test asks every question to the whole agent, then blames each failure on the first step that broke. It runs every question for real, so it takes a while." command={DEV.answers} />;
  const m = run.metrics, ranges = run.config.range ?? {};
  return (
    <>
      <p className="quiet">{questionCount(run)}, run {when(run.created_at)}. <Reviewed run={run} /></p>
      <dl className="qp-stats">
        <Stat name="Cites the right page" value={rate(m["cites the right page"])} sub={band(ranges["cites the right page"]) ? `95% range ${band(ranges["cites the right page"])}` : undefined} note={DEFINE.cites} />
        <Stat name="Statements supported" value={rate(m["statements supported"])} note={DEFINE.supported} />
        <Stat name="Declines when it should" value={rate(m["declines when it should"])} sub={band(ranges["declines when it should"]) ? `95% range ${band(ranges["declines when it should"])}` : undefined} note={DEFINE.declines} />
        <Stat name="Typical time" value={millis(m.p50_ms)} />
      </dl>
      <p><Link href="/review">Review answers</Link> <span className="quiet">Read what your library told you, and name what goes wrong.</span></p>
      <Dev><p>Run <code>uv run bookhound eval answers</code>. Each question is asked for real, so run it when nobody is waiting for an answer.</p></Dev>
    </>
  );
}

function Groundedness({ q }: { q: Quality }) {
  const run = suite(q, "checker");
  if (!run) return <Empty title="The checker has not been compared with your labels" text="Every statement in an answer is checked by a model. This compares that check with your own judgement on labelled statements, then corrects its rates for the mistakes it makes." command={DEV.checker} />;
  const entries = Object.entries<any>(run.metrics).filter(([k]) => k !== "note");
  return (
    <>
      <p className="quiet">Run {when(run.created_at)}. The checker is an AI, so these rates are only as good as the labels behind them.</p>
      <div className="qp-scroll">
        <table>
          <tbody>
            {entries.map(([k, v]) => {
              const name = METRIC_NAMES[k] ?? k;
              const note = k === "supported, as reported" ? DEFINE.checkerReported : k === "supported, corrected" ? DEFINE.checkerCorrected : undefined;
              const text = v == null ? "none yet" : typeof v === "number" && !COUNTS.has(k) ? rate(v) : COUNTS.has(k) ? Number(v).toLocaleString() : String(v);
              return <tr key={k}><th scope="row">{name}{note && <> <Tip label={`What ${name.toLowerCase()} means`}>{note}</Tip></>}</th><td className="qp-num">{text}</td></tr>;
            })}
          </tbody>
        </table>
      </div>
      {run.metrics.note && <p className="qp-warn">{run.metrics.note}</p>}
      <Dev><p>Run <code>uv run bookhound eval checker</code>. Its disagreements with your labels are printed by the command, one half of them only.</p></Dev>
    </>
  );
}

function Failures({ q }: { q: Quality }) {
  const run = suite(q, "answers");
  const causes: Record<string, number> = run?.metrics["failure causes"] ?? {};
  const rows = Object.entries(causes).sort((a, b) => b[1] - a[1]);
  if (!run) return <p className="quiet">Once the answers have been tested, this shows the step that broke first in each failure.</p>;
  if (!rows.length) return <p className="quiet">No answer in the last test failed.</p>;
  return (
    <>
      <div className="qp-scroll">
        <table>
          <thead><tr><th scope="col">The step that broke first</th><th scope="col">Questions</th></tr></thead>
          <tbody>{rows.map(([cause, n]) => <tr key={cause}><th scope="row">{FAILED_AT_NAME(cause)}</th><td className="qp-num">{n.toLocaleString()}</td></tr>)}</tbody>
        </table>
      </div>
      {run.failures.length > 0 && <>
        <h3>Questions that failed</h3>
        <ul className="qp-list">{run.failures.map((f) => <li key={f.question}>{f.question} <span className="quiet">{FAILED_AT_NAME(f.cause ?? "")}</span></li>)}</ul>
      </>}
    </>
  );
}

function ReviewedQuestions({ q }: { q: Quality }) {
  const rows = readiness(q).slice(0, 2);
  return (
    <>
      <p>Questions count only after a person has reviewed them. Each run says whether any question nobody reviewed was used.</p>
      <ul className="qp-readiness">{rows.map((r) => (
        <li key={r.area}><span className="qp-text"><strong>{r.area}</strong><span className="quiet">{r.ran ? `Last run ${r.ran}${r.size ? `, ${r.size}` : ""}` : "Not run yet"}</span></span>
          {r.detail && <span className="qp-warn">{r.detail}</span>}<Badge tone={r.ready === null ? "none" : r.ready ? "ok" : "warn"}>{r.status}</Badge></li>
      ))}</ul>
      <p><Link href="/review">Review answers</Link></p>
    </>
  );
}

function Reliability({ q }: { q: Quality }) {
  const describe: Record<string, (c: Record<string, any>) => string> = {
    retrieval: (c) => `Embeddings: ${c.embed ?? "not recorded"}`,
    answers: (c) => Object.entries<string>(c.prompts ?? {}).map(([k, v]) => `${k} ${v}`).join(", ") || "Prompt versions not recorded",
    checker: (c) => `Prompt: ${c.prompt ?? "not recorded"}`,
    decisions: (c) => `Model: ${c.model ?? "not recorded"}`,
    identification: () => "Code only, no model",
  };
  const names: Record<string, string> = { retrieval: "Search, against questions", answers: "Answers, against questions", checker: "Answer checker", decisions: "Decision model", identification: "Catalogue check" };
  const size = (s: Suite) => (s.config.questions ?? s.metrics.labels ?? s.metrics["labels held out"] ?? s.metrics.entries ?? s.metrics.labelled) as number | undefined;
  const ran = q.evals.filter((s) => names[s.suite]);
  return (
    <>
      {ran.length === 0 ? <p className="quiet">No test has been run yet.</p> : (
        <div className="qp-scroll">
          <table>
            <thead><tr><th scope="col">Test</th><th scope="col">Last run</th><th scope="col">Size</th><th scope="col">What it used</th></tr></thead>
            <tbody>{ran.map((s) => (
              <tr key={s.suite}><th scope="row">{names[s.suite]}</th><td>{when(s.created_at)}</td><td className="qp-num">{size(s) == null ? "not recorded" : size(s)!.toLocaleString()}</td><td>{describe[s.suite]?.(s.config)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
      <p className="quiet">Dataset versions are not recorded yet. A result can only be compared with a run of the same questions, made at about the same time, and each run shows its own size and time.</p>
    </>
  );
}

function Decisions({ q }: { q: Quality }) {
  const run = suite(q, "decisions");
  const m = run?.metrics ?? {};
  const names: [string, string | undefined][] = [
    ["labels", undefined], ["accuracy at 0.5", undefined], ["brier", DEFINE.brier], ["calibration error", DEFINE.calibration], ["auroc", DEFINE.auroc],
    ["DECIDE_YES_AT", undefined], ["DECIDE_NO_AT", undefined], ["decided without the LLM", undefined], ["wrong among those", undefined], ["ms per decision", undefined],
  ];
  return (
    <>
      {q.decisions.length > 0 && (
        <div className="qp-scroll">
          <table>
            <thead><tr><th scope="col">Decision</th><th scope="col">Made</th><th scope="col">Settled without the LLM</th><th scope="col">Agreed with the LLM when escalated</th></tr></thead>
            <tbody>{q.decisions.map((x) => (
              <tr key={x.kind}><th scope="row">{DECISION_NAMES[x.kind] ?? x.kind.replace("_", " ")}</th><td className="qp-num">{x.n.toLocaleString()}</td><td className="qp-num">{rate(x.accepted)}</td><td className="qp-num">{rate(x.agreement)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {!run ? <Empty title="The decision model has not been checked" text="Its probabilities are only worth acting on if they are calibrated: a 0.9 should be right nine times in ten. The check tests that on labelled claims." command={DEV.decisions} /> : <>
        <p className="quiet">Run {when(run.created_at)}.</p>
        <div className="qp-scroll">
          <table>
            <tbody>{names.filter(([k]) => k in m).map(([k, note]) => {
              const v = m[k];
              const text = k === "ms per decision" ? `${v} ms` : k === "accuracy at 0.5" ? rate(v) : String(v);
              return <tr key={k}><th scope="row">{METRIC_NAMES[k] ?? k}{note && <> <Tip label={`What ${(METRIC_NAMES[k] ?? k).toLowerCase()} means`}>{note}</Tip></>}</th><td className="qp-num">{text}</td></tr>;
            })}</tbody>
          </table>
        </div>
        {m.note && <p className="qp-warn">{m.note}</p>}
        <Dev><p>Run <code>uv run bookhound eval decisions</code> to measure it again.</p></Dev>
      </>}
    </>
  );
}

/** The seven parts of the evaluation picture. Each one says what it measures, and each figure keeps its count beside it. */
export function Evaluations({ q }: { q: Quality }) {
  return (
    <div className="qp-evals">
      <Section id="retrieval" title="Retrieval effectiveness"><Retrieval q={q} /></Section>
      <Section id="answers" title="Answer correctness"><Answers q={q} /></Section>
      <Section id="checker" title="Groundedness and unsupported claims"><Groundedness q={q} /></Section>
      <Section id="failures" title="Failure classification"><Failures q={q} /></Section>
      <Section id="reviewed" title="Human-reviewed questions"><ReviewedQuestions q={q} /></Section>
      <Section id="reliability" title="Evaluation reliability"><Reliability q={q} /></Section>
      <Section id="decisions" title="Decision model calibration"><Decisions q={q} /></Section>
    </div>
  );
}
