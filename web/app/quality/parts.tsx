"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { Tip } from "@/components/Tip";
import { shortId } from "./model";

/** A name with its note. The last word and the "i" stay together, so the icon never drops to a line of its own. */
export function Named({ name, note, label }: { name: string; note?: string; label?: string }) {
  const at = name.lastIndexOf(" ");
  const head = at < 0 ? "" : name.slice(0, at + 1), last = at < 0 ? name : name.slice(at + 1);
  return <>{head}<span className="qp-last">{last}{note && <> <Tip label={label ?? `What ${name.toLowerCase()} means`}>{note}</Tip></>}</span></>;
}

/** One figure, with its name and, on hover, focus or press, what it means. */
export function Stat({ name, value, sub, note }: { name: string; value: ReactNode; sub?: ReactNode; note?: string }) {
  return (
    <div className="qp-stat">
      <dt><Named name={name} note={note} /></dt>
      <dd className={typeof value === "string" && value.startsWith("none") ? "qp-value qp-none" : "qp-value"}>{value}</dd>
      {sub && <dd className="quiet">{sub}</dd>}
    </div>
  );
}

/** A question or a search with its id in front, so that two with the same words can be told apart and one can be named exactly. */
export const Asked = ({ id, text }: { id: string; text: string }) => <><code className="qp-id" title={id}>{shortId(id)}</code>: {text}</>;

/** What to do when a kind of evaluation has never run. The command is folded away: the page never runs one itself. */
export function Empty({ title, text, command }: { title: string; text: string; command: string }) {
  return (
    <div className="qp-empty">
      <h3>{title}</h3>
      <p className="quiet">{text}</p>
      <details className="qp-dev">
        <summary>For developers</summary>
        <p className="quiet">Run this on the computer that holds the library, in the ai folder of the repository. It can take a long time and uses the model that search and answers share, so run it when nobody is waiting for an answer.</p>
        <pre><code>uv run {command}</code></pre>
      </details>
    </div>
  );
}

/** The developer commands of a section, folded. Shown below the figures they produce, for the person who maintains the library. */
export function Dev({ children }: { children: ReactNode }) {
  return <details className="qp-dev"><summary>For developers</summary><div className="qp-devbody">{children}</div></details>;
}

/** A link to a document, shown as its title in plain text. Titles are never used as markup. */
export const DocLink = ({ id, title }: { id: number; title: string }) => <Link href={`/doc/${id}`}>{title}</Link>;

export const Badge = ({ tone, children }: { tone: "warn" | "problem" | "ok" | "none"; children: ReactNode }) => <span className={`qp-badge ${tone}`}>{children}</span>;
