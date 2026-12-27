"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { NoteItem } from "@/components/Reader";
import { Problem, useApi } from "@/components/ui";
import { api, type Note } from "@/lib";

export default function Notes() {
  const router = useRouter();
  const { data, error, reload } = useApi<Note[]>("/annotations");
  const groups = Map.groupBy(data ?? [], (n) => n.document_id);
  return (
    <div className="narrow">
      <h1>Notes</h1>
      <Problem text={error} />
      {data?.length === 0 && <p className="empty">Highlights and bookmarks you make while reading appear here.</p>}
      {[...groups].map(([id, list]) => (
        <section key={id}><h2><Link href={`/doc/${id}`}>{list[0].title}</Link></h2>
          <ul className="notes">{list.map((n) => <NoteItem key={n.id} n={n} open={() => router.push(`/read/${id}?page=${n.page_no}`)} remove={() => api(`/annotations/${n.id}`, { method: "DELETE" }).then(reload)} />)}</ul></section>
      ))}
    </div>
  );
}
