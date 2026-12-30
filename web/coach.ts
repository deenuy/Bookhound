// What the interviewer asks, and which of its questions is open. The server sets the questions and marks the replies (ai/bookhound/agent/practice.py and interviewer.py).
export type Exercise = { /** Says that the data is made up. It stands wherever the table does */ label: string; setting: string; columns: string[]; rows: string[][]; question: string };
export type Interview = { about: string; question: string };
type Step = { name: string; /** The same pages were used again for the other length */ again?: boolean; exercise?: Exercise; interview?: Interview[]; /** How a reply was read, and to which question */ read?: "question" | "explanation"; reply_to?: string };
type Turn = { question?: string; done?: boolean; steps?: Step[]; blocks?: { type: string; next?: string | null; parts?: { title: string }[] }[] | null };

const LABEL = "Made-up data for practice";
const set = (t: Turn) => t.steps?.find((s) => s.name === "suggest" && (s.exercise || s.interview?.length));
export const heard = (t: Turn) => t.steps?.find((s) => s.name === "hear" && s.reply_to);
export const exercise = (t: Turn) => set(t)?.exercise;
/** The plain questions. Without a practical one the first of them is open by itself, so it is no choice. */
export const choices = (t: Turn): Interview[] => { const s = set(t); return (s?.exercise ? s.interview : s?.interview?.slice(1)) ?? []; };

/** The question that waits for a reply. Marks bring the next one. A question of the reader's own leaves it open, and so does a reply that could not be marked. */
export function openQuestion(turns: Turn[]): string | undefined {
  let open: string | undefined;
  for (const t of turns) {
    if (!t.done) continue;
    const marks = t.blocks?.find((b) => b.type === "marks");
    if (t.steps?.some((s) => s.again)) continue; // the same answer in its other length
    open = marks ? marks.next ?? undefined : heard(t)?.reply_to;
    if (!open && !marks) open = set(t)?.exercise?.question ?? set(t)?.interview?.[0]?.question;
  }
  return open;
}

const lengthOf = (t: Turn) => { const s = t.blocks?.find((b) => b.type === "script"); return s ? (s.parts?.length ? "long" : "short") : undefined; };

/** The other length in which the last answer can be said, unless it stands above already. The parts of a design need their time, so there is no short one. */
export function otherLength(turns: Turn[]): "short" | "long" | undefined {
  const last = turns.at(-1), now = last?.done ? lengthOf(last) : undefined;
  if (!last || !now || (now === "long" && (last.blocks!.some((b) => b.parts?.some((p) => p.title === "Requirements" || p.title === "High-level design")) || /\b(?:two|2)[ -]?min/i.test(last.question ?? "")))) return undefined;
  const other = now === "long" ? "short" : "long";
  return turns.some((t) => t.done && t.question === last.question && lengthOf(t) === other) ? undefined : other;
}

/** The turn that asked a question, the newest one first. Its agent is the one that a reply goes to. */
export const asker = <T extends Turn>(turns: T[], question: string) => [...turns].reverse().find((t) => set(t)?.exercise?.question === question || set(t)?.interview?.some((q) => q.question === question) || t.blocks?.some((b) => b.type === "marks" && b.next === question));

/** The question after the open one, round and round. None when an answer has only one. */
export function another(t: Turn | undefined, open?: string): string | undefined {
  const all = (t && set(t)?.interview) ?? [];
  return all.length > 1 ? all[(all.findIndex((q) => q.question === open) + 1) % all.length].question : undefined;
}

const cell = (x: string) => x.replace(/\s+/g, " ").replace(/\|/g, "\\|").replace(/\[/g, "(").replace(/\]/g, ")"); // brackets would read like the number of a source

/** The practical question as Markdown, always with the words that say its data is made up. */
export const exerciseText = (x: Exercise) => [`**${x.label || LABEL}**`, x.setting, [x.columns, x.columns.map(() => "---"), ...x.rows].map((r, i) => `| ${r.map((c) => (i === 1 ? c : cell(c))).join(" | ")} |`).join("\n"), x.question].join("\n\n");

/** An answer with the practical question that belongs to it, for a copy or a file. */
export function withPractice<T extends { answer: string; steps?: Step[] }>(t: T): T {
  const x = exercise(t);
  return x ? { ...t, answer: `${t.answer}\n\n${exerciseText(x)}` } : t;
}

/** When a question is asked again, in the words of the page. `due` is a day such as 2027-01-03. */
export const returns = (due: string, language?: string) => `It comes back on ${new Date(`${due}T12:00`).toLocaleDateString(language, { weekday: "long", day: "numeric", month: "long" })}.`;

/** A reply that was given marks. One that could not be judged has none. */
export const marked = (blocks?: { type: string; most?: number | null }[] | null) => !!blocks?.some((b) => b.type === "marks" && b.most);
