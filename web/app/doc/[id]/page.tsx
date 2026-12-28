"use client";
import Link from "next/link";
import { use, useState } from "react";
import { AddToNotebook } from "@/components/Notebooks";
import { Collections, Cover, Marks, type Mark } from "@/components/Shelf";
import { ReminderControl } from "@/components/ReminderControl";
import { Problem, Row, Type, useApi } from "@/components/ui";
import { api, citation, TYPE_NAMES, type Doc } from "@/lib";

type Full = Doc & { file_ext: string; publisher: string | null; identifiers: Record<string, string>; outline: { level: number; title: string; page: number }[]; type_source: string; type_confidence: number; type_evidence: { reasons?: string[] }; error: string | null; mark: Mark | null; tags: string[] };
const SOURCE: Record<string, string> = { rules: "Identified by rules", decision: "Identified by the decision model", vision: "Identified by the vision model from the first pages", user: "Confirmed by you", none: "Not identified yet" };

export default function Document({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data: d, error, reload } = useApi<Full>(`/library/${id}`);
  const similar = useApi<Doc[]>(`/similar/${id}`);
  const [editing, setEditing] = useState(false);
  const [problem, setProblem] = useState("");
  const [copied, setCopied] = useState(false);
  if (!d) return <Problem text={error} />;
  async function save(f: FormData) {
    try { await api(`/library/${id}`, { method: "PATCH", body: { doc_type: f.get("type"), title: f.get("title") } }); setEditing(false); reload(); } catch (e) { setProblem((e as Error).message); }
  }
  return (
    <div className="document">
      <aside>
        <Cover key={`${d.id} ${d.stage}`} d={d} />
        <Link className="button main" href={`/read/${id}?page=${d.last_page ?? 1}&from=doc`}>{d.last_page ? `Continue at page ${d.last_page}` : "Read"}</Link>
        <Marks id={d.id} mark={d.mark} onChange={reload} />
        <ReminderControl id={d.id} mark={d.mark} reading={d.last_page != null} />
        <AddToNotebook document={Number(id)} />
        <button onClick={() => navigator.clipboard.writeText(citation(d)).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }, () => setProblem("The citation could not be copied."))}>{copied ? "Copied" : "Copy citation"}</button>
      </aside>
      <section>
        <h1>{d.title}</h1>
        {d.authors.length > 0 && <p className="authors">{d.authors.join(", ")}</p>}
        <p className="meta"><Type of={d.doc_type} /><span>{d.page_count} pages</span>{d.year && <span>{d.year}</span>}{d.publisher && <span>{d.publisher}</span>}{Object.entries(d.identifiers).map(([k, v]) => <span key={k}>{k} {v}</span>)}</p>
        {d.error && <Problem text={`Processing stopped: ${d.error}`} />}
        <p className="lead">{d.summary}</p>
        <p className="topics">{d.topics.map((t) => <Link key={t} href={`/library?topic=${encodeURIComponent(t)}`}>{t}</Link>)}</p>
        <Collections id={d.id} tags={d.tags} onChange={reload} />
        <div className="identity">
          <p>{SOURCE[d.type_source]}{d.type_source !== "user" && d.type_evidence.reasons?.length ? `, because of ${d.type_evidence.reasons.join(", ")}` : ""}.</p>
          {!editing ? <button onClick={() => setEditing(true)}>Correct this</button> : (
            <form action={save}>
              <label>Title <input name="title" defaultValue={d.title} /></label>
              <label>Kind <select name="type" defaultValue={d.doc_type}>{Object.entries(TYPE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
              <button className="main">Save</button><button type="button" onClick={() => setEditing(false)}>Cancel</button>
            </form>)}
          <Problem text={problem} />
        </div>
        {d.outline.length > 0 && <><h2>Contents</h2><ol className="toc" data-surface="contents">{d.outline.map((o, i) => <li key={i} style={{ paddingLeft: o.level * 20 }}><Link href={`/read/${id}?page=${o.page}&from=doc`}><span>{o.title}</span><span>{o.page}</span></Link></li>)}</ol></>}
        {!!similar.data?.length && <div data-surface="similar"><h2>Close to this</h2>{similar.data.map((x) => <Row key={x.id} d={x} />)}</div>}
      </section>
    </div>
  );
}
