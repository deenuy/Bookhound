"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, changed, type Doc, type Notebook } from "@/lib";
import { Icon } from "./Icon";
import { Problem, Type, useApi } from "./ui";

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => { const d = box.current; if (d && !d.open) d.showModal(); }, []);
  return (
    <dialog ref={box} onClose={onClose} onClick={(e) => e.target === box.current && box.current?.close()} aria-label={title}>
      <div className="dialog"><header><h2>{title}</h2><button className="plain" aria-label="Close" onClick={() => box.current?.close()}><Icon name="close" /></button></header>{children}</div>
    </dialog>
  );
}

export function NotebookDialog({ of, onClose, onSaved }: { of?: Notebook; onClose: () => void; onSaved: (n: Notebook) => void }) {
  const [error, setError] = useState("");
  return (
    <Dialog title={of ? "Edit notebook" : "New notebook"} onClose={onClose}>
      <form className="fields" onSubmit={(e) => {
        e.preventDefault();
        const body = Object.fromEntries(new FormData(e.currentTarget));
        api<Notebook>(of ? `/notebooks/${of.id}` : "/notebooks", { method: of ? "PATCH" : "POST", body }).then((n) => { changed(); onSaved(n); onClose(); }, (x) => setError(x.message));
      }}>
        <label>Name<input name="name" required maxLength={80} defaultValue={of?.name} autoFocus /></label>
        <label>Description, optional<input name="description" maxLength={300} defaultValue={of?.description} /></label>
        <Problem text={error} />
        <div className="actions"><button className="main">{of ? "Save" : "Create notebook"}</button></div>
      </form>
    </Dialog>
  );
}

/** Which notebooks hold this document. */
export function AddToNotebook({ document }: { document: number }) {
  const [open, setOpen] = useState(false), [creating, setCreating] = useState(false), [error, setError] = useState("");
  const { data, reload } = useApi<Notebook[]>(open ? `/notebooks?document=${document}` : null);
  const put = (id: number, method: "PUT" | "DELETE") => api(`/notebooks/${id}/documents/${document}`, { method, body: {} }).then(() => { setError(""); reload(); changed(); }, (e) => setError(e.message));
  if (creating) return <NotebookDialog onClose={() => { setCreating(false); setOpen(true); }} onSaved={(n) => put(n.id, "PUT")} />;
  return (
    <>
      <button onClick={() => setOpen(true)}>Add to notebook</button>
      {open && <Dialog title="Add to notebook" onClose={() => setOpen(false)}>
        <Problem text={error} />
        {data?.length === 0 && <p className="quiet">You have no notebooks yet.</p>}
        <ul className="checks">{data?.map((n) => <li key={n.id}><label><input type="checkbox" checked={!!n.has} onChange={() => put(n.id, n.has ? "DELETE" : "PUT")} /><span>{n.name}</span></label></li>)}</ul>
        <button onClick={() => { setOpen(false); setCreating(true); }}>New notebook</button>
      </Dialog>}
    </>
  );
}

/** Finds documents by title and puts them in a notebook. */
export function PickDocuments({ notebook, have, onClose, onChange }: { notebook: number; have: number[]; onClose: () => void; onChange: () => void }) {
  const [q, setQ] = useState(""), [typed, setTyped] = useState(""), [error, setError] = useState("");
  useEffect(() => { const t = setTimeout(() => setQ(typed.trim()), 200); return () => clearTimeout(t); }, [typed]);
  const { data } = useApi<{ items: Doc[]; total: number }>(`/library?q=${encodeURIComponent(q)}`);
  const put = (id: number) => api(`/notebooks/${notebook}/documents/${id}`, { method: have.includes(id) ? "DELETE" : "PUT", body: {} }).then(() => { setError(""); onChange(); changed(); }, (e) => setError(e.message));
  return (
    <Dialog title="Add documents" onClose={onClose}>
      <input type="search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Filter by title" aria-label="Filter by title" autoFocus />
      <Problem text={error} />
      <ul className="checks tall">{data?.items.map((d) => <li key={d.id}><label><input type="checkbox" checked={have.includes(d.id)} onChange={() => put(d.id)} /><span>{d.title}</span><Type of={d.doc_type} /></label></li>)}</ul>
      {data && !data.items.length && <p className="quiet">No title contains that.</p>}
      {data && data.total > data.items.length && <p className="quiet">Showing the newest {data.items.length} of {data.total.toLocaleString()}. Type part of a title to find others.</p>}
    </Dialog>
  );
}
