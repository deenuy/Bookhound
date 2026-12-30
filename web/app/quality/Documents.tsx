"use client";
import Link from "next/link";
import { useState } from "react";
import { Problem, useApi } from "@/components/ui";
import { api } from "@/lib";
import { count, FAILED_STEP, when, type Collection, type Quality } from "./model";
import { Card } from "./parts";

/** The documents that stopped with an error, each with the step and the reason. Where every document is now is on Ingestion. */
export function FailedDocuments({ q }: { q: Quality }) {
  const failed = count(q, "failed"), waiting = count(q, "added") + count(q, "identified") + count(q, "extracted");
  return (
    <Card id="failed" title="Failed documents" side={<Link href="/ingestion">Every document, on Ingestion</Link>}>
      <p className="quiet">{count(q, "ready").toLocaleString()} ready, {waiting.toLocaleString()} waiting or in work, {failed.toLocaleString()} failed.</p>
      {failed > 0 && <>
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
    </Card>
  );
}

/** The collections, with the people who may open them and whether their text may reach a model. Turning AI off deletes its vectors, so it asks first. */
export function CollectionsPanel() {
  const collections = useApi<Collection[]>("/collections");
  const [problem, setProblem] = useState("");
  return (
    <Card id="collections" title="Collections">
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
    </Card>
  );
}
