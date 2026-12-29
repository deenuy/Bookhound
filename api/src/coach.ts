// What a reader keeps for interviews: their own stories. Only that reader sees them, every query says so, and no model ever reads a story.
// Nothing here is written unless the reader presses a button. What was kept can be read and deleted also when the owner has turned the coach off.
import type { FastifyInstance } from "fastify";
import { rows } from "./db.ts";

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
}
