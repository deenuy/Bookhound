"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useRef, type KeyboardEvent } from "react";
import { Problem, useApi } from "@/components/ui";
import { CatalogueHealth } from "./Catalogue";
import { Evaluations } from "./Evaluations";
import { Conversations } from "./Conversations";
import { QualityOverview } from "./Overview";
import { PipelineHealth, CollectionsPanel } from "./Pipeline";
import { CannotFind, QueryDiagnostics, SearchesWithoutClicks, SearchPerformance } from "./Search";
import { SearchProgress } from "./Progress";
import { Scorecard } from "./Scorecard";
import { TABS, tabOf, type Quality as Data, type Tab } from "./model";

// The tab is in the address, so a tab can be linked to and the back button works. The figures come from one request.
export default function Page() {
  return <Suspense fallback={<p className="quiet" role="status">Loading the figures…</p>}><Quality /></Suspense>;
}

function Quality() {
  const { data, error } = useApi<Data>("/quality");
  const params = useSearchParams(), router = useRouter();
  const tab = tabOf(params.get("tab"));
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const go = (to: Tab) => router.replace(to === "overview" ? "/quality" : `/quality?tab=${to}`, { scroll: false });

  // The arrow keys move between tabs, as the tabs pattern asks, and the chosen tab opens at once.
  const keys = (e: KeyboardEvent) => {
    const at = TABS.findIndex(([key]) => key === tab);
    const to = e.key === "ArrowRight" ? (at + 1) % TABS.length : e.key === "ArrowLeft" ? (at - 1 + TABS.length) % TABS.length : e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1 : -1;
    if (to < 0) return;
    e.preventDefault();
    go(TABS[to][0]);
    buttons.current[to]?.focus();
  };

  return (
    <div className="qpage">
      <h1>Quality</h1>
      <div role="tablist" aria-label="Quality sections" className="qp-tabs" onKeyDown={keys}>
        {TABS.map(([key, name], i) => (
          <button key={key} ref={(el) => { buttons.current[i] = el; }} type="button" role="tab" id={`tab-${key}`} aria-selected={tab === key} aria-controls={`panel-${key}`} tabIndex={tab === key ? 0 : -1} onClick={() => go(key)}>
            {name}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="qp-panel">
        {!data ? (error ? <Problem text={error} /> : <p className="quiet" role="status">Loading the figures…</p>) : <Panel tab={tab} q={data} />}
      </div>
    </div>
  );
}

function Panel({ tab, q }: { tab: Tab; q: Data }) {
  switch (tab) {
    case "overview": return <QualityOverview q={q} />;
    case "conversations": return <Conversations />;
    case "scorecard": return <Scorecard />;
    case "search": return (
      <>
        <SearchProgress />
        <section aria-labelledby="qp-performance"><h2 id="qp-performance">Search performance, last 30 days</h2><SearchPerformance q={q} /></section>
        <section aria-labelledby="qp-queries"><h2 id="qp-queries">Queries</h2><p className="quiet">The queries you searched most, with what each one found. Choose what to sort by.</p><QueryDiagnostics q={q} /></section>
        <SearchesWithoutClicks q={q} />
        <CannotFind q={q} />
      </>
    );
    case "catalogue": return <CatalogueHealth q={q} />;
    case "evaluations": return <Evaluations q={q} />;
    case "pipeline": return (<><PipelineHealth q={q} /><CollectionsPanel /></>);
  }
}
