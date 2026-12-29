"use client";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { searchHref } from "@/lib";
import { Icon } from "./Icon";
import { NameCheck } from "./NameCheck";

/** The one box for searching and asking. The switch says which, and Enter or the arrow does it. */
export function Composer({ value = "", asking = false, notebook, mode, type, placeholder, focus }: { value?: string; asking?: boolean; notebook?: number | null; mode?: string; type?: string; placeholder?: string; focus?: boolean }) {
  const router = useRouter(), box = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(value), [ask, setAsk] = useState(asking);
  useEffect(() => setText(value), [value]);
  const go = () => text.trim() && router.push(searchHref({ [ask ? "ask" : "q"]: text.trim(), nb: notebook, ...(!ask && { mode, type }) }));
  const pick = (a: boolean) => { setAsk(a); box.current?.focus(); };
  return (
    <>
    <form className="composer" onSubmit={(e) => { e.preventDefault(); go(); }}>
      <input ref={box} value={text} onChange={(e) => setText(e.target.value)} aria-label={ask ? "Ask your library" : "Search your library"} placeholder={placeholder ?? (ask ? "Ask your library a question" : "Search for a title or phrase")} autoFocus={focus} />
      <div className="segmented" role="group" aria-label="Search or ask">
        <button type="button" aria-pressed={!ask} data-click="mode.search" onClick={() => pick(false)}>Search</button>
        <button type="button" aria-pressed={ask} data-click="mode.ask" onClick={() => pick(true)}>Ask</button>
      </div>
      <button className="main round" data-click="go" aria-label={ask ? "Ask" : "Search"} title={ask ? "Ask" : "Search"} disabled={!text.trim()}><Icon name={ask ? "send" : "search"} /></button>
    </form>
    {ask && <NameCheck text={text} notebook={notebook} onUse={(t) => { setText(t); box.current?.focus(); }} />}
    </>
  );
}
