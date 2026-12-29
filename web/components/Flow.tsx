"use client";
// The pipeline as one flow with its decisions. The words, the ways and the places come from ai/bookhound/ingestion/flow.py, which is compared with the graph that runs.
import css from "./Flow.module.css";
import { Icon, type IconName } from "./Icon";

type Kind = "start" | "step" | "model" | "choice" | "queue" | "ready" | "gaps" | "failed" | "person";
type Tech = "langgraph" | "postgres" | "pgvector" | "model" | "langfuse" | "library" | "code" | "files" | "off";
type Node = { id: string; kind: Kind; x: number; y: number; words: string; about: string; model: string | null; graph: boolean; off: boolean; uses: [Tech, string][] };
type Way = { from: string; to: string; words: string; corners: [number, number][] };
type When = "answer" | "test" | "trace" | "evaluator";
export type Flow = { size: [number, number]; nodes: Node[]; ways: Way[]; frames: { name: string; asks: string; top: number; bottom: number; tech: Tech; runs: string }[];
  steps: { id: string; does: string; scores: { name: string; when: When; about: string }[] }[]; when: Record<When, string>; evaluators: boolean;
  inner: { id: string; words: string; left: number; top: number; right: number; bottom: number }[]; notes: { words: string; facts: string[]; x: number; y: number }[]; tech: Record<Tech, string>; files: string[] };

const SIZES: Record<Kind, [number, number]> = { start: [104, 46], step: [186, 50], model: [186, 50], person: [186, 34], choice: [124, 80], queue: [148, 44], ready: [186, 32], gaps: [186, 32], failed: [186, 32] }, ROW = 19;
/** A box is as high as what it says: its name, the name of its node, the books in it, and a row for each thing it uses. */
const sizeOf = (n: Node): [number, number] => { const [w, h] = SIZES[n.kind]; return [w, h + n.uses.length * ROW + (["ready", "gaps", "failed"].includes(n.kind) ? 18 : 0) + (n.kind === "step" && !n.graph ? -16 : 0)]; };
const MARKS: Record<Tech, IconName> = { langgraph: "flow", postgres: "database", pgvector: "vector", model: "chip", langfuse: "trace", library: "container", code: "braces", files: "page", off: "recent" };
const Mark = ({ of, x, y, size = 13 }: { of: Tech; x: number; y: number; size?: number }) => <svg x={x} y={y} width={size} height={size} viewBox="0 0 24 24" className={`${css.mark} ${css[`t_${of}`]}`}><Icon name={MARKS[of]} /></svg>;
const stores = (tech: Tech) => tech === "postgres" || tech === "pgvector";

/** Where a line that comes from (or goes to) `p` meets the edge of a shape. Lines are only level or upright. */
function edge(n: Node, [px, py]: [number, number]): [number, number] {
  const [w, h] = sizeOf(n);
  return Math.abs(px - n.x) > Math.abs(py - n.y) ? [n.x + (Math.sign(px - n.x) * w) / 2, n.y] : [n.x, n.y + (Math.sign(py - n.y) * h) / 2];
}

/** The line with round corners, and the place of its words: beside the shape it leaves, and above a level line. */
function route(a: Node, b: Node, corners: [number, number][]) {
  const pts = [edge(a, corners[0] ?? [b.x, b.y]), ...corners, edge(b, corners.at(-1) ?? [a.x, a.y])], R = 10;
  let d = `M${pts[0]}`;
  pts.slice(1, -1).forEach((c, i) => {
    const to = (p: [number, number]) => { const l = Math.hypot(p[0] - c[0], p[1] - c[1]), r = Math.min(R, l / 2); return [c[0] + ((p[0] - c[0]) / l) * r, c[1] + ((p[1] - c[1]) / l) * r]; };
    d += `L${to(pts[i])}Q${c} ${to(pts[i + 2])}`;
  });
  const [[x, y], [tx, ty]] = pts, left = tx < x, up = ty < y, corner = corners.length > 0;
  const say = y !== ty ? (up ? { x: tx + 14, y: ty - 6 } : { x: x + 7, y: y + 17 }) : corner ? { x: tx - 6, y: y - 12, end: true } : { x: x + (left ? -6 : 6), y: y - 7, end: left };
  return { d: `${d}L${pts.at(-1)}`, say };
}

