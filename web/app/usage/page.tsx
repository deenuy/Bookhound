"use client";
import Link from "next/link";
import { useState } from "react";
import { useMe } from "@/components/Shell";
import { Problem, useApi } from "@/components/ui";
import { api } from "@/lib";

type Sums = { calls: number; input: number; cached: number; output: number; thinking: number; cost: number; unpriced: number; older: number; failed: number };
type Line = Sums & { name: string };
type Price = { model: string; kind: "text" | "embedding"; input_usd: number; cached_usd: number; output_usd: number; source: string; since: string; would_cost: number };
type Usage = {
  days: number; step: number; feature: string; owner: boolean; since: string | null; total: Sums & { wasted: number };
  buckets: { day: string; input: number; output: number; cost: number; calls: number }[];
  features: Line[]; models: (Line & { own: boolean | null; p50: number })[]; steps: Line[]; readers: Line[];
  questions: { n: number; typical: number | null; most: number | null; cost: number | null }; prices: Price[]; budget?: { usd: number; stop: boolean } | null; month?: number;
};

const FEATURES: Record<string, string> = { reading: "Reading new books", ask: "Ask", search: "Search", recommend: "Suggestions of books", online: "Find books online", eval: "Quality tests", other: "Everything else" };
const STEPS: Record<string, string> = { embed: "Vectors of passages", embed_query: "Vector of a search", ocr: "Reading a scanned page", identify: "Recognising a document", plan: "Planning a question", reflect: "Deciding what is missing", coach_write: "Writing what to say aloud", coach_shorten: "Shortening long sentences", exercise: "Setting a question to practise", intent: "Reading a reply", mark: "Marking a reply", exec_write: "Writing a briefing", exec_board: "Setting a question of the CFO", exec_mark: "Marking a reply on a decision", exec_credit: "Checking what a reply gets credit for",
  write: "Writing an answer", verify: "Checking statements", suggest: "Suggesting questions", rerank: "Reordering results", decide: "Quick checks", progress: "Explaining progress" };
const PERIODS = [[7, "7 days"], [30, "30 days"], [90, "90 days"], [365, "A year"]] as const;

