"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { searchHref } from "@/lib";

/** The one box for searching and asking. Enter does whichever was used last. */
export function Composer({ value = "", asking = false, notebook, mode, type, placeholder = "Search for a title or phrase, or ask a question", focus }: { value?: string; asking?: boolean; notebook?: number | null; mode?: string; type?: string; placeholder?: string; focus?: boolean }) {
  const router = useRouter();
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const go = (key: "q" | "ask") => text.trim() && router.push(searchHref({ [key]: text.trim(), nb: notebook, ...(key === "q" && { mode, type }) }));
  return (
    <form className="composer" onSubmit={(e) => { e.preventDefault(); go(asking ? "ask" : "q"); }}>
      <input value={text} onChange={(e) => setText(e.target.value)} aria-label="Search or ask" placeholder={placeholder} autoFocus={focus} />
      <button type="button" className={asking ? "" : "main"} onClick={() => go("q")}>Search</button>
      <button type="button" className={asking ? "main" : ""} onClick={() => go("ask")}>Ask</button>
    </form>
  );
}