function Shape({ n }: { n: Node }) {
  const [w, h] = sizeOf(n), x = n.x - w / 2, y = n.y - h / 2;
  if (n.kind === "choice") return <path d={`M${n.x} ${y}L${x + w} ${n.y}L${n.x} ${y + h}L${x} ${n.y}Z`} strokeLinejoin="round" />;
  if (n.kind === "queue") return <><path d={`M${x} ${y + 7}v${h - 14}a${w / 2} 7 0 0 0 ${w} 0v${14 - h}`} /><ellipse cx={n.x} cy={y + 7} rx={w / 2} ry={7} /></>;
  return <rect x={x} y={y} width={w} height={h} rx={n.kind === "start" ? h / 2 : n.kind === "step" ? 10 : 16} />;
}

function Label({ n, count }: { n: Node; count?: number }) {
  const lines = n.words.split("\n"), [w, h] = sizeOf(n), left = n.x - w / 2, top = n.y - h / 2;
  if (n.kind === "choice" || n.kind === "start") return <>{lines.map((l, i) => <text key={l} x={n.x} y={n.y + 4.5 - (lines.length - 1) * 8 + i * 16}>{l}</text>)}</>;
  const name = top + (n.kind === "queue" ? 31 : 21), rows = top + h - n.uses.length * ROW - 6;
  return <>
    <text x={n.x} y={name}>{lines[0]}</text>
    {n.graph && <><text x={n.x} y={name + 16} className={css.code}>{n.id}</text><Mark of="langgraph" x={left + w - 22} y={top + 7} size={15} /></>}
    {count !== undefined && <text x={n.x} y={name + 17} className={css.count}>{count.toLocaleString()}</text>}
    {n.uses.map(([tech, words], i) => <g key={words} className={css[`t_${tech}`]}><rect x={left + 6} y={rows + i * ROW} width={w - 12} height={ROW - 2} rx={5} className={css.chip} />
      <Mark of={tech} x={left + 10} y={rows + i * ROW + 2} /><text x={left + 27} y={rows + i * ROW + 12.5} className={stores(tech) ? css.table : css.use}>{words}</text></g>)}
  </>;
}

const LEGEND: [Kind, string][] = [["step", "Code"], ["model", "Calls a model"], ["choice", "Decision"], ["queue", "Queue"], ["person", "A person"]];

