"use client";
import Link from "next/link";
import { useState } from "react";
import { Problem, useApi } from "@/components/ui";
import { api } from "@/lib";
import { count, FAILED_STEP, STAGE_NAMES, when, type Collection, type Quality } from "./model";

const FLOW = ["added", "identified", "extracted", "ready"];

/** Where each document is now. Failed is an outcome of any stage, so it is shown apart from the path. */
export function PipelineHealth({ q }: { q: Quality }) {
  const failed = count(q, "failed");
  return (
    <>
      <h2>Documents by stage</h2>
      <p className="quiet">How many of your documents are at each stage now. A document moves from left to right.</p>
      <div className="qp-pipeline">
        <ol className="qp-flow" aria-label="Stages, in order">
          {FLOW.map((s) => <li key={s}><span className="qp-stage">{STAGE_NAMES[s]}</span><strong className="qp-value">{count(q, s).toLocaleString()}</strong></li>)}
        </ol>
        <div className={`qp-failedstage${failed ? " any" : ""}`}><span className="qp-stage">{STAGE_NAMES.failed}</span><strong className="qp-value">{failed.toLocaleString()}</strong></div>
      </div>
      <p className="quiet">Failed is an outcome, not a stage: a document that hit an error and stopped there.</p>

      <h2>Failed documents</h2>
      {failed === 0 ? <p className="quiet">No document has failed.</p> : <>
        <div className="qp-scroll">
          <table className="qp-stack">
            <thead><tr><th scope="col">Document</th><th scope="col">Stopped while</th><th scope="col">Reason</th><th scope="col" className="qp-num">Attempts</th><th scope="col">Last changed</th><th scope="col">Inspect</th></tr></thead>
            <tbody>{q.failed.map((f) => (
              <tr key={f.id}>
                <th scope="row">{f.title}</th>
                <td data-label="Stopped while">{FAILED_STEP[f.failed_stage ?? ""] ?? "Unknown step"}</td>
                <td data-label="Reason">{f.error ?? "No reason recorded"}</td>
                <td className="qp-num" data-label="Attempts">{f.attempts}</td>
                <td data-label="Last changed">{when(f.updated_at)}</td>
                <td data-label="Inspect"><Link href={`/doc/${f.id}`} aria-label={`Inspect ${f.title}`}>Inspect</Link></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        {failed > q.failed.length && <p className="quiet">Showing the {q.failed.length} most recently changed of {failed.toLocaleString()}.</p>}
        <p>To try them again, use <Link href="/add">Try these again on Add documents</Link>. Each failed document goes back to the step before the one that stopped, and its reason and attempts are cleared. Nothing is deleted.</p>
      </>}
    </>
  );
}

/** The collections, with the people who may open them and whether their text may reach a model. Turning AI off deletes its vectors, so it asks first. */
export function CollectionsPanel() {
  const collections = useApi<Collection[]>("/collections");
  const [problem, setProblem] = useState("");
  return (
    <section aria-labelledby="qp-collections">
      <h2 id="qp-collections">Collections</h2>
      <Problem text={problem || collections.error} />
      <div className="qp-scroll">
        <table className="qp-stack">
          <thead><tr><th scope="col">Collection</th><th scope="col" className="qp-num">Documents</th><th scope="col">Who can see it</th><th scope="col">AI</th></tr></thead>
          <tbody>{collections.data?.map((c) => (
            <tr key={c.name}>
              <th scope="row">{c.name}</th>
              <td className="qp-num" data-label="Documents">{c.documents.toLocaleString()}</td>
              <td data-label="Who can see it">{c.members ? `${c.members} named people` : "Everyone allowed in"}</td>
              <td data-label="AI"><label><input type="checkbox" checked={c.ai_enabled} onChange={() => {
                if (c.ai_enabled && !confirm(`Turn AI off for ${c.name}? Its vectors and AI summaries will be deleted. Keyword search keeps working.`)) return;
                api(`/collections/${encodeURIComponent(c.name)}`, { body: { ai_enabled: !c.ai_enabled } }).then(collections.reload, (e) => setProblem(e.message));
              }} /> {c.ai_enabled ? "Allowed" : "Keyword search only"}</label></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  );
}
