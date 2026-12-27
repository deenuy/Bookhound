"use client";
import { useRouter } from "next/navigation";
import { use, useState } from "react";
import { Composer } from "@/components/Composer";
import { NotebookDialog, PickDocuments } from "@/components/Notebooks";
import { Problem, Row, useApi } from "@/components/ui";
import { api, changed, type Doc, type Notebook } from "@/lib";

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params), router = useRouter();
  const { data: n, error, reload } = useApi<Notebook & { items: Doc[] }>(`/notebooks/${id}`);
  const [open, setOpen] = useState<"edit" | "add" | null>(null);
  const [problem, setProblem] = useState("");
  if (!n) return <Problem text={error} />;
  const take = (d: number) => api(`/notebooks/${id}/documents/${d}`, { method: "DELETE" }).then(() => { reload(); changed(); }, (e) => setProblem(e.message));
  const remove = () => confirm(`Delete the notebook ${n.name}? Its documents stay in your library.`) && api(`/notebooks/${id}`, { method: "DELETE" }).then(() => { changed(); router.push("/notebooks"); }, (e) => setProblem(e.message));
  return (
    <div className="narrow">
      <header className="titled"><div><h1>{n.name}</h1>{n.description && <p className="quiet">{n.description}</p>}</div><div className="actions"><button onClick={() => setOpen("edit")}>Edit</button><button onClick={remove}>Delete</button></div></header>
      <Problem text={problem} />
      {n.items.length > 0 && <Composer notebook={n.id} asking placeholder="Ask or search only these documents" />}
      <header className="titled"><h2>{n.items.length} {n.items.length === 1 ? "document" : "documents"}</h2><button className={n.items.length ? "" : "main"} onClick={() => setOpen("add")}>Add documents</button></header>
      {!n.items.length && <p className="empty">Add documents, then search or ask within this selection only.</p>}
      {n.items.map((d) => <Row key={d.id} d={d}><p><button className="link" onClick={() => take(d.id)}>Remove from notebook</button></p></Row>)}
      {open === "edit" && <NotebookDialog of={n} onClose={() => setOpen(null)} onSaved={reload} />}
      {open === "add" && <PickDocuments notebook={n.id} have={n.items.map((d) => d.id)} onClose={() => setOpen(null)} onChange={reload} />}
    </div>
  );
}
