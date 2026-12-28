"use client";
// A picture of a LangGraph graph, laid out from its nodes and edges. It can be looked at and not changed.
import css from "./Workflow.module.css";

export type Graph = { name: string; file: string; nodes: string[]; edges: { from: string; to: string; conditional: boolean }[] };

const START = "__start__", END = "__end__";
const W = 164, H = 54, GAP = 34, LEFT = 44, LANE = 128, TOP = 84;

/** Every way that begins at the start is a row, and a node stands one place after the last node that leads to it. */
export function layout(g: Graph) {
  const next = (id: string) => g.edges.filter((e) => e.from === id && e.to !== id && e.to !== END).map((e) => e.to);
  const reach = (id: string, seen = new Set<string>()): Set<string> => { for (const n of next(id)) if (!seen.has(n)) { seen.add(n); reach(n, seen); } return seen; };
  const firsts = next(START).sort((a, b) => g.nodes.indexOf(a) - g.nodes.indexOf(b)), heads = firsts.filter((h) => !firsts.some((o) => o !== h && reach(o).has(h) && !reach(h).has(o)));
  const at = new Map<string, { lane: number; place: number }>();
  heads.forEach((head, lane) => {
    const walk = (id: string, place: number, path: string[]) => {
      const was = at.get(id);
      if (path.includes(id) || (was && (was.lane !== lane || was.place >= place))) return; // a way back, or a node that already has its place
      at.set(id, { lane, place });
      next(id).forEach((n) => walk(n, place + 1, [...path, id]));
    };
    walk(head, 0, []);
  });
  return { heads, at };
}

export function Workflow({ graph, names, rows, now }: { graph: Graph; names: Record<string, string>; rows?: Record<string, string>; now?: string }) {
  const { heads, at } = layout(graph), name = (id: string) => names[id] ?? id.replaceAll("_", " ");
  const x = (place: number) => LEFT + place * (W + GAP), y = (lane: number) => TOP + lane * LANE;
  const last = heads.map((_, lane) => Math.max(...[...at.values()].filter((p) => p.lane === lane).map((p) => p.place)));
  const width = x(Math.max(...last) + 1) + 30, height = TOP + (heads.length - 1) * LANE + H + 52;
  const line = (e: Graph["edges"][number]) => {
    const to = at.get(e.to), from = at.get(e.from) ?? (e.from === START && to ? { lane: to.lane, place: -1 } : undefined);
    if (!from) return "";
    const mid = y(from.lane) + H / 2, a = from.place < 0 ? 18 : x(from.place) + W;
    if (e.to === END) {
      const end = x(last[from.lane] + 1) - 4;
      return from.place === last[from.lane] ? `M${a} ${mid}H${end - 6}` : `M${a - W / 2} ${mid + H / 2}C${a - W / 2} ${mid + H / 2 + 34} ${end} ${mid + H / 2 + 34} ${end} ${mid + 9}`;
    }
    if (!to || to.lane !== from.lane) return "";
    if (e.from === e.to) return `M${a - 56} ${mid - H / 2}c-6 -30 44 -30 38 -3`;
    if (to.place === from.place + 1) return `M${a} ${mid}H${x(to.place) - 3}`;
    const s = from.place < 0 ? 18 : a - W / 2, t = x(to.place) + W / 2 - 16, top = mid - H / 2, up = top - 34;
    return `M${s} ${from.place < 0 ? mid - 7 : top}C${s} ${up} ${t} ${up} ${t} ${top - 3}`;
  };
  return (
    <div className={css.scroll}>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`The graph ${graph.name}. The list below names its steps in order.`} className={css.graph}>
        <defs><marker id="tip" viewBox="0 0 8 8" refX="6" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0.8L7 4L0 7.2z" className={css.tip} /></marker></defs>
        {heads.map((h, lane) => <g key={h}>{rows?.[h] && <text x={LEFT} y={y(lane) - 32} className={css.row}>{rows[h]}</text>}
          <circle cx={11} cy={y(lane) + H / 2} r={6} className={css.dot} /><circle cx={x(last[lane] + 1) - 1} cy={y(lane) + H / 2} r={6} className={css.ring} /></g>)}
        {graph.edges.map((e, i) => { const d = line(e); return d && <path key={i} d={d} className={e.conditional ? css.maybe : css.edge} markerEnd="url(#tip)" />; })}
        {[...at].map(([id, p]) => <g key={id} className={id === now ? css.now : css.node}>
          <rect x={x(p.place)} y={y(p.lane)} width={W} height={H} rx={14} /><text x={x(p.place) + W / 2} y={y(p.lane) + 23}>{name(id)}</text><text x={x(p.place) + W / 2} y={y(p.lane) + 40} className={css.code}>{id}</text></g>)}
      </svg>
    </div>
  );
}
