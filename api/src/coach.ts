// What a reader keeps for interviews: their own stories, and the questions to practise again. Only that reader sees them, every query says so, and no model ever reads a story.
// Nothing here is written unless the reader presses a button. What was kept can be read and deleted also when the owner has turned the coach off.
import type { FastifyInstance } from "fastify";
import { dateOf } from "./clock.ts";
import { rows, VISIBLE } from "./db.ts";
import { next } from "./spacing.ts";

const isOn = () => /^(on|true|1|yes)$/i.test(process.env.FEATURE_PERSONA_AGENTS ?? "");
const wrong = (message: string, statusCode = 400) => Object.assign(new Error(message), { statusCode });
const id = (x: unknown) => (/^\d{1,15}$/.test(String(x)) ? Number(x) : 0);
const mustBeOn = () => { if (!isOn()) throw wrong("The owner has not turned this on.", 404); };

const PARTS = ["situation", "task", "action", "result"] as const;
const MOST_STORIES = 100, MOST_PART = 2500, MOST_BYTES = 11_500; // the table refuses more than 12,000
type StoryIn = { title?: unknown } & Partial<Record<(typeof PARTS)[number], unknown>>;

/** The words of the reader as they were typed. Only the space around them goes, and characters that the database can not hold. */
function storyOf(b: StoryIn | null) {
  const text = (x: unknown) => (typeof x === "string" ? x.replace(/[\0\p{Cs}]/gu, "").trim() : "");
  const title = text(b?.title).replace(/\s+/g, " "), story = Object.fromEntries(PARTS.map((p) => [p, text(b?.[p])]));
  if (!title || [...title].length > 120) throw wrong("Give the story a title of at most 120 characters.");
  if (!Object.values(story).some(Boolean)) throw wrong("Write at least one part of the story.");
  const kept = JSON.stringify(story);
  if (Object.values(story).some((t) => [...t].length > MOST_PART) || Buffer.byteLength(kept) > MOST_BYTES) throw wrong("This story is too long. Shorten a part of it.");
  return [title, kept] as const;
}
const STORY = "id, title, story, updated_at";

const MOST_QUESTIONS = 500;
const NEEDS_DIAGRAM = "Can you explain this diagram in your own words?"; // the same words as DIAGRAM in ai/bookhound/agent/questions.py
type Ref = { document_id: number; page: number };
type Point = { text: string; pages: Ref[] };
type Marks = { question: string; about?: string; total: number | null; most: number | null; marks: { name: string; score?: number | null }[]; points: { text: string; citations: Ref[] }[] };

/** Today where the reader is. The zone is the one of their notifications. */
async function today(user: string) {
  const [p] = await rows<{ zone: string | null }>(`SELECT prefs->>'zone' AS zone FROM notification_prefs WHERE user_id = $1`, [user]);
  return dateOf(Date.now(), p?.zone || "UTC");
}
const LAST = "id, question, due::text, times, good, marks";

