"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { atDepth, DECISION_NAMES, DEFINE, DEPTHS, DEV, FAILED_AT_NAME, METHODS, METRIC_NAMES, millis, of, plural, rate, retrievalColumns, suite, when, type Quality, type Suite } from "./model";
import { Badge, Dev, Empty, Named, Stat } from "./parts";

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

/**
 * One part of the evaluation picture: its state, two to four main figures, and every other figure in a closed part.
 * With no run yet, only the empty state is shown.
 */
function Part({ id, title, state, figures, note, all, empty }: { id: string; title: string; state?: ReactNode; figures?: ReactNode; note?: ReactNode; all?: ReactNode; empty?: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="qp-part">
      <h2 id={`${id}-title`}>{title}</h2>
      {empty ?? <>
        {state && <div className="qp-state">{state}</div>}
        {figures && <dl className="qp-stats">{figures}</dl>}
        {note}
        {all && <details className="qp-all"><summary>Show all figures</summary><div className="qp-allbody">{all}</div></details>}
      </>}
    </section>
  );
}

function Retrieval({ q }: { q: Quality }) {
  const run = suite(q, "retrieval");
  if (!run) return <Part id="retrieval" title="Search, against questions" empty={<Empty title="Search has not been tested" text="The test asks every question, then checks whether the right page comes first, in the top 5, and so on, for keyword search, meaning search and both together." command={DEV.retrieval} />} />;
  const n: number = run.config.questions ?? 0, cols = retrievalColumns(run), k = Number(cols[2].key.split("@")[1]);
  const hurt: { question: string; "keyword rank": number; "hybrid rank": number }[] = run.config.hurt ?? [];
  const best = (key: string) => Math.max(...Object.keys(METHODS).map((m) => run.metrics[m]?.[key] ?? -Infinity));
  const hyb = run.metrics.hybrid ?? {};
  const range = band(run.config.range?.["recall@5"]);
  const place = (r: number) => (r > k ? `not in the top ${k}` : `rank ${r}`);
  const count = (x: number | undefined) => (x == null ? undefined : of(Math.round(x * n), n));
  return (
    <Part
      id="retrieval"
      title="Search, against questions"
      state={<><p className="quiet">{questionCount(run)}, run {when(run.created_at)}, embeddings from {run.config.embed}. <Reviewed run={run} /></p></>}
      figures={<>
        <Stat name="Right page first" value={rate(hyb["recall@1"])} sub={count(hyb["recall@1"])} note={DEFINE.rightFirst} />
        <Stat name="Right page in top 5" value={rate(hyb["recall@5"])} sub={range ? `${count(hyb["recall@5"])}, 95% range ${range}` : count(hyb["recall@5"])} note={DEFINE.rightTop5} />
        <Stat name="MRR" value={hyb.mrr == null ? "none yet" : hyb.mrr.toFixed(2)} note={DEFINE.mrr} />
        <Stat name={`nDCG@${k}`} value={hyb[`ndcg@${k}`] == null ? "none yet" : hyb[`ndcg@${k}`].toFixed(2)} note={DEFINE.ndcg} />
      </>}
      all={<>
        <div className="qp-scroll">
          <table className="qp-stack">
            <thead><tr><th scope="col">Method</th>{cols.map((c) => <th scope="col" key={c.key} className="qp-num"><Named name={c.name} note={c.note} label={`What ${c.name} means`} /></th>)}</tr></thead>
            <tbody>
              {Object.entries(METHODS).map(([m, label]) => (
                <tr key={m}>
                  <th scope="row">{label}</th>
                  {cols.map((c) => {
                    const x: number | undefined = run.metrics[m]?.[c.key];
                    const top = !c.latency && x !== undefined && x === best(c.key);
                    const text = x == null ? "none yet" : c.latency ? millis(x) : c.key.startsWith("recall@") ? `${rate(x)} (${Math.round(x * n)} of ${n})` : x.toFixed(2);
                    return <td key={c.key} className={`qp-num${top ? " best" : ""}`} data-label={c.name}>{text}</td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>Compared with keyword search alone, hybrid ranks the right page higher for {run.config.helped} questions and lower for {hurt.length}.</p>
        {hurt.length > 0 && <ul className="qp-list">{hurt.map((h) => <li key={h.question}>{h.question} <span className="quiet">from {place(h["keyword rank"])} to {place(h["hybrid rank"])}</span></li>)}</ul>}
        {run.failures.length > 0 && <>
          <h3>Questions hybrid search missed</h3>
          <p className="quiet">How far down the right page was. 1 is found within that many results, and 0 is not.</p>
          <div className="qp-scroll"><table className="qp-stack">
            <thead><tr><th scope="col">Question</th>{DEPTHS.map((d) => <th scope="col" key={d} className="qp-num">Hit rate@{d}</th>)}<th scope="col" className="qp-num">Reciprocal rank</th></tr></thead>
            <tbody>{run.failures.map((f) => { const { hits, reciprocal } = atDepth(f.rank); return <tr key={f.question}><th scope="row">{f.question}</th>
              {hits.map((h, i) => <td key={DEPTHS[i]} className="qp-num" data-label={`Hit rate@${DEPTHS[i]}`}>{f.rank === undefined ? "none yet" : h}</td>)}<td className="qp-num" data-label="Reciprocal rank">{f.rank === undefined ? "none yet" : reciprocal}</td></tr>; })}</tbody>
          </table></div>
        </>}
        <Dev><p>Run <code>uv run bookhound eval retrieval</code>. It uses only the questions a person has reviewed.</p></Dev>
      </>}
    />
  );
}

function Answers({ q }: { q: Quality }) {
  const run = suite(q, "answers");
  if (!run) return <Part id="answers" title="Answer correctness" empty={<Empty title="Answers have not been tested" text="The test asks every question to the whole agent, then blames each failure on the first step that broke. It runs every question for real, so it takes a while." command={DEV.answers} />} />;
  const m = run.metrics, ranges = run.config.range ?? {};
  const sub = (k: string) => (band(ranges[k]) ? `95% range ${band(ranges[k])}` : undefined);
  return (
    <Part
      id="answers"
      title="Answer correctness"
      state={<p className="quiet">{questionCount(run)}, run {when(run.created_at)}. <Reviewed run={run} /></p>}
      figures={<>
        <Stat name="Cites the right page" value={rate(m["cites the right page"])} sub={sub("cites the right page")} note={DEFINE.cites} />
        <Stat name="Statements supported" value={rate(m["statements supported"])} sub={`in the answers to ${questionCount(run)}`} note={DEFINE.supported} />
        <Stat name="Declines when it should" value={rate(m["declines when it should"])} sub={sub("declines when it should")} note={DEFINE.declines} />
        <Stat name="Typical time" value={millis(m.p50_ms)} />
      </>}
      note={<>
        <p className="qp-line-gap"><Link href="/review">Review answers</Link> <span className="quiet">Read what your library told you, and name what goes wrong.</span></p>
        <Dev><p>Run <code>uv run bookhound eval answers</code>. Each question is asked for real, so run it when nobody is waiting for an answer.</p></Dev>
      </>}
    />
  );
}

/** The value of one checker figure, as the table has always shown it. */
const checkerText = (k: string, v: unknown) => (v == null ? "none yet" : typeof v === "number" && !COUNTS.has(k) ? rate(v) : COUNTS.has(k) ? Number(v).toLocaleString() : String(v));

function Groundedness({ q }: { q: Quality }) {
  const run = suite(q, "checker");
  if (!run) return <Part id="checker" title="Groundedness and unsupported claims" empty={<Empty title="The checker has not been compared with your labels" text="Every statement in an answer is checked by a model. This compares that check with your own judgement on labelled statements, then corrects its rates for the mistakes it makes." command={DEV.checker} />} />;
  const entries = Object.entries<any>(run.metrics).filter(([k]) => k !== "note");
  const pick = ["supported, corrected", "likely range", "labels held out"].filter((k) => k in run.metrics);
  const name = (k: string) => METRIC_NAMES[k] ?? k;
  const note = (k: string) => (k === "supported, as reported" ? DEFINE.checkerReported : k === "supported, corrected" ? DEFINE.checkerCorrected : undefined);
  return (
    <Part
      id="checker"
      title="Groundedness and unsupported claims"
      state={<p className="quiet">Run {when(run.created_at)}. The checker is an AI, so these rates are only as good as the labels behind them.</p>}
      figures={<>{pick.map((k) => <Stat key={k} name={name(k)} value={checkerText(k, run.metrics[k])} note={note(k)} />)}</>}
      note={run.metrics.note && <p className="qp-warn">{run.metrics.note}</p>}
      all={<>
        <div className="qp-scroll">
          <table className="qp-stack">
            <tbody>
              {entries.map(([k, v]) => (
                <tr key={k}><th scope="row"><Named name={name(k)} note={note(k)} label={`What ${name(k).toLowerCase()} means`} /></th><td className="qp-num" data-label="Value">{checkerText(k, v)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <Dev><p>Run <code>uv run bookhound eval checker</code>. Its disagreements with your labels are printed by the command, one half of them only.</p></Dev>
      </>}
    />
  );
}

function Failures({ q }: { q: Quality }) {
  const run = suite(q, "answers");
  if (!run) return <Part id="failures" title="Failure classification" empty={<p className="quiet">Once the answers have been tested, this shows the step that broke first in each failure.</p>} />;
  const causes: Record<string, number> = run.metrics["failure causes"] ?? {};
  const rows = Object.entries(causes).sort((a, b) => b[1] - a[1]);
  const total = rows.reduce((a, [, n]) => a + n, 0);
  if (!rows.length) return <Part id="failures" title="Failure classification" empty={<p className="quiet">No answer in the last test failed.</p>} />;
  return (
    <Part
      id="failures"
      title="Failure classification"
      state={<p className="quiet">Of the answers in the last test, the step that broke first.</p>}
      figures={<>
        <Stat name="Answers that failed" value={total.toLocaleString()} sub={of(total, run.config.answers ?? run.config.questions ?? total)} />
        <Stat name="Most often" value={rows[0][1].toLocaleString()} sub={`${plural(rows[0][1], "question")}: ${FAILED_AT_NAME(rows[0][0]).toLowerCase()}`} />
      </>}
      all={<>
        <div className="qp-scroll">
          <table className="qp-stack">
            <thead><tr><th scope="col">The step that broke first</th><th scope="col" className="qp-num">Questions</th></tr></thead>
            <tbody>{rows.map(([cause, n]) => <tr key={cause}><th scope="row">{FAILED_AT_NAME(cause)}</th><td className="qp-num" data-label="Questions">{n.toLocaleString()}</td></tr>)}</tbody>
          </table>
        </div>
        {run.failures.length > 0 && <>
          <h3>Questions that failed</h3>
          <ul className="qp-list">{run.failures.map((f) => <li key={f.question}>{f.question} <span className="quiet">{FAILED_AT_NAME(f.cause ?? "")}</span></li>)}</ul>
        </>}
      </>}
    />
  );
}

/** How many questions or labels each test used, the reliability of each one, and the one thing not yet recorded. */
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
  const unit = (s: Suite) => (s.suite === "checker" ? "labels held out" : s.suite === "decisions" ? "labels" : s.suite === "identification" ? "entries" : "questions");
  return (
    <Part
      id="reliability"
      title="Reviewed questions and reliability"
      state={<p className="quiet">Questions count only after a person has reviewed them. Each test shows its size and its last run beside its own section above.</p>}
      figures={ran.length === 0 ? undefined : <>{ran.slice(0, 4).map((s) => <Stat key={s.suite} name={names[s.suite]} value={size(s) == null ? "not recorded" : `${size(s)!.toLocaleString()}`} sub={unit(s)} />)}</>}
      empty={ran.length === 0 ? <p className="quiet">No test has been run yet.</p> : undefined}
      all={<>
        <div className="qp-scroll">
          <table className="qp-stack">
            <thead><tr><th scope="col">Test</th><th scope="col" className="qp-num">Size</th><th scope="col">What it used</th></tr></thead>
            <tbody>{ran.map((s) => (
              <tr key={s.suite}><th scope="row">{names[s.suite]}</th><td className="qp-num" data-label="Size">{size(s) == null ? "not recorded" : size(s)!.toLocaleString()}</td><td data-label="What it used">{describe[s.suite]?.(s.config)}</td></tr>
            ))}</tbody>
          </table>
        </div>
        <p className="quiet">Each run keeps a fingerprint of its questions, and two runs are only compared when it is the same. The comparison is under <Link href="/quality?tab=scorecard">Scorecard</Link>.</p>
      </>}
    />
  );
}

function Decisions({ q }: { q: Quality }) {
  const run = suite(q, "decisions");
  const m = run?.metrics ?? {};
  const names: [string, string | undefined][] = [
    ["labels", undefined], ["accuracy at 0.5", undefined], ["brier", DEFINE.brier], ["calibration error", DEFINE.calibration], ["auroc", DEFINE.auroc],
    ["DECIDE_YES_AT", undefined], ["DECIDE_NO_AT", undefined], ["decided without the LLM", undefined], ["wrong among those", undefined], ["ms per decision", undefined],
  ];
  const text = (k: string, v: any) => (k === "ms per decision" ? `${v} ms` : k === "accuracy at 0.5" ? rate(v) : typeof v === "number" ? v.toFixed(2) : String(v));
  const figure = (k: string, note?: string) => <Stat key={k} name={METRIC_NAMES[k] ?? k} value={text(k, m[k])} note={note} />;
  if (!run) return <Part id="decisions" title="Decision model calibration" empty={<Empty title="The decision model has not been checked" text="Its probabilities are only worth acting on if they are calibrated: a 0.9 should be right nine times in ten. The check tests that on labelled claims." command={DEV.decisions} />} />;
  return (
    <Part
      id="decisions"
      title="Decision model calibration"
      state={<p className="quiet">Run {when(run.created_at)}.</p>}
      figures={<>
        {figure("brier", DEFINE.brier)}
        {figure("auroc", DEFINE.auroc)}
        {figure("calibration error", DEFINE.calibration)}
        {"decided without the LLM" in m && <Stat name="Decided without the LLM" value={String(m["decided without the LLM"]).replace(" held out", "")} sub="held out" />}
      </>}
      note={m.note && <p className="qp-warn">{m.note}</p>}
      all={<>
        {q.decisions.length > 0 && (
          <div className="qp-scroll">
            <table className="qp-stack">
              <thead><tr><th scope="col">Decision</th><th scope="col" className="qp-num">Made</th><th scope="col" className="qp-num">Settled without the LLM</th><th scope="col" className="qp-num">Agreed with the LLM when escalated</th></tr></thead>
              <tbody>{q.decisions.map((x) => (
                <tr key={x.kind}><th scope="row">{DECISION_NAMES[x.kind] ?? x.kind.replace("_", " ")}</th><td className="qp-num" data-label="Made">{x.n.toLocaleString()}</td><td className="qp-num" data-label="Settled without the LLM">{rate(x.accepted)}</td><td className="qp-num" data-label="Agreed with the LLM when escalated">{rate(x.agreement)}</td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <div className="qp-scroll">
          <table className="qp-stack">
            <tbody>{names.filter(([k]) => k in m).map(([k, note]) => (
              <tr key={k}><th scope="row"><Named name={METRIC_NAMES[k] ?? k} note={note} label={`What ${(METRIC_NAMES[k] ?? k).toLowerCase()} means`} /></th><td className="qp-num" data-label="Value">{text(k, m[k])}</td></tr>
            ))}</tbody>
          </table>
        </div>
        <Dev><p>Run <code>uv run bookhound eval decisions</code> to measure it again.</p></Dev>
      </>}
    />
  );
}

/** The parts of the evaluation picture. Each one shows its state and a few main figures; the rest sit in "Show all figures". */
export function Evaluations({ q }: { q: Quality }) {
  return (
    <div className="qp-evals">
      <Retrieval q={q} />
      <Answers q={q} />
      <Groundedness q={q} />
      <Failures q={q} />
      <Reliability q={q} />
      <Decisions q={q} />
    </div>
  );
}
