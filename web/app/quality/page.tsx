"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, type KeyboardEvent } from "react";
import { Problem, useApi } from "@/components/ui";
import { CatalogueHealth } from "./Catalogue";
import { AnswerTests, SearchTests } from "./Evaluations";
import { Conversations } from "./Conversations";
import { QualityOverview } from "./Overview";
import { CollectionsPanel, FailedDocuments } from "./Documents";
import { CannotFind, QueryDiagnostics, SearchesWithoutClicks, SearchPerformance } from "./Search";
import { SearchProgress } from "./Progress";
import { Evaluators, Kinds, Targets, Understanding, Versions } from "./Scorecard";
import { Contents } from "./parts";
import { TABS, tabOf, type Quality as Data, type Scorecard, type Tab } from "./model";

// The tab is in the address, so a tab can be linked to and the back button works. Each tab answers one question: can I rely on it, are the answers good, does search find things, is the library sound.
export default function Page() {
  return <Suspense fallback={<p className="quiet" role="status">Loading the figures…</p>}><Quality /></Suspense>;
}

function Quality() {
  const { data, error } = useApi<Data>("/quality");
  const card = useApi<Scorecard>("/quality/scorecard"); // apart, because it comes from the AI service: the rest of the page does not need it
  const params = useSearchParams(), router = useRouter();
  const tab = tabOf(params.get("tab"));
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const go = (to: Tab) => router.replace(to === "overview" ? "/quality" : `/quality?tab=${to}`, { scroll: false });

  // A link to a section arrives before the figures do, so the page goes there once they are in.
  const ready = !!data && !!(card.data || card.error);
  useEffect(() => { if (ready && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView(); }, [ready]);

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
        {!data ? (error ? <Problem text={error} /> : <p className="quiet" role="status">Loading the figures…</p>) : <Panel tab={tab} q={data} card={card.data} problem={card.error} run={!!params.get("run")} />}
      </div>
    </div>
  );
}

function Panel({ tab, q, card, problem, run }: { tab: Tab; q: Data; card: Scorecard | null; problem: string; run: boolean }) {
  const compared = card?.compared.find((c) => c.suite === (tab === "search" ? "retrieval" : "answers"));
  const waiting = !card && (problem ? <Problem text={problem} /> : <p className="quiet" role="status">Loading the figures…</p>);
  switch (tab) {
    case "overview": return (
      <>
        <QualityOverview q={q} />
        {waiting || <Targets card={card!} />}
        <p className="quiet">Tokens, cost and the budget are on <Link href="/usage">AI usage</Link>.</p>
      </>
    );
    // A link to one conversation shows that one, and not everything else about answers.
    case "answers": return run ? <Conversations /> : (
      <>
        <Contents items={[["conversations", "Conversations"], ["understood", "Understanding"], ["tests", "Tests"], ["evaluators", "AI evaluators"]]} />
        <Conversations />
        {waiting || <><Understanding u={card!.understood} enough={card!.enough} /><Kinds kinds={card!.kinds} days={card!.days} /></>}
        <div id="tests"><AnswerTests q={q} />{compared && <Versions c={compared} />}</div>
        {card && <Evaluators card={card} />}
      </>
    );
    case "search": return (
      <>
        <Contents items={[["performance", "Performance"], ["tests", "Tests"], ["search-progress", "Over time"], ["queries", "Queries"], ["searches-without-clicks", "Without clicks"], ["reports", "Not found"]]} />
        <SearchPerformance q={q} />
        <div id="tests"><SearchTests q={q} />{compared && <Versions c={compared} />}</div>
        <SearchProgress />
        <QueryDiagnostics q={q} />
        <SearchesWithoutClicks q={q} />
        <CannotFind q={q} />
      </>
    );
    case "library": return <><CatalogueHealth q={q} /><FailedDocuments q={q} /><CollectionsPanel /></>;
  }
}