export async function coach(app: FastifyInstance) {
  app.get("/stories", async (req) => ({ on: isOn(), stories: await rows(`SELECT ${STORY} FROM reader_stories WHERE user_id = $1 ORDER BY updated_at DESC, id DESC`, [req.user]) }));

  app.post<{ Body: StoryIn }>("/stories", { bodyLimit: 64_000 }, async (req) => {
    mustBeOn();
    const [title, story] = storyOf(req.body);
    const [made] = await rows(`INSERT INTO reader_stories (user_id, title, story) SELECT $1::text, $2::text, $3::jsonb
      WHERE (SELECT count(*) FROM reader_stories WHERE user_id = $1) < ${MOST_STORIES} RETURNING ${STORY}`, [req.user, title, story]);
    if (!made) throw wrong(`You have ${MOST_STORIES} stories. Delete one to add another.`);
    return made;
  });

  app.put<{ Params: { id: string }; Body: StoryIn }>("/stories/:id", { bodyLimit: 64_000 }, async (req) => {
    mustBeOn();
    const [title, story] = storyOf(req.body);
    const [now] = await rows(`UPDATE reader_stories SET title = $3, story = $4::jsonb, updated_at = now() WHERE user_id = $1 AND id = $2 RETURNING ${STORY}`, [req.user, id(req.params.id), title, story]);
    if (!now) throw wrong("No such story", 404);
    return now;
  });

  app.delete<{ Params: { id: string } }>("/stories/:id", async (req) => {
    const gone = await rows(`DELETE FROM reader_stories WHERE user_id = $1 AND id = $2 RETURNING id`, [req.user, id(req.params.id)]);
    if (!gone.length) throw wrong("No such story", 404);
    return { ok: true };
  });

  // Everything comes from the reader's own marked reply, and nothing from the request but its id. A question that comes back is answered as the interview coach marks it,
  // so a reply to another agent (`asked_by`) is not kept: its lines are other ones.
  app.post<{ Body: { run?: unknown } }>("/practice", async (req) => {
    mustBeOn();
    const run = String(req.body?.run ?? "");
    const found = /^[\da-f]{8}(-[\da-f]{4}){3}-[\da-f]{12}$/i.test(run) ? await rows<{ at: Date; thread: string; b: Marks }>(`SELECT r.created_at AS at, coalesce(r.thread_id, r.id) AS thread, b
      FROM agent_runs r, jsonb_path_query(r.answer_blocks, '$[*] ? (@.type == "marks")') b WHERE r.user_id = $1 AND r.id = $2 AND r.made_with->>'persona' = 'interviewer' AND NOT r.made_with ? 'asked_by' LIMIT 1`, [req.user, run]) : [], r = found[0];
    if (!r?.b.most) throw wrong("Only a reply with marks can be practised again.");
    if (r.b.question === NEEDS_DIAGRAM) throw wrong("This question belongs to its diagram, so it can not come back alone.");
    // The made-up data of the question, from the conversation in which it was asked. In a practice there is none, and then the saved one stays.
    const [x] = await rows<{ x: object }>(`SELECT x FROM agent_runs r, jsonb_path_query(r.steps, '$[*].exercise') x WHERE r.user_id = $1 AND coalesce(r.thread_id, r.id) = $2 AND x->>'question' = $3 ORDER BY r.created_at DESC LIMIT 1`, [req.user, r.thread, r.b.question]);
    const [old] = await rows<{ good: number; due: string }>(`SELECT good, due::text FROM practice_questions WHERE user_id = $1 AND question = $2`, [req.user, r.b.question]);
    if (!old && Number((await rows(`SELECT count(*) AS n FROM practice_questions WHERE user_id = $1`, [req.user]))[0].n) >= MOST_QUESTIONS) throw wrong(`You practise ${MOST_QUESTIONS} questions. Delete one to add another.`);
    const { good, due } = next(r.b.total ?? 0, r.b.most, await today(req.user), old);
    const points: Point[] = r.b.points.slice(0, 12).map((p) => ({ text: p.text.slice(0, 600), pages: p.citations.slice(0, 4).map((c) => ({ document_id: c.document_id, page: c.page })) }));
    const marks = { total: r.b.total ?? 0, most: r.b.most, by: Object.fromEntries(r.b.marks.map((m) => [m.name, m.score ?? null])) };
    // A reply counts once, however often the button is pressed, and an older one never replaces a newer one.
    await rows(`INSERT INTO practice_questions AS p (user_id, question, about, exercise, points, marks, good, due, marked_at) VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb, $7, $8::date, $9)
      ON CONFLICT (user_id, question) DO UPDATE SET about = excluded.about, exercise = coalesce(excluded.exercise, p.exercise), points = excluded.points, marks = excluded.marks,
        times = p.times + 1, good = excluded.good, due = excluded.due, marked_at = excluded.marked_at WHERE p.marked_at < excluded.marked_at`,
      [req.user, r.b.question, (r.b.about ?? "").slice(0, 2000), x ? JSON.stringify(x.x) : null, JSON.stringify(points), JSON.stringify(marks), good, due, r.at]);
    return (await rows(`SELECT ${LAST} FROM practice_questions WHERE user_id = $1 AND question = $2`, [req.user, r.b.question]))[0];
  });

  // A point is shown only while the reader can open every document that it rests on. How the table is read stays here, because it is the answer.
  app.get("/practice", async (req) => {
    const all = await rows<{ points: Point[] }>(`SELECT ${LAST}, points, CASE WHEN exercise IS NOT NULL THEN jsonb_build_object('label', exercise->'label', 'setting', exercise->'setting', 'columns', exercise->'columns', 'rows', exercise->'rows', 'question', exercise->'question') END AS exercise
      FROM practice_questions WHERE user_id = $1 ORDER BY practice_questions.due, id`, [req.user]);
    const ids = [...new Set(all.flatMap((q) => q.points.flatMap((p) => p.pages.map((c) => c.document_id))))];
    const open = new Map((await rows<{ id: number; title: string }>(`SELECT d.id, d.title FROM documents d WHERE ${VISIBLE} AND d.id = ANY($2::bigint[])`, [req.user, ids])).map((d) => [d.id, d.title]));
    const questions = all.map((q) => ({ ...q, points: q.points.filter((p) => p.pages.every((c) => open.has(c.document_id))).map((p) => ({ ...p, pages: p.pages.map((c) => ({ ...c, title: open.get(c.document_id) })) })) }));
    return { on: isOn(), today: await today(req.user), questions };
  });

  app.delete<{ Params: { id: string } }>("/practice/:id", async (req) => {
    const gone = await rows(`DELETE FROM practice_questions WHERE user_id = $1 AND id = $2 RETURNING id`, [req.user, id(req.params.id)]);
    if (!gone.length) throw wrong("No such question", 404);
    return { ok: true };
  });
  app.delete("/practice", async (req) => ({ deleted: (await rows(`DELETE FROM practice_questions WHERE user_id = $1 RETURNING id`, [req.user])).length }));
}
