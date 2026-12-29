"use client";
import { useState } from "react";
import { Problem, useApi } from "@/components/ui";
import {
  BESIDE, BOX, PANELS, METHODS, METHOD_WORDS, changes, dateText, dodge, rows, series, ticksOf, tip, timeScale, valueScale, verdict,
  type Measure, type Method, type ProgressData, type ProgressRun, type Shown,
} from "./progress-model";

// Drawn in SVG, with no library and nothing from the internet. Colours and line styles come from the tokens in globals.css, and each
// method has its own line pattern as well as its own colour, so the three can be told apart in print and by people who do not see colour.
const ORDER: Method[] = ["keyword", "meaning", "hybrid"];
const GRID = [0, 0.25, 0.5, 0.75, 1];

/** The section on the Search tab: one panel for each measure, a sentence that states the result, the table with every number, and the method. */
export function SearchProgress() {
  const { data, error } = useApi<ProgressData>("/quality/progress");
  return (
    <section id="search-progress" aria-labelledby="qp-progress" className="qp-progress">
      <h2 id="qp-progress">Search quality over time</h2>
      {!data ? (error ? <Problem text={error} /> : <p className="quiet" role="status">Loading the runs…</p>) : <Progress runs={data.runs} />}
    </section>
  );
}

function Progress({ runs }: { runs: ProgressRun[] }) {
  if (runs.length === 0) {
    return (
      <div className="qp-empty">
        <h3>Nothing has been measured yet</h3>
        <p className="quiet">The search test asks the same questions of the same books every time, so a change in search shows up as a change in the chart. The first run makes the test set from the indexes at the back of the books, and keeps it.</p>
        <p>To make the first run, open a terminal in the ai folder of the repository, on the computer that holds the library, and run:</p>
        <pre><code>uv run bookhound eval progress</code></pre>
      </div>
    );
  }
  const latest = runs[runs.length - 1];
  return (
    <>
      <p className="quiet">
        Each point is one run of the search test: {latest.config.set.books} books and {latest.config.set.questions} questions, read from the indexes at the back of the books.
        Lines join only runs of the same test set. The three methods of a run stand side by side, so that their ranges can be told apart. The chart shows the held-out questions, which no setting was tuned on.
      </p>
      <p className="qp-verdict"><strong>{verdict(runs)}</strong></p>
      <ul className="qp-legend" aria-label="How to read the lines">
        {METHODS.map(([method, name]) => (
          <li key={method}><Sample method={method} /> <span><strong>{name}</strong>: {METHOD_WORDS[method]}</span></li>
        ))}
      </ul>
      <div className="qp-progress-grid">
        {PANELS.map((panel) => <Panel key={panel.key} runs={runs} measure={panel.key} title={panel.title} axis={panel.axis} what={panel.what} />)}
      </div>
      <Changes runs={runs} />
      <ProgressTable runs={runs} />
      <details className="qp-all qp-method">
        <summary>How this was measured, and its limits</summary>
        <div className="qp-allbody">
          <p><strong>What is asked.</strong> Each question is one term from the index at the back of a book. The right pages are the pages that the index gives for that term. A page in a longer range the index names counts for more than a page it names alone.</p>
          <p><strong>How search is asked.</strong> Each question goes to the same search function that readers use, with the same settings, limited to the books of its test set. The search reads {String(latest.config.search.depth)} passages, and a page that appears twice counts once, so the first ten are ten different pages.</p>
          <p><strong>The test set.</strong> It is made once, from books that have an index which can be read, and kept as a file on the server. It is never made again over, so a change in the library does not change the questions. Half of the questions are held out. No setting is tuned on them, so they give the honest score.</p>
          <p><strong>Books that are missing.</strong> A book of the set that has been removed or is no longer open to search is counted as missing. A run with a missing book is shown but not compared with the others.</p>
          <p><strong>The range.</strong> The 95% range comes from drawing the books again, with repeats, many thousands of times. Questions from one book rise and fall together, so books, and not single questions, are drawn. A change is called better or worse only when its whole range is above or below zero. With fewer than ten books there is no verdict.</p>
          <p><strong>What a run records.</strong> The version, the commit when it is known, the embedding model, the search settings, and a fingerprint of the library and of the text of the set's books. It does not record titles, terms or passages. A change of the version, the settings or the books has a letter in the charts, and the list below them says what it was.</p>
          <p><strong>Limits.</strong> Index terms are words of the book, so they favour search by words, and they are not questions as people ask them. An index does not list every good page, so the true scores are higher than those shown. The test set holds only books whose index can be read, so it is not the whole library.</p>
        </div>
      </details>
    </>
  );
}

