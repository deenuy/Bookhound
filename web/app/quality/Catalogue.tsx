"use client";
import Link from "next/link";
import { DEFINE, faults, passed, plural, rate, suite, when, type Quality } from "./model";
import { Dev, Empty, Named, Stat } from "./parts";

/** The examples the last check named, kept to the ones this reader may open. Titles are plain text. */
function Examples({ list }: { list: { id: number; title: string }[] }) {
  if (!list.length) return <span className="quiet">None you can open</span>;
  return (
    <details className="qp-examples">
      <summary>{list.length === 1 ? "Show the example" : `Show ${list.length} examples`}</summary>
      <ul>{list.map((d) => <li key={d.id}><Link href={`/doc/${d.id}`}>{d.title}</Link></li>)}</ul>
      <p className="quiet">On a document&apos;s page you can correct its title and its kind.</p>
    </details>
  );
}

/** The catalogue as the checks see it. Automated checks and the corrections people made are kept apart. */
export function CatalogueHealth({ q }: { q: Quality }) {
  const run = suite(q, "identification");
  if (!run || !run.metrics.entries) {
    return <Empty title="The catalogue has not been checked yet" text="The check reads every catalogue entry for faults the code can see, and compares the kind of each document with your corrections." command="bookhound eval identification" />;
  }
  const m = run.metrics, entries: number = m.entries, now = q.stages.reduce((n, s) => n + s.n, 0);
  const list = faults(q, entries);
  return (
    <>
      <p className="quiet">From the check on {when(run.created_at)}. Counts are for the whole library, and the examples are only the ones you can open.{now > entries * 1.1 && ` You have ${now.toLocaleString()} documents now, so this describes an earlier library until the check runs again.`}</p>

      <h2>Automated checks</h2>
      <dl className="qp-stats">
        <Stat name="Catalogue entries" value={entries.toLocaleString()} note="Documents that have been identified. Emails, and documents whose kind you set by hand, are left out." />
        <Stat
          name="Passed the automated checks"
          {...passed(m)}
          note={DEFINE.passed}
        />
      </dl>

      <h2>Checked by people</h2>
      {!m.labelled ? <p className="quiet">Nobody had corrected the kind of a document before this check, so there is no figure for how often it is right. The automated checks above can not replace that.</p> : <dl className="qp-stats">
        <Stat name="Kind right, by your corrections" value={rate(m.accuracy)} sub={`Of ${plural(m.labelled, "document")} you corrected. You correct what is wrong, so this is lower than for the whole library`} note={DEFINE.typeRight} />
        <Stat name="Kind right from rules alone" value={rate(m["rules alone"])} sub="The same documents, without the model" />
      </dl>}

      <h2>Faults the checks can see</h2>
      <p className="quiet">An entry can have more than one fault, so these rows do not add up to the number of entries. A fault in the list is worth a look, and a missing one does not mean the entry is right.</p>
      {list.length === 0 ? <p className="quiet">The last check found no fault.</p> : (
        <div className="qp-scroll">
          <table className="qp-stack">
            <thead><tr><th scope="col">Fault</th><th scope="col" className="qp-num">Entries</th><th scope="col" className="qp-num">Share of entries</th><th scope="col">Examples</th></tr></thead>
            <tbody>
              {list.map((f) => (
                <tr key={f.key}>
                  <th scope="row"><Named name={f.name} note={f.what || undefined} label={`What ${f.name.toLowerCase()} means`} /></th>
                  <td className="qp-num" data-label="Entries">{f.n.toLocaleString()}</td>
                  <td className="qp-share" data-label="Share of entries"><span className="share" aria-hidden><i style={{ width: `${Math.min(100, f.share * 100)}%` }} /></span><span className="qp-num">{Math.round(f.share * 100)}%</span></td>
                  <td data-label="Examples"><Examples list={q.examples[f.key] ?? []} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Dev><p>Run <code>uv run bookhound eval identification</code> to check every entry again. Its list of documents per fault is what the examples above are drawn from.</p></Dev>
    </>
  );
}