const tokens = (n: number) => n.toLocaleString(undefined, { notation: "compact", maximumFractionDigits: 1 });
const usd = (n: number) => (n > 0 && n < 0.01 ? "under $0.01" : n.toLocaleString("en-US", { style: "currency", currency: "USD" }));
const rate = (n: number) => `$${n.toLocaleString("en-US", { maximumFractionDigits: 4 })}`;
const count = (n: number, one: string) => `${n.toLocaleString()} ${n === 1 ? one : `${one}s`}`;
const date = (day: string) => new Date(`${day}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });
const today = () => new Date().toLocaleDateString("en-CA");
/** A cost that is not known is never shown as nothing. */
const cost = (s: Sums) => (s.unpriced === s.calls ? "no price" : s.unpriced ? `${usd(s.cost)} and more` : usd(s.cost));

function Table({ head, lines, label }: { head: string; lines: Line[]; label: (l: Line) => React.ReactNode }) {
  const all = Math.max(1, lines.reduce((a, l) => a + l.input + l.output, 0));
  return (
    <div className="sideways"><table><thead><tr><th>{head}</th><th>Calls</th><th>Tokens in</th><th>Tokens out</th><th>Share of tokens</th><th>Cost</th><th>Unusable</th></tr></thead>
      <tbody>{lines.map((l) => { const share = (l.input + l.output) / all; return <tr key={l.name}><th>{label(l)}</th><td>{l.calls.toLocaleString()}</td><td>{tokens(l.input)}</td><td>{tokens(l.output)}</td>
        <td><span className="share"><i style={{ width: `${share * 100}%` }} /></span> {share > 0 && share < 0.01 ? "under 1" : Math.round(share * 100)}%</td><td>{cost(l)}</td><td>{l.failed || ""}</td></tr>; })}</tbody></table></div>
  );
}

export default function Page() {
  const { me } = useMe();
  const [days, setDays] = useState(30), [feature, setFeature] = useState("");
  const { data, error, reload } = useApi<Usage>(`/usage?days=${days}&feature=${feature}`);
  const [said, setSaid] = useState({ where: "", text: "", bad: false });
  const run = (where: string, work: Promise<unknown>, text: (r: any) => string) => work.then((r) => { setSaid({ where, text: text(r), bad: false }); reload(); return true; }, (e) => { setSaid({ where, text: e.message, bad: true }); return false; });
  const Said = ({ at }: { at: string }) => said.where !== at ? null : said.bad ? <Problem text={said.text} /> : <p className="quiet" role="status">{said.text}</p>;
  if (!data) return <Problem text={error} />;
  const t = data.total, sum = t.input + t.output, top = Math.max(1, ...data.buckets.map((b) => b.input + b.output));
  const named = new Set(data.prices.map((p) => p.model));
  const missing = data.models.filter((m) => m.own === false && m.unpriced > 0).map((m) => m.name);
  return (
    <div className="quality usage">
      <h1>AI usage</h1>
      <p className="quiet">Every call to a model, with its tokens and what it cost. {data.owner ? "It covers the whole library, with the work that no reader asked for." : "It covers the calls made for you."} Questions and book text are not kept here.</p>
      <div className="controls">
        <div className="segmented" role="group" aria-label="Period">{PERIODS.map(([n, name]) => <button key={n} aria-pressed={days === n} onClick={() => setDays(n)}>{name}</button>)}</div>
        <label>For <select value={feature} onChange={(e) => setFeature(e.target.value)}><option value="">everything</option>{Object.entries(FEATURES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      </div>
      <Problem text={error} />
      <dl className="tiles">
        <div><dt>Cost</dt><dd>{cost(t)}</dd><dd className="quiet">{!t.calls ? "nothing was used" : t.unpriced ? `${count(t.unpriced, "call")} without a price` : t.older ? `without ${count(t.older, "call")} from before costs were kept` : t.cost ? "at the prices below" : "all on your own computers"}</dd></div>
        <div><dt>Tokens</dt><dd>{tokens(sum)}</dd><dd className="quiet">{tokens(t.input)} in, {tokens(t.output)} out</dd></div>
        <div><dt>Calls</dt><dd>{t.calls.toLocaleString()}</dd><dd className="quiet">{t.cached ? `${Math.round((t.cached / t.input) * 100)}% of input was cached` : t.thinking ? `${tokens(t.thinking)} tokens of thinking` : `${tokens(t.calls ? sum / t.calls : 0)} tokens each`}</dd></div>
        <div><dt>A typical question</dt><dd>{data.questions.typical == null ? "none yet" : tokens(data.questions.typical)}</dd><dd className="quiet">{data.questions.n ? `tokens. The largest of ${data.questions.n.toLocaleString()} took ${tokens(data.questions.most!)}` : "asked in this period"}</dd></div>
        <div><dt>Without a usable answer</dt><dd>{t.failed.toLocaleString()}</dd><dd className="quiet">{t.failed ? `calls, ${tokens(t.wasted)} tokens spent` : "calls"}</dd></div>
      </dl>
      <section>
        <h2>Tokens each {data.step === 1 ? "day" : "week"}</h2>
        <div className="bars" style={{ gridTemplateColumns: `repeat(${data.buckets.length}, 1fr)` }} role="img" aria-label={`Tokens in each ${data.step === 1 ? "day" : "week"}, ${tokens(sum)} in all. The table below has the numbers.`}>
          {data.buckets.map((b) => <span key={b.day} data-tip={`${data.step === 1 ? "" : "Week from "}${date(b.day)}: ${tokens(b.input + b.output)} tokens, ${count(b.calls, "call")}, ${usd(b.cost)}`}><i style={{ height: `${((b.input + b.output) / top) * 100}%` }} /></span>)}
        </div>
        <p className="ends quiet"><span>{date(data.buckets[0].day)}</span><span>Today</span></p>
        {data.since && <p className="quiet">Counting began on {date(data.since)}.</p>}
        <details><summary>Show the numbers</summary><table><thead><tr><th>{data.step === 1 ? "Day" : "Week from"}</th><th>Calls</th><th>Tokens in</th><th>Tokens out</th><th>Cost</th></tr></thead>
          <tbody>{data.buckets.filter((b) => b.calls).reverse().map((b) => <tr key={b.day}><th>{date(b.day)}</th><td>{b.calls.toLocaleString()}</td><td>{Math.round(b.input).toLocaleString()}</td><td>{Math.round(b.output).toLocaleString()}</td><td>{usd(b.cost)}</td></tr>)}</tbody></table></details>
      </section>
      {t.calls > 0 && <>
        <section><h2>What it was for</h2><Table head="Feature" lines={data.features} label={(l) => FEATURES[l.name] ?? l.name} /></section>
        <section><h2>Models</h2>
          <div className="sideways"><table><thead><tr><th>Model</th><th>Runs on</th><th>Calls</th><th>Tokens in</th><th>Tokens out</th><th>Typical time</th><th>Cost</th></tr></thead>
            <tbody>{data.models.map((m) => <tr key={m.name}><th>{m.name}</th><td>{m.own === false ? "a service" : m.own ? "your computers" : "not recorded"}</td><td>{m.calls.toLocaleString()}</td><td>{tokens(m.input)}</td><td>{tokens(m.output)}</td><td>{m.p50 < 1000 ? `${Math.round(m.p50)} ms` : `${(m.p50 / 1000).toFixed(1)} s`}</td><td>{cost(m)}</td></tr>)}</tbody></table></div>
        </section>
        <section><h2>Steps</h2><Table head="Step" lines={data.steps} label={(l) => STEPS[l.name] ?? l.name.replaceAll("_", " ")} /></section>
        {data.readers.length > 1 && <section><h2>Readers</h2><Table head="For" lines={data.readers} label={(l) => (!l.name ? "The library itself" : l.name === me.user ? "You" : l.name)} /></section>}
      </>}
      {data.owner && <section>
        <h2>Budget for a month</h2>
        <p>{usd(data.month ?? 0)} spent this month{data.budget ? ` of ${usd(data.budget.usd)}` : ". No budget is set"}.</p>
        {data.budget && <div className="meter" role="meter" aria-label="Budget spent" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.min(100, Math.round(((data.month ?? 0) / Math.max(data.budget.usd, 0.01)) * 100))}><i style={{ width: `${Math.min(100, ((data.month ?? 0) / Math.max(data.budget.usd, 0.01)) * 100)}%` }} /></div>}
        <form className="line" key={`${data.budget?.usd} ${data.budget?.stop}`} onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); void run("budget", api("/usage/budget", { method: "PUT", body: { usd: f.get("usd") ? Number(f.get("usd")) : null, stop: f.has("stop") } }), () => (f.get("usd") ? "Budget saved." : "Budget removed.")); }}>
          <label>US dollars<input name="usd" type="number" min={0} step="any" defaultValue={data.budget?.usd ?? ""} placeholder="none" /></label>
          <label className="switch"><input type="checkbox" name="stop" defaultChecked={data.budget?.stop ?? true} /> Stop paid calls when it is spent</label>
          <button>Save budget</button>
        </form>
        <Said at="budget" />
        <p className="quiet">Models on your own computers go on working, whatever the budget. A service without a price can not be counted, so give it a price first. The invoice of the service is what you pay, and this is an estimate of it.</p>
      </section>}
      <section>
        <h2>Prices</h2>
        {missing.length > 0 && <Problem text={`No price for ${missing.join(", ")}, so its cost is not in the numbers above.`} />}
        {data.prices.length > 0 ? <div className="sideways"><table><thead><tr><th>Model</th><th>In</th><th>Cached in</th><th>Out</th><th>Since</th><th>This work would cost</th></tr></thead>
          <tbody>{data.prices.map((p) => <tr key={p.model}><th>{p.model}{/^https:\/\//.test(p.source) && <> <a href={p.source} target="_blank" rel="noreferrer">source</a></>}</th><td>{rate(p.input_usd)}</td><td>{rate(p.cached_usd)}</td><td>{p.kind === "embedding" ? "" : rate(p.output_usd)}</td><td>{date(p.since)}</td><td>{usd(p.would_cost)} <span className="quiet">{p.kind === "embedding" ? "for vectors" : "for reading and writing"}</span></td></tr>)}</tbody></table></div>
          : <p>No prices yet, and none are needed while every model runs on your own computers. Add the price of a service you think of using, and see what this work would have cost there.</p>}
        <p className="quiet">US dollars for a million tokens. Services count tokens a little differently, so take &quot;would cost&quot; as a guide.</p>
        {data.owner && <details><summary>Add a price</summary>
          <form className="fields" onSubmit={async (e) => { e.preventDefault(); const form = e.currentTarget, f = new FormData(form), n = (k: string) => (f.get(k) ? Number(f.get(k)) : null);
            if (await run("price", api("/usage/prices", { body: { model: f.get("model"), kind: f.get("kind"), input: n("input"), cached: n("cached"), output: n("output"), source: f.get("source"), since: f.get("since") } }), (r) => `Price saved.${r.rated ? ` ${count(r.rated, "call")} now ${r.rated === 1 ? "has" : "have"} a cost.` : ""}`)) form.reset(); }}>
            <label>Model, exactly as in .env<input name="model" required maxLength={200} list="unpriced" autoComplete="off" /></label>
            <datalist id="unpriced">{data.models.filter((m) => !named.has(m.name)).map((m) => <option key={m.name} value={m.name} />)}</datalist>
            <label>Used for<select name="kind"><option value="text">reading and writing</option><option value="embedding">vectors</option></select></label>
            <label>Tokens in<input name="input" type="number" min={0} step="any" required /></label>
            <label>Tokens in that were cached, if cheaper<input name="cached" type="number" min={0} step="any" /></label>
            <label>Tokens out, not needed for vectors<input name="output" type="number" min={0} step="any" /></label>
            <label>Page where you read it<input name="source" type="url" placeholder="https://" /></label>
            <label>Holds from<input name="since" type="date" required defaultValue={today()} /></label>
            <p className="quiet">When a price changes, add it again with the new date. The same date corrects a mistake.</p>
            <div className="actions"><button className="main">Save price</button></div>
          </form>
        </details>}
        <Said at="price" />
      </section>
      <p className="quiet">For a single question step by step, see the traces in Langfuse. For whether the answers are good, see <Link href="/quality">Quality</Link>.</p>
    </div>
  );
}
