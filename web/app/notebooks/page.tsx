"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { NotebookDialog } from "@/components/Notebooks";
import { Problem, useApi } from "@/components/ui";
import type { Notebook } from "@/lib";

export default function Notebooks() {
  const { data, error } = useApi<Notebook[]>("/notebooks");
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  return (
    <div className="narrow">
      <header className="titled"><h1>Notebooks</h1><button className="main" onClick={() => setCreating(true)}>New notebook</button></header>
      <Problem text={error} />
      {data?.length === 0 && <p className="empty">A notebook is a selection of your documents that you can search and question on its own.</p>}
      <div className="cards">{data?.map((n) => <Link key={n.id} className="card" href={`/notebooks/${n.id}`}><h3>{n.name}</h3>{n.description && <p>{n.description}</p>}<p className="quiet">{n.documents} {n.documents === 1 ? "document" : "documents"}</p></Link>)}</div>
      {creating && <NotebookDialog onClose={() => setCreating(false)} onSaved={(n) => router.push(`/notebooks/${n.id}`)} />}
    </div>
  );
}
