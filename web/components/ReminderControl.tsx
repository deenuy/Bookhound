"use client";
import { useEffect, useState } from "react";
import { cancel, finish, reminders, setReminder, snooze, when, type Reminder } from "@/notices";
import { Problem } from "./ui";

const REPEATS = { once: "Once", daily: "Every day", weekdays: "Weekdays", weekly: "Every week" } as const;
const day = (ahead: number) => new Date(Date.now() + ahead * 86_400_000).toLocaleDateString("en-CA"); // YYYY-MM-DD, in the reader's zone

/** "Remind me" for one book, shown on the document page. It is for books in Want to read or being read. The server has the last word. */
export function ReminderControl({ id, mark, reading }: { id: number; mark: string | null; reading: boolean }) {
  const [mine, setMine] = useState<Reminder | null>(null), [open, setOpen] = useState(false), [problem, setProblem] = useState(""), [saved, setSaved] = useState("");
  const [repeat, setRepeat] = useState<keyof typeof REPEATS>("once"), [date, setDate] = useState(() => day(1)), [time, setTime] = useState("08:00");
  const load = () => reminders().then((all) => setMine(all.find((r) => r.document_id === id) ?? null), () => {});
  useEffect(() => { load(); }, [id]);
  if (mark === "finished" || (mark !== "want" && !reading)) return null;
  const act = (job: Promise<unknown>, text: string) => job.then(() => { setProblem(""); setSaved(text); load(); }, (e) => setProblem((e as Error).message));
  return (
    <div className="reminder">
      {mine ? (
        <>
          <p className="reminder-state" role="status">Reminder {REPEATS[mine.repeat].toLowerCase()} at {mine.local_time}. Next: {when(mine.due_at)}.</p>
          <div className="reminder-actions">
            <button onClick={() => act(snooze(mine.id, 10), "Snoozed for 10 minutes.")}>Snooze 10 minutes</button>
            <button onClick={() => act(finish(mine.id), "Reminder done.")}>Done</button>
            <button onClick={() => act(cancel(mine.id), "Reminder cancelled.")}>Cancel reminder</button>
          </div>
        </>
      ) : (
        <button aria-expanded={open} onClick={() => setOpen(!open)}>Remind me to read</button>
      )}
      {open && !mine && (
        <form className="reminder-form" onSubmit={(e) => {
          e.preventDefault();
          setReminder({ document: id, repeat, time, date: repeat === "once" ? date : undefined })
            .then(() => { setOpen(false); setProblem(""); setSaved("Reminder set."); load(); }, (x) => setProblem((x as Error).message));
        }}>
          <label>How often<select value={repeat} onChange={(e) => setRepeat(e.target.value as keyof typeof REPEATS)}>
            {Object.entries(REPEATS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select></label>
          {repeat === "once" && <label>Date<input type="date" required value={date} min={day(0)} onChange={(e) => setDate(e.target.value)} /></label>}
          <label>Time<input type="time" required value={time} onChange={(e) => setTime(e.target.value)} /></label>
          <div className="reminder-actions"><button className="main" type="submit">Set reminder</button><button type="button" onClick={() => setOpen(false)}>Close</button></div>
        </form>
      )}
      <Problem text={problem} />
      {saved && !problem && <p className="quiet" aria-live="polite">{saved}</p>}
    </div>
  );
}