/** The letters in the charts, in words. */
function Changes({ runs }: { runs: ProgressRun[] }) {
  const marks = changes(runs);
  if (!marks.length) return null;
  return (
    <div className="qp-changes">
      <h3>What changed before a run</h3>
      <ul>{marks.map((m) => <li key={m.letter}><strong>{m.letter}</strong> <span>{dateText(runs[m.index].at)}: {m.what.join("; ")}</span></li>)}</ul>
    </div>
  );
}

/** One line sample for the legend, drawn with the same pattern as the chart. */
function Sample({ method }: { method: Method }) {
  return (
    <svg className="qp-sample" viewBox="0 0 36 10" aria-hidden="true" focusable="false">
      <line className={`qp-trend ${method}`} x1="2" y1="5" x2="34" y2="5" />
    </svg>
  );
}

function Panel({ runs, measure, title, axis, what }: { runs: ProgressRun[]; measure: Measure; title: string; axis: string; what: string }) {
  const id = `prog-${measure.replace("@", "-")}`;
  const [focus, setFocus] = useState<{ method: Method; index: number } | null>(null);
  const x = timeScale(runs);
  const marks = changes(runs), ticks = ticksOf(runs), signs = dodge(marks.map((m) => x(runs[m.index].at)), 13, BOX.right);
  const all = Object.fromEntries(ORDER.map((m) => [m, series(runs, m, measure)])) as Record<Method, ReturnType<typeof series>>;
  const hovered: Shown | null = focus ? all[focus.method].points.find((p) => p.index === focus.index) ?? null : null;
  const labels = ORDER.map((m) => ({ m, last: all[m].points[all[m].points.length - 1] })).filter((l) => l.last);
  const at = dodge(labels.map((l) => l.last.y), 15, BOX.bottom);
  return (
    <figure className="qp-chart" aria-labelledby={`${id}-title`}>
      <figcaption id={`${id}-title`}><strong>{title}</strong><span className="quiet"> {what}</span></figcaption>
      <div className="qp-plot">
        <svg viewBox={`0 0 ${BOX.width} ${BOX.height}`} role="img" aria-labelledby={`${id}-name ${id}-desc`}>
          <title id={`${id}-name`}>{title}</title>
          <desc id={`${id}-desc`}>{`Vertical axis: ${axis}, from 0 to 1. Horizontal axis: date of the test, with the version. Each point is the mean of the held-out questions, with its 95% range.`}</desc>
          {GRID.map((v) => (
            <g key={v}>
              <line className="qp-grid" x1={BOX.left} x2={BOX.right} y1={valueScale(v)} y2={valueScale(v)} />
              <text className="qp-tick" x={BOX.left - 8} y={valueScale(v) + 4} textAnchor="end">{String(v)}</text>
            </g>
          ))}
          <line className="qp-axis" x1={BOX.left} x2={BOX.left} y1={BOX.top} y2={BOX.bottom} />
          <line className="qp-axis" x1={BOX.left} x2={BOX.right} y1={BOX.bottom} y2={BOX.bottom} />
          <text className="qp-axis-title" transform={`translate(14 ${(BOX.top + BOX.bottom) / 2}) rotate(-90)`} textAnchor="middle">{`${axis} (0 to 1)`}</text>
          {runs.map((r) => <line key={`r${r.id}`} className="qp-axis" x1={x(r.at)} x2={x(r.at)} y1={BOX.bottom} y2={BOX.bottom + 4} />)}
          {ticks.map((i, k) => {
            const tx = x(runs[i].at), anchor = k === 0 && ticks.length > 1 ? "start" : k === ticks.length - 1 && ticks.length > 1 ? "end" : "middle";
            return (
              <g key={`t${i}`}>
                <text className="qp-tick" x={tx} y={BOX.bottom + 18} textAnchor={anchor}>{dateText(runs[i].at)}</text>
                <text className="qp-tick" x={tx} y={BOX.bottom + 32} textAnchor={anchor}>{runs[i].config.app}</text>
              </g>
            );
          })}
          <text className="qp-axis-title" x={(BOX.left + BOX.right) / 2} y={BOX.bottom + 54} textAnchor="middle">Date of the test, with the version of Bookhound</text>
          {marks.map((m, k) => {
            const mx = x(runs[m.index].at);
            return (
              <g key={`m${k}`} className="qp-mark">
                <line x1={mx} x2={mx} y1={BOX.top} y2={BOX.bottom} />
                <text x={signs[k]} y={BOX.top - 8} textAnchor="middle">{m.letter}</text>
              </g>
            );
          })}
          {ORDER.map((method) => (
            <g key={method} className={`qp-series ${method}`}>
              {all[method].lines.map((line, k) => (
                <polyline key={k} className="qp-trend" points={line.map((p) => `${p.x},${p.y}`).join(" ")} />
              ))}
              {all[method].points.map((p) => (
                <g key={p.index}>
                  {p.yLow != null && p.yHigh != null && (
                    <line className="qp-range" x1={p.x} x2={p.x} y1={p.yLow} y2={p.yHigh} />
                  )}
                  {p.yLow != null && p.yHigh != null && (
                    <>
                      <line className="qp-range" x1={p.x - 4} x2={p.x + 4} y1={p.yLow} y2={p.yLow} />
                      <line className="qp-range" x1={p.x - 4} x2={p.x + 4} y1={p.yHigh} y2={p.yHigh} />
                    </>
                  )}
                  <g
                    className="qp-point" tabIndex={0} role="img" aria-label={tip(p, method, measure)}
                    onFocus={() => setFocus({ method, index: p.index })} onBlur={() => setFocus(null)}
                    onMouseEnter={() => setFocus({ method, index: p.index })} onMouseLeave={() => setFocus(null)}
                  >
                    <circle className={p.comparable ? "qp-dot" : "qp-dot hollow"} cx={p.x} cy={p.y} r={5} />
                  </g>
                </g>
              ))}
            </g>
          ))}
          {labels.map((l, k) => (
            <text key={l.m} className={`qp-direct ${l.m}`} x={l.last.x - BESIDE[l.m] + 18} y={at[k] + 4}>{METHODS.find(([m]) => m === l.m)?.[1]}</text>
          ))}
        </svg>
        {hovered && focus && (
          <div className="qp-tip" role="tooltip" style={{ left: `${Math.min(Math.max((hovered.x / BOX.width) * 100, 30), 70)}%`, top: `${(hovered.y / BOX.height) * 100}%` }}>
            {tip(hovered, focus.method, measure)}
          </div>
        )}
      </div>
    </figure>
  );
}

