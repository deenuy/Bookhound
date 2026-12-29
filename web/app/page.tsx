"use client";
import Link from "next/link";
import { Composer } from "@/components/Composer";
import { Logo } from "@/components/Icon";
import { Opened } from "@/components/Opened";
import { Shelf } from "@/components/Shelf";
import { Problem, Row, useApi } from "@/components/ui";
import { type Doc } from "@/lib";

export default function Home() {
  const shelf = useApi<{ items: Doc[]; total: number }>("/library?sort=ready");
  const want = useApi<{ items: Doc[] }>("/shelves/want");
  const recent = useApi<Doc[]>("/continue");
  const next = useApi<Doc[]>("/recommend?k=6");
  return (
    <div className="home">
      <section className="hero">
        <Logo size={52} />
        <h1>What are you looking for?</h1>
        <Composer focus />
      </section>
      <Problem text={shelf.error} />
      <Opened />
      {shelf.data && (shelf.data.items.length ? (
        <Shelf title="Recently added" note={`The last to become ready to search, of your ${shelf.data.total.toLocaleString()} documents.`} href="/library?sort=ready" docs={shelf.data.items} surface="shelf.new" />
      ) : <section className="first"><p>Your shelf is empty. Drop a folder of books and papers here, or choose one.</p><Link className="button main" href="/add">Add documents</Link></section>)}
      {!!want.data?.items.length && <Shelf title="Want to read" note="What you would like to read next." href="/library?shelf=want" docs={want.data.items} surface="shelf.want" />}
      <div className="two">
        {!!recent.data?.length && <section data-surface="continue"><h2>Continue reading</h2>{recent.data.map((d) => <Row key={d.id} d={d}><p><Link href={`/read/${d.id}?page=${d.last_page}&from=home`}>Open at page {d.last_page}</Link></p></Row>)}</section>}
        {!!next.data?.length && <section data-surface="next"><h2>Read next</h2>{next.data.map((d) => <Row key={d.id} d={d}><p className="why">{d.reason}</p></Row>)}</section>}
      </div>
    </div>
  );
}
