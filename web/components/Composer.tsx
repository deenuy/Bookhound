"use client";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { searchHref } from "@/lib";
import { useAgentBox, useAgents } from "./Agents";
import { Icon } from "./Icon";
import { NameCheck } from "./NameCheck";

/** The one box for searching and asking. The switch says which, and Enter or the arrow does it. */
export function Composer({ value = "", asking = false, notebook, mode, type, placeholder, focus }: { value?: string; asking?: boolean; notebook?: number | null; mode?: string; type?: string; placeholder?: string; focus?: boolean }) {
  const router = useRouter(), box = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(value), [ask, setAsk] = useState(asking), [agent, setAgent] = useState(""), { agents } = useAgents();
  useEffect(() => setText(value), [value]);
  const go = () => text.trim() && router.push(searchHref({ [ask ? "ask" : "q"]: text.trim(), nb: notebook, ...(ask ? { agent } : { mode, type }) }));
  const call = useAgentBox({ agents: ask ? agents : [], text, setText, box, chosen: agent, onChoose: setAgent, below: true });
  const pick = (a: boolean) => { setAsk(a); box.current?.focus(); };
  return (
    <>
    <form className="composer" onSubmit={(e) => { e.preventDefault(); go(); }}>
      {call.lead}
      <input ref={box} value={text} {...call.field} onChange={(e) => { setText(e.target.value); call.moved(e.target); }} onSelect={(e) => call.moved(e.currentTarget)} onKeyDown={call.key} aria-label={ask ? "Ask your library" : "Search your library"} placeholder={placeholder ?? (ask ? "Ask your library a question" : "Search for a title or phrase")} autoFocus={focus} />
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
