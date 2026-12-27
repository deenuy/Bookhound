"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, TYPE_NAMES, type Doc } from "@/lib";

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    if (!path) return;
    let live = true;
    setError("");
    api<T>(path).then((d) => live && setData(d), (e) => live && setError(e.message));
    return () => { live = false; };
  }, [path]);
  useEffect(load, [load]);
  return { data, error, reload: load, setData };
}

/** Where the library is kept, as the server names it, such as "the Mac mini". Until the server answers, it says "this computer". */
export function useHost() {
  const [host, setHost] = useState("this computer");
  useEffect(() => {
    fetch("/api/ready", { cache: "no-store" }).then((r) => r.json()).then((d) => { if (d.host) setHost(d.host); }).catch(() => {});
  }, []);
  return host;
}

export const Problem = ({ text }: { text: string }) => (text ? <p className="problem" role="alert">{text}</p> : null);

export const Type = ({ of }: { of: string }) => <span className={`type ${of}`}>{TYPE_NAMES[of]}</span>;

export function Row({ d, children }: { d: Doc; children?: React.ReactNode }) {
  const [none, setNone] = useState(d.stage === "added");
  return (
    <article className="row">
      <Link href={`/doc/${d.id}`} className="thumb" tabIndex={-1} aria-hidden>
        {none ? <span /> : <img src={`/api/covers/${d.id}`} alt="" loading="lazy" onError={() => setNone(true)} />}
      </Link>
      <div>
        <h3><Link href={`/doc/${d.id}`}>{d.title}</Link></h3>
        <p className="meta"><Type of={d.doc_type} /><span>{d.page_count} {d.page_count === 1 ? "page" : "pages"}</span>{d.year && <span>{d.year}</span>}{d.authors[0] && <span>{d.authors.slice(0, 3).join(", ")}</span>}</p>
        {children}
      </div>
    </article>
  );
}
