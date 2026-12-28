"use client";
// The pipeline as one flow with its decisions. The words, the ways and the places come from ai/bookhound/ingestion/flow.py, which is compared with the graph that runs.
import css from "./Flow.module.css";

type Kind = "start" | "step" | "model" | "choice" | "queue" | "ready" | "gaps" | "failed";
type Node = { id: string; kind: Kind; x: number; y: number; words: string; about: string; model: string | null };
type Way = { from: string; to: string; words: string; corners: [number, number][] };
export type Flow = { size: [number, number]; nodes: Node[]; ways: Way[]; frames: { name: string; asks: string; top: number; bottom: number }[];
  inner: { id: string; words: string; left: number; top: number; right: number; bottom: number }; around: { words: string; facts: string[]; x: number; y: number }; files: string[] };

const SIZES: Record<Kind, [number, number]> = { start: [104, 46], step: [136, 54], model: [136, 68], choice: [124, 80], queue: [112, 58], ready: [136, 46], gaps: [136, 46], failed: [136, 46] };
const short = (model: string | null) => model?.replace(/^.*\/|:.*$/g, "") ?? "off";

/** Where a line that comes from (or goes to) `p` meets the edge of a shape. Lines are only level or upright. */
function edge(n: Node, [px, py]: [number, number]): [number, number] {
  const [w, h] = SIZES[n.kind];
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
  const [w, h] = SIZES[n.kind], x = n.x - w / 2, y = n.y - h / 2;
  if (n.kind === "choice") return <path d={`M${n.x} ${y}L${x + w} ${n.y}L${n.x} ${y + h}L${x} ${n.y}Z`} strokeLinejoin="round" />;
  if (n.kind === "queue") return <><path d={`M${x} ${y + 7}v${h - 14}a${w / 2} 7 0 0 0 ${w} 0v${14 - h}`} /><ellipse cx={n.x} cy={y + 7} rx={w / 2} ry={7} /></>;
  return <rect x={x} y={y} width={w} height={h} rx={n.kind === "step" ? 10 : h / 2} />;
}

function Label({ n, count }: { n: Node; count?: number }) {
  const lines = [...n.words.split("\n"), ...(count === undefined ? [] : [count.toLocaleString()])], step = n.kind === "step" || n.kind === "model", top = n.y + 4.5 - (lines.length - 1) * 8 + (n.kind === "queue" ? 5 : 0) - (n.kind === "model" ? 13 : step ? 8 : 0);
  return <>
    {lines.map((l, i) => <text key={l} x={n.x} y={top + i * 16} className={count !== undefined && i ? css.model : undefined}>{l}</text>)}
    {step && <text x={n.x} y={top + 16} className={css.code}>{n.id}</text>}
    {n.kind === "model" && <text x={n.x} y={top + 32} className={css.model}>{short(n.model)}</text>}
  </>;
}

const LEGEND: [Kind, string][] = [["step", "Code"], ["model", "Calls a model"], ["choice", "Decision"], ["queue", "Queue in Postgres"]];

export function FlowPicture({ flow, now, counts }: { flow: Flow; now?: string; counts?: Record<string, number> }) {
  const at = new Map(flow.nodes.map((n) => [n.id, n])), [w, h] = flow.size, { inner } = flow;
  return (
    <>
      <ul className={css.legend} aria-hidden="true">{LEGEND.map(([k, name]) => <li key={k}><svg viewBox="-1 -1 30 20" width="30" height="20" className={css[k]}>
        {k === "choice" ? <path d="M14 0L28 9L14 18L0 9Z" /> : k === "queue" ? <><path d="M3 3v12a11 3 0 0 0 22 0V3" /><ellipse cx="14" cy="3" rx="11" ry="3" /></> : <rect width="28" height="18" rx={k === "model" ? 9 : 4} />}</svg>{name}</li>)}
        {now && <li><svg viewBox="-2 -2 32 22" width="30" height="20" className={css.now}><rect width="28" height="18" rx="4" /></svg>Running now</li>}</ul>
      <div className={css.scroll}>
        <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label="The pipeline as one flow with its decisions. The list below says the same in words." className={css.flow}>
          <defs><marker id="flow-tip" viewBox="0 0 8 8" refX="6.5" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0.6L7.4 4L0 7.4z" className={css.tip} /></marker></defs>
          {flow.frames.map((f) => <g key={f.name}><rect x={1} y={f.top + 1} width={w - 2} height={f.bottom - f.top - 2} rx={16} className={css.frame} />
            <text x={20} y={f.top + 32} className={css.title}>{f.name}<tspan dx={12} className={css.asks}>{f.asks}</tspan></text></g>)}
          <g className={inner.id === now ? `${css.inner} ${css.now}` : css.inner}><rect x={inner.left} y={inner.top} width={inner.right - inner.left} height={inner.bottom - inner.top} rx={14} />
            <text x={inner.left + 12} y={inner.top + 20}>{inner.words}</text><text x={inner.left + 12} y={inner.top + 36} className={css.code}>{inner.id}</text></g>
          <text x={flow.around.x} y={flow.around.y}>{flow.around.words}{flow.around.facts.map((f) => <tspan key={f} x={flow.around.x} dy={26} className={css.fact}>{f}</tspan>)}</text>
          {flow.ways.map((v) => { const a = at.get(v.from)!, b = at.get(v.to)!, r = route(a, b, v.corners); return <g key={`${v.from} ${v.to}`}><path d={r.d} className={css.way} markerEnd="url(#flow-tip)" />
            {v.words && <text x={r.say.x} y={r.say.y} className={css.word} textAnchor={r.say.end ? "end" : "start"}>{v.words}</text>}</g>; })}
          {flow.nodes.map((n) => <g key={n.id} className={`${css.node} ${css[n.kind]} ${n.kind === "model" && !n.model ? css.off : ""} ${n.id === now ? css.now : ""}`}><title>{n.about}</title><Shape n={n} /><Label n={n} count={counts?.[n.id]} /></g>)}
        </svg>
      </div>
    </>
  );
}

/** The same in words, for a screen reader and for anybody who likes a list better. */
export function FlowList({ flow }: { flow: Flow }) {
  const name = (id: string) => flow.nodes.find((n) => n.id === id)!.words.replace("\n", " ");
  return <ol>{flow.nodes.map((n) => { const ways = flow.ways.filter((v) => v.from === n.id); return <li key={n.id}><b>{name(n.id)}</b>{(n.kind === "step" || n.kind === "model") && <> <code>{n.id}</code></>}: {n.about}{" "}
    {ways.length > 0 && <span>{ways.map((v) => `${v.words ? `${v.words[0].toUpperCase()}${v.words.slice(1)}` : "Then"}: ${name(v.to)}`).join(". ")}.</span>}</li>; })}</ol>;
}