/** Every number. One row for each run, half and method, so nothing shown in the chart is missing here. */
function ProgressTable({ runs }: { runs: ProgressRun[] }) {
  const lines = rows(runs);
  return (
    <div className="qp-scroll">
      <table className="qp-stack qp-progress-table">
        <caption className="quiet">Every number in the chart, and the changes from the baseline and from the run before. A change is better only when its range is above zero.</caption>
        <thead>
          <tr>
            <th scope="col">Date of the test (version)</th>
            <th scope="col">Test set</th>
            <th scope="col" className="qp-num">Books</th>
            <th scope="col" className="qp-num">Questions</th>
            <th scope="col">Half</th>
            <th scope="col">Method</th>
            <th scope="col" className="qp-num">nDCG@10 (95% range)</th>
            <th scope="col" className="qp-num">Recall@10 (95% range)</th>
            <th scope="col" className="qp-num">MRR@10 (95% range)</th>
            <th scope="col">Change in nDCG@10 from the baseline</th>
            <th scope="col">Change in nDCG@10 from the run before</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((r) => (
            <tr key={r.key}>
              <td data-label="Date of the test (version)">{r.when}</td>
              <td data-label="Test set"><code>{r.set}</code>{r.comparable ? "" : " (not compared)"}</td>
              <td className="qp-num" data-label="Books">{r.books}</td>
              <td className="qp-num" data-label="Questions">{r.questions}</td>
              <td data-label="Half">{r.half}</td>
              <td data-label="Method">{r.method}</td>
              <td className="qp-num" data-label="nDCG@10 (95% range)">{r.ndcg}</td>
              <td className="qp-num" data-label="Recall@10 (95% range)">{r.recall}</td>
              <td className="qp-num" data-label="MRR@10 (95% range)">{r.mrr}</td>
              <td data-label="Change from the baseline">{r.first}</td>
              <td data-label="Change from the run before">{r.previous}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
