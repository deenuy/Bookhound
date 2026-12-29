"use client";
import Link from "next/link";
import { type ComponentType, type ReactNode, useState } from "react";
import { type Block, inMarks, type Ref, type Said, spoken } from "@/answer";
import { Diagram } from "./Diagram";
import { Icon } from "./Icon";
import { Copy, Line, Prose } from "./Prose";
import css from "./Blocks.module.css";

/** Draws one citation. `before` is the number of the one just before it. */
export type Draw = (n: number, key: string, before?: number) => ReactNode;
type Of<T extends Block["type"]> = { b: Extract<Block, { type: T }>; cite: Draw; small?: boolean; alone?: boolean };

const Refs = ({ of, cite }: { of?: Ref[]; cite: Draw }) => <>{of?.map((c, i) => cite(c.n, `${c.n}`, of[i - 1]?.n))}</>;
const Statement = ({ s, cite }: { s: Said; cite: Draw }) => <><Line text={s.text} /><Refs of={s.citations} cite={cite} /></>;
const plain = (s: Said) => s.text.replace(/\s+/g, " ");

function Table({ b, cite }: Of<"compare_table">) {
  return (
    <figure className={css.table}>
      <Copy text={() => [b.columns, ...b.rows.map((r) => r.map(plain))].map((r) => r.join("\t")).join("\n")} label="Copy table" />
      <table>
        <thead><tr>{b.columns.map((c, i) => (c ? <th key={i} scope="col"><Line text={c} /></th> : <td key={i} />))}</tr></thead>
        <tbody>{b.rows.map((r, i) => <tr key={i}>{r.map((c, k) => (k ? <td key={k} data-column={b.columns[k]} className={c.citations.length ? undefined : css.empty}><div><Statement s={c} cite={cite} /></div></td> : <th key={k} scope="row"><Line text={c.text} /></th>))}</tr>)}</tbody>
      </table>
    </figure>
  );
}

/** What to say aloud. A copy has the words alone, without the numbers of the notes. */
function Script({ b, cite }: Of<"script">) {
  const parts = b.parts?.length ? b.parts : [{ title: "", start: 0 }];
  const of = (i: number) => b.sentences.slice(parts[i].start, parts[i + 1]?.start);
  return (
    <figure className={css.script}>
      <figcaption><Icon name="user" /><b>Say it like this</b><span>{spoken(b.sentences)}</span><Copy text={() => parts.map((p, i) => [p.title, of(i).map(plain).join(" ")].filter(Boolean).join("\n")).join("\n\n")} label="Copy what to say" /></figcaption>
      {parts.map((p, i) => <div key={i}>{p.title && <h4>{p.title}</h4>}<p>{of(i).map((s, k) => <span key={k}>{k > 0 && " "}<Statement s={s} cite={cite} /></span>)}</p></div>)}
    </figure>
  );
}

const RUBRIC: Record<string, string> = { correct: "Correct", complete: "Complete", why: "Explains why", limits: "Names limits", clear: "Clear to listen to", data: "Reads the data" };
const PARTS = ["What was right", "What is missing", "What to correct", "Say this next time", "The worked answer"];

/** What the interviewer says to a reply. Code made the marks from the points, and the page says that a model compared them. */
function Marks({ b, cite }: Of<"marks">) {
  return (
    <section className={css.marks} aria-label="Your reply, marked">
      <header><p>{b.question}</p>{!!b.most && <b>{b.total} of {b.most}</b>}</header>
      <dl>{b.marks.map((m) => <div key={m.name}><dt>{RUBRIC[m.name] ?? m.name}</dt><dd><b>{m.score == null ? "not judged" : `${m.score} of 4`}</b> {m.reason}</dd></div>)}</dl>
      {inMarks(b).map((lines, i) => (lines.length > 0 || (i === 4 && b.result)) && <div key={i}>
        <h4>{PARTS[i]}</h4>
        <ul>{lines.map((s, k) => { const { said, here } = s as Said & { said?: string; here?: string }; return <li key={k}><Statement s={s} cite={cite} />{said === "partly" ? <em> You said a part of it.</em> : i === 2 && said && said !== "opposite" ? <em> You wrote “{said}”.</em> : here ? <em> {here}</em> : null}</li>; })}
          {i === 4 && b.result && <li>{b.result}</li>}</ul>
      </div>)}
      <p className={css.own}>A model compared your reply with the pages, and it can be wrong. Open the notes to check.</p>
    </section>
  );
}

function BookCard({ d, cite }: { d: Extract<Block, { type: "book_list" }>["items"][number]; cite: Draw }) {
  const [none, setNone] = useState(false);
  return (
    <li>
      <Link href={`/doc/${d.document_id}`} tabIndex={-1} aria-hidden className={css.cover}>{none ? <Icon name="book" /> : <img src={`/api/covers/${d.document_id}`} alt="" loading="lazy" onError={() => setNone(true)} />}</Link>
      <div><h4><Link href={`/doc/${d.document_id}`}>{d.title}</Link></h4><p>{[d.authors.slice(0, 2).join(", ") + (d.authors.length > 2 ? " and others" : ""), d.year].filter(Boolean).join(" · ")}</p><Refs of={d.citations} cite={(n, key) => cite(n, key, n)} /></div>
    </li>
  );
}

/** How each type of block looks. A new type needs its line here and its check in answer.ts. */
const DRAWN: { [T in Block["type"]]: ComponentType<Of<T>> } = {
  summary: ({ b, cite }) => <p className={b.own ? css.own : css.summary}>{b.sentences.map((s, i) => <span key={i}>{i > 0 && " "}<Statement s={s} cite={cite} /></span>)}</p>,
  compare_table: Table,
  definition: ({ b, cite }) => <dl className={css.definition}><dt><Line text={b.term} /></dt><dd><Line text={b.definition} /><Refs of={b.citations} cite={cite} /></dd></dl>,
  passage_quote: ({ b, cite }) => <figure className={css.quote}><blockquote>{b.text}</blockquote><figcaption><Refs of={b.citations} cite={cite} /></figcaption></figure>,
  book_list: ({ b, cite }) => <ul className={css.books}>{b.items.map((d) => <BookCard key={d.document_id} d={d} cite={cite} />)}</ul>,
  steps: ({ b, cite }) => <ol className={css.steps}>{b.items.map((s, i) => <li key={i}><Statement s={s} cite={cite} /></li>)}</ol>,
  script: Script,
  diagram: ({ b, cite }) => <Diagram arrows={b.arrows} outline={<ul>{b.arrows.map((a, i) => <li key={i}><Statement s={a} cite={cite} /></li>)}</ul>} />,
  marks: Marks,
  abstain: ({ b }) => <div className={css.abstain}><Icon name="search" /><div><b>{b.reason}</b><p>{b.library_boundary}</p></div></div>,
  markdown: ({ b, cite, small, alone }) => (b.own ? <p className={alone ? undefined : css.own}>{b.text.split("\n\n").map((t, i) => <span key={i}>{t} </span>)}</p> : <Prose text={b.text} cite={cite} small={small} />),
};

export function Blocks({ blocks, cite, small }: { blocks: Block[]; cite: Draw; small?: boolean }) {
  return <div className={small ? `${css.blocks} ${css.small}` : css.blocks}>{blocks.map((b, i) => {
    const One = DRAWN[b.type] as ComponentType<{ b: Block; cite: Draw; small?: boolean; alone: boolean }>;
    return <div key={i} data-block={b.type}><One b={b} cite={cite} small={small} alone={blocks.length === 1} /></div>;
  })}</div>;
}