export function FlowPicture({ flow, now, counts }: { flow: Flow; now?: string; counts?: Record<string, number> }) {
  const at = new Map(flow.nodes.map((n) => [n.id, n])), [w, h] = flow.size;
  return (
    <>
      <ul className={css.legend} aria-hidden="true">{LEGEND.map(([k, name]) => <li key={k}><svg viewBox="-1 -1 30 20" width="30" height="20" className={css[k]}>
        {k === "choice" ? <path d="M14 0L28 9L14 18L0 9Z" /> : k === "queue" ? <><path d="M3 3v12a11 3 0 0 0 22 0V3" /><ellipse cx="14" cy="3" rx="11" ry="3" /></> : <rect width="28" height="18" rx={k === "model" || k === "person" ? 9 : 4} />}</svg>{name}</li>)}
        <li><svg viewBox="-1 -1 30 20" width="30" height="20" className={`${css.step} ${css.idle}`}><rect width="28" height="18" rx="4" /></svg>Off now</li>
        {now && <li><svg viewBox="-2 -2 32 22" width="30" height="20" className={css.now}><rect width="28" height="18" rx="4" /></svg>Running now</li>}</ul>
      <ul className={css.legend} aria-hidden="true"><li>What a step uses and writes to:</li>{(Object.keys(MARKS) as Tech[]).map((k) => <li key={k}><span className={`${css.badge} ${css[`t_${k}`]}`}><Icon name={MARKS[k]} /></span>{flow.tech[k]}{k === "langgraph" && " node"}{k === "postgres" && " table"}{k === "pgvector" && " column"}</li>)}</ul>
      <div className={css.scroll}>
        <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label="The pipeline as one flow with its decisions. The list below says the same in words." className={css.flow}>
          <defs><marker id="flow-tip" viewBox="0 0 8 8" refX="6.5" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0.6L7.4 4L0 7.4z" className={css.tip} /></marker></defs>
          {flow.frames.map((f) => <g key={f.name}><rect x={1} y={f.top + 1} width={w - 2} height={f.bottom - f.top - 2} rx={16} className={css.frame} />
            <text x={20} y={f.top + 32} className={css.title}>{f.name}<tspan dx={12} className={css.asks}>{f.asks}</tspan></text>
            <text x={w - 42} y={f.top + 32} className={css.runs}>{f.runs}</text><Mark of={f.tech} x={w - 36} y={f.top + 19} size={17} /></g>)}
          {flow.inner.map((inner) => <g key={inner.id} className={inner.id === now ? `${css.inner} ${css.now}` : css.inner}><rect x={inner.left} y={inner.top} width={inner.right - inner.left} height={inner.bottom - inner.top} rx={14} />
            <text x={inner.left + 12} y={inner.top + 20}>{inner.words}</text><text x={inner.left + 12} y={inner.top + 36} className={css.code}>{inner.id}</text></g>)}
          {flow.notes.map((n) => <text key={n.words} x={n.x} y={n.y}>{n.words}{n.facts.map((f) => <tspan key={f} x={n.x} dy={22} className={css.fact}>{f}</tspan>)}</text>)}
          {flow.ways.map((v) => { const a = at.get(v.from)!, b = at.get(v.to)!, r = route(a, b, v.corners); return <g key={`${v.from} ${v.to}`}><path d={r.d} className={css.way} markerEnd="url(#flow-tip)" />
            {v.words && <text x={r.say.x} y={r.say.y} className={css.word} textAnchor={r.say.end ? "end" : "start"}>{v.words}</text>}</g>; })}
          {flow.nodes.map((n) => <g key={n.id} className={`${css.node} ${css[n.kind]} ${n.kind === "model" && !n.model && !n.off ? css.off : ""} ${n.off ? css.idle : ""} ${n.id === now ? css.now : ""}`}><title>{n.about}</title><Shape n={n} /><Label n={n} count={counts?.[n.id]} /></g>)}
        </svg>
      </div>
    </>
  );
}

/** What each step of an answer has to make sure of, and where that can be seen in Langfuse. A score that nothing sends now says so. */
export function StepTable({ flow }: { flow: Flow }) {
  const name = (id: string) => flow.nodes.find((n) => n.id === id)?.words ?? "The whole answer";
  return <div className={css.scroll}><table className={css.steps}>
    <thead><tr><th scope="col">Step</th><th scope="col">What it makes sure of</th><th scope="col">Scores in Langfuse</th></tr></thead>
    <tbody>{flow.steps.map((s) => <tr key={s.id}><th scope="row">{name(s.id)}{s.id && <code>{s.id}</code>}</th><td>{s.does}</td>
      <td>{s.scores.length ? <ul>{s.scores.map((x) => <li key={x.name} title={x.about}><code>{x.name}</code><span>{flow.when[x.when]}{x.when === "evaluator" && !flow.evaluators && ". Off now"}</span></li>)}</ul> : "None of its own"}</td></tr>)}</tbody>
  </table></div>;
}

/** The same in words, for a screen reader and for anybody who likes a list better. */
export function FlowList({ flow }: { flow: Flow }) {
  const name = (id: string) => flow.nodes.find((n) => n.id === id)!.words.replace("\n", " ");
  return <ol>{flow.nodes.map((n) => { const ways = flow.ways.filter((v) => v.from === n.id); return <li key={n.id}><b>{name(n.id)}</b>{n.off && " (off now)"}{(n.kind === "step" || n.kind === "model") && <> <code>{n.id}</code></>}: {n.about}{" "}
    {n.uses.length > 0 && <span>{n.uses.map(([tech, words]) => `${stores(tech) ? "Writes to" : flow.tech[tech]}${stores(tech) ? "" : ":"} ${words}`).join(". ")}. </span>}
    {ways.length > 0 && <span>{ways.map((v) => `${v.words ? `${v.words[0].toUpperCase()}${v.words.slice(1)}` : "Then"}: ${name(v.to)}`).join(". ")}.</span>}</li>; })}</ol>;
}
