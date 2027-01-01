"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, type KeyboardEvent } from "react";
import { useApi } from "@/components/ui";
import { useAddress, type Change } from "./address";
import { CatalogueHealth } from "./Catalogue";
import { AnswerTests, SearchTests } from "./Evaluations";
import { Conversations } from "./Conversations";
import { Overview } from "./Overview";
import { CollectionsPanel, FailedDocuments } from "./Documents";
import { CannotFind, QueryDiagnostics, SearchesWithoutClicks, SearchPerformance } from "./Search";
import { SearchProgress } from "./Progress";
import { Evaluators, Kinds, Understanding, Versions } from "./Scorecard";
import { Retry, Segments, Skeleton } from "./parts";
import { TABS, tabOf, VIEWS, viewOf, type Quality as Data, type Scorecard, type Tab } from "./model";

// The tab and its open part are in the address, so both can be linked to. Each tab answers one question: can I rely on it, are the answers good, does search find things, is the library sound.
export default function Page() {
  return <Suspense fallback={<div className="qpage"><Skeleton what="the figures" /></div>}><Quality /></Suspense>;
}

function Quality() {
  const { data, error, reload } = useApi<Data>("/quality");
  const card = useApi<Scorecard>("/quality/scorecard"); // apart, because it comes from the AI service: the rest of the page does not need it
  const params = useSearchParams(), change = useAddress();
  const tab = tabOf(params.get("tab")), view = viewOf(tab, params.get("view"), typeof location === "undefined" ? "" : location.hash);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  // Filters and the selected conversation stay. The part of a tab belongs to that tab, and one linked conversation is left behind.
  const go = (to: Tab) => change({ tab: to === "overview" ? null : to, view: null, run: null });

  // A link to a section arrives before the figures do, so the page goes there once they are in.
  const ready = !!data && !!(card.data || card.error);
  useEffect(() => { if (ready && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView(); }, [ready, params]);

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
      <header className="qp-title"><h1>Quality</h1><Link className="button main" href="/review">Review answers</Link></header>
      <div role="tablist" aria-label="Quality sections" className="qp-tabs" onKeyDown={keys}>
        {TABS.map(([key, name], i) => (
          <button key={key} ref={(el) => { buttons.current[i] = el; }} type="button" role="tab" id={`tab-${key}`} aria-selected={tab === key} aria-controls={`panel-${key}`} tabIndex={tab === key ? 0 : -1} onClick={() => go(key)}>
            {name}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="qp-panel">
        {!data ? (error ? <Retry text={error} again={reload} /> : <Skeleton lines={8} what="the figures" />)
          : tab === "overview" ? <Overview q={data} card={card.data} problem={card.error} again={card.reload} params={params} change={change} />
          : <Part tab={tab} view={view} q={data} card={card.data} problem={card.error} again={card.reload} run={params.get("run")} change={change} />}
      </div>
    </div>
  );
}

function Part({ tab, view, q, card, problem, again, run, change }: { tab: Exclude<Tab, "overview">; view: string; q: Data; card: Scorecard | null; problem: string; again: () => void; run: string | null; change: Change }) {
  const compared = card?.compared.find((c) => c.suite === (tab === "search" ? "retrieval" : "answers"));
  const waiting = !card && (problem ? <Retry text={problem} again={again} /> : <Skeleton what="the figures" />);
  const inside = () => {
    switch (`${tab}/${view}`) {
      case "answers/conversations": return <Conversations />;
      case "answers/understanding": return waiting || <><Understanding u={card!.understood} enough={card!.enough} /><Kinds kinds={card!.kinds} days={card!.days} /></>;
      case "answers/tests": return <div id="tests"><AnswerTests q={q} />{compared && <Versions c={compared} />}</div>;
      case "answers/evaluators": return waiting || <Evaluators card={card!} />;
      case "search/performance": return <SearchPerformance q={q} />;
      case "search/queries": return <><QueryDiagnostics q={q} /><SearchesWithoutClicks q={q} /><CannotFind q={q} /></>;
      case "search/tests": return <div id="tests"><SearchTests q={q} />{compared && <Versions c={compared} />}</div>;
      case "search/progress": return <SearchProgress />;
      case "library/catalogue": return <CatalogueHealth q={q} />;
      case "library/failed": return <FailedDocuments q={q} />;
      case "library/collections": return <CollectionsPanel />;
    }
  };
  // A link to one conversation shows that one, and not everything else about answers.
  const side = tab === "answers" && view === "conversations" && !run ? "Last 30 days" : undefined;
  return <>{!(tab === "answers" && run) && <Segments items={VIEWS[tab]} on={view} onPick={(key) => change({ view: key })} side={side} />}{tab === "answers" && run ? <Conversations /> : inside()}</>;
}
