"use client";
import { useEffect, useState } from "react";
import { RecentItem } from "@/components/Shell";
import { Problem, useApi } from "@/components/ui";
import { CHANGED, type Recent } from "@/lib";

export default function Page() {
  const { data, error, reload } = useApi<Recent[]>("/recent?limit=300");
  const [text, setText] = useState(""), [kind, setKind] = useState<"" | Recent["kind"]>("");
  useEffect(() => { addEventListener(CHANGED, reload); return () => removeEventListener(CHANGED, reload); }, [reload]);
  const shown = data?.filter((r) => (!kind || r.kind === kind) && r.text.toLowerCase().includes(text.trim().toLowerCase()));
  return (
    <div className="narrow">
      <h1>Recent</h1>
      <div className="filters">
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter" aria-label="Filter recent questions and searches" />
        <div className="segmented" role="group" aria-label="Show">{([["", "All"], ["ask", "Questions"], ["search", "Searches"]] as const).map(([k, l]) => <button key={k} aria-pressed={kind === k} onClick={() => setKind(k)}>{l}</button>)}</div>
      </div>
      <Problem text={error} />
      {shown?.length === 0 && <p className="empty">{data?.length ? "Nothing matches that filter." : "Questions you ask and searches you make appear here."}</p>}
      <div className="recents">{shown?.map((r) => <RecentItem key={`${r.kind}${r.id}/${r.notebook_id}`} r={r} detail={`${r.kind === "ask" ? "Question" : "Search"}, ${new Date(r.at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`} />)}</div>
    </div>
  );
}
