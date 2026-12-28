// The AI usage page: tokens, cost, prices and the budget. Everything is counted from model_calls, where each call is written once.
// The owner sees all use. Any other reader sees only the calls made for them.
import type { FastifyInstance, FastifyReply, FastifyRequest } from "fastify";
import { rows } from "./db.ts";

const PERIODS = new Set([7, 30, 90, 365]);
const FEATURES = new Set(["ask", "search", "reading", "recommend", "online", "eval", "other"]);
const SUMS = `count(*)::int AS calls, coalesce(sum(m.input_tokens), 0)::float8 AS input, coalesce(sum(m.cached_tokens), 0)::float8 AS cached,
  coalesce(sum(m.output_tokens), 0)::float8 AS output, coalesce(sum(m.thinking_tokens), 0)::float8 AS thinking, coalesce(sum(m.cost_usd), 0)::float8 AS cost,
  count(*) FILTER (WHERE m.cost_usd IS NULL AND m.own = false)::int AS unpriced, count(*) FILTER (WHERE m.own IS NULL AND m.cost_usd IS NULL)::int AS older, count(*) FILTER (WHERE NOT m.ok)::int AS failed`;
const EMBEDDING = `m.purpose IN ('embed', 'embed_query')`;

const amount = (v: unknown, most: number) => { const n = typeof v === "number" ? v : NaN; return Number.isFinite(n) && n >= 0 && n <= most ? n : null; };
const onlyOwner = async (req: FastifyRequest, reply: FastifyReply) => { if (!req.owner) return reply.code(403).send({ error: "Only the owner can change prices and the budget." }); };

