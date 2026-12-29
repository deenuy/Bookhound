// A reader's own stories for questions on personal experience. They are matched with a question here in the browser, so neither the question nor a story goes anywhere for it.
export const PARTS = [["situation", "Situation", "Where were you, and what was going on?"], ["task", "Task", "What did you have to do?"], ["action", "Action", "What did you do yourself, step by step?"], ["result", "Result", "What came of it, and what did you learn?"]] as const;
export type Parts = Record<(typeof PARTS)[number][0], string>;
export type Story = { id: number; title: string; story: Parts; updated_at: string };
export const EMPTY: Parts = { situation: "", task: "", action: "", result: "" };

const COMMON = new Set("about after also been describe did does ever example from gave give have having made make many most much myself share some such tell that their them then there this time times walk were what when where which while with work worked would your yourself situation".split(" "));
const stem = (w: string) => w.replace(/(?:ing|ed|es|s)$/, "");
const words = (t: string) => new Set((t.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu) ?? []).filter((w) => !COMMON.has(w)).map(stem));

/** The stories that share words with the question, the closest first. A word in the title counts more. */
export function fitting(question: string, stories: Story[]): Story[] {
  const asked = [...words(question)];
  const near = (s: Story) => { const title = words(s.title), all = words(Object.values(s.story).join(" ")); return asked.reduce((n, w) => n + (title.has(w) ? 2 : 0) + (all.has(w) ? 1 : 0), 0); };
  return stories.map((s) => ({ s, n: near(s) })).filter((x) => x.n > 0).sort((a, b) => b.n - a.n).slice(0, 3).map((x) => x.s);
}

/** The reader's words under the four headings, for a copy. Nothing is added to them. */
export const storyText = (s: { title: string; story: Parts }) => [s.title, ...PARTS.filter(([k]) => s.story[k]).map(([k, name]) => `${name}\n${s.story[k]}`)].join("\n\n");