export async function usage(app: FastifyInstance) {
  app.get<{ Querystring: { days?: string; feature?: string } }>("/usage", async (req) => {
    const days = PERIODS.has(Number(req.query.days)) ? Number(req.query.days) : 30, feature = FEATURES.has(req.query.feature ?? "") ? req.query.feature! : "";
    const step = days > 30 ? 7 : 1, back = Math.ceil(days / step) * step - 1; // weeks in a long period, so that a bar stays wide enough to point at
    const mine = `($1 OR m.user_id = $2) AND ($3 = '' OR coalesce(m.feature, 'other') = $3) AND m.created_at >= current_date - $4::int + 1`;
    const p = [req.owner, req.user, feature, days];
    const by = (name: string, limit = 50) => rows(`SELECT ${name} AS name, ${SUMS} FROM model_calls m WHERE ${mine} GROUP BY 1 ORDER BY sum(m.cost_usd) DESC NULLS LAST, sum(m.input_tokens + m.output_tokens) DESC LIMIT ${limit}`, p);
    const [[total], buckets, features, models, steps, readers, [questions], prices, [budget], [first]] = await Promise.all([
      rows(`SELECT ${SUMS}, coalesce(sum(m.input_tokens + m.output_tokens) FILTER (WHERE NOT m.ok), 0)::float8 AS wasted FROM model_calls m WHERE ${mine}`, p),
      rows(`SELECT to_char(g.day, 'YYYY-MM-DD') AS day, coalesce(sum(m.input_tokens), 0)::float8 AS input, coalesce(sum(m.output_tokens), 0)::float8 AS output, coalesce(sum(m.cost_usd), 0)::float8 AS cost, count(m.id)::int AS calls
            FROM generate_series(current_date - ${back}, current_date, interval '${step} days') g(day)
            LEFT JOIN model_calls m ON m.created_at >= g.day AND m.created_at < g.day + interval '${step} days' AND ${mine} GROUP BY 1 ORDER BY 1`, p),
      by("coalesce(m.feature, 'other')"),
      rows(`SELECT m.model AS name, bool_and(m.own) AS own, ${SUMS}, percentile_cont(0.5) WITHIN GROUP (ORDER BY m.latency_ms)::float8 AS p50 FROM model_calls m WHERE ${mine} GROUP BY 1 ORDER BY sum(m.cost_usd) DESC NULLS LAST, sum(m.input_tokens + m.output_tokens) DESC LIMIT 50`, p),
      by("m.purpose"),
      req.owner ? by("coalesce(m.user_id, '')", 20) : [],
      rows(`SELECT count(*)::int AS n, (percentile_cont(0.5) WITHIN GROUP (ORDER BY tokens))::float8 AS typical, (max(tokens))::float8 AS most, avg(cost)::float8 AS cost
            FROM (SELECT sum(m.input_tokens + m.output_tokens) AS tokens, sum(m.cost_usd) AS cost FROM model_calls m WHERE ${mine} AND m.feature = 'ask' AND m.run_id IS NOT NULL GROUP BY m.run_id) q`, p),
      // What the work of this period would have cost at each current price. Embedding prices are held against embedding work only.
      rows(`SELECT DISTINCT ON (pr.model) pr.model, pr.kind, pr.input_usd::float8, pr.cached_usd::float8, pr.output_usd::float8, pr.source, to_char(pr.effective_from, 'YYYY-MM-DD') AS since,
              (SELECT coalesce(call_cost(pr, sum(m.input_tokens), sum(m.cached_tokens), sum(m.output_tokens)), 0)::float8 FROM model_calls m WHERE ${mine} AND (${EMBEDDING}) = (pr.kind = 'embedding')) AS would_cost
            FROM model_prices pr WHERE pr.effective_from <= now() ORDER BY pr.model, pr.effective_from DESC`, p),
      rows(`SELECT (SELECT value FROM app_state WHERE key = 'ai_budget') AS budget, coalesce(sum(cost_usd), 0)::float8 AS month FROM model_calls WHERE created_at >= date_trunc('month', now())`),
      rows(`SELECT to_char(min(created_at), 'YYYY-MM-DD') AS day FROM model_calls`),
    ]);
    return { days, step, feature, owner: req.owner, since: first.day, total, buckets, features, models, steps, readers, questions, prices, ...(req.owner ? { budget: budget.budget, month: budget.month } : {}) };
  });

  // A new price has a new date, so older calls keep the price of their time. The same date again corrects a mistake, together with the
  // calls that were counted with it. Calls that had no price yet get this one when they are not older than its date.
  app.post<{ Body: Record<string, unknown> }>("/usage/prices", { preHandler: onlyOwner }, async (req, reply) => {
    const b = req.body ?? {}, model = String(b.model ?? "").trim(), kind = b.kind === "embedding" ? "embedding" : "text", source = String(b.source ?? "").trim().slice(0, 300), since = String(b.since ?? "");
    const input = amount(b.input, 100_000), output = kind === "embedding" ? 0 : amount(b.output, 100_000), cached = b.cached == null ? input : amount(b.cached, 100_000);
    if (!model || model.length > 200) return reply.code(400).send({ error: "Enter the name of the model as it stands in .env." });
    if (input == null || output == null || cached == null) return reply.code(400).send({ error: "Enter each price as dollars for a million tokens." });
    if (!/^\d{4}-\d\d-\d\d$/.test(since) || Number.isNaN(Date.parse(since))) return reply.code(400).send({ error: "Enter the day from which this price holds." });
    const [price] = await rows(`INSERT INTO model_prices (model, kind, input_usd, cached_usd, output_usd, source, effective_from) VALUES ($1, $2, $3, $4, $5, $6, $7) 
      ON CONFLICT (model, effective_from) DO UPDATE SET kind = $2, input_usd = $3, cached_usd = $4, output_usd = $5, source = $6 RETURNING id`, [model, kind, input, cached, output, source, since]);
    const rated = await rows(`UPDATE model_calls m SET price_id = p.id, cost_usd = call_cost(p, m.input_tokens, m.cached_tokens, m.output_tokens)
      FROM model_prices p WHERE p.id = $1 AND m.model = p.model AND (m.price_id = p.id OR (m.cost_usd IS NULL AND m.own = false AND m.created_at >= p.effective_from)) RETURNING m.id`, [price.id]);
    return { ok: true, rated: rated.length };
  });

  app.put<{ Body: { usd?: unknown; stop?: unknown } }>("/usage/budget", { preHandler: onlyOwner }, async (req, reply) => {
    if (req.body?.usd === null) { await rows(`DELETE FROM app_state WHERE key = 'ai_budget'`); return { ok: true }; }
    const usd = amount(req.body?.usd, 1_000_000);
    if (usd == null) return reply.code(400).send({ error: "Enter the budget in dollars for a month." });
    await rows(`INSERT INTO app_state (key, value) VALUES ('ai_budget', $1) ON CONFLICT (key) DO UPDATE SET value = $1`, [JSON.stringify({ usd, stop: req.body?.stop === true })]);
    return { ok: true };
  });
}
