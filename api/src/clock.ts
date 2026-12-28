// Clock times in a reader's own zone, turned into instants. The zone rules come from the Intl data that Node ships,
// so a reminder set for 08:00 is still 08:00 on the wall clock after each change of daylight saving.

export type Repeat = "once" | "daily" | "weekdays" | "weekly";
export type Wall = { year: number; month: number; day: number; hour: number; minute: number; weekday: number }; // weekday: 0 is Sunday
export type Clock = { hour: number; minute: number };

const DAY = 86_400_000;
const WEEK = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const formats = new Map<string, Intl.DateTimeFormat>();

const format = (zone: string) => {
  let f = formats.get(zone);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", { timeZone: zone, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric", weekday: "short" });
    formats.set(zone, f);
  }
  return f;
};

// A name such as Europe/London. Intl also takes offsets such as +05:00, which are not zone names, so they are refused here.
const NAME = /^[A-Za-z][A-Za-z0-9_+-]*(\/[A-Za-z0-9_+-]+){0,2}$/;

/** The zone's spelling as the system writes it, such as "Europe/London" for "europe/london". Null when it is not a known zone name. */
export function canonicalZone(zone: string): string | null {
  if (!NAME.test(zone)) return null;
  try { return format(zone).resolvedOptions().timeZone ?? null; } catch { return null; }
}

/** True when the browser or the reader named a zone that this computer knows. */
export function knownZone(zone: string): boolean {
  return canonicalZone(zone) !== null;
}

/** The wall clock in a zone at one instant. */
export function wallAt(instant: number, zone: string): Wall {
  const p = Object.fromEntries(format(zone).formatToParts(instant).map((x) => [x.type, x.value]));
  return { year: +p.year, month: +p.month, day: +p.day, hour: +p.hour % 24, minute: +p.minute, weekday: WEEK.indexOf(p.weekday) };
}

/** How far the wall clock is ahead of UTC at an instant, in milliseconds. Zones differ by whole minutes. */
const offsetAt = (instant: number, zone: string) => {
  const w = wallAt(instant, zone);
  return Date.UTC(w.year, w.month - 1, w.day, w.hour, w.minute) - Math.floor(instant / 60_000) * 60_000;
};

const sameWall = (instant: number, zone: string, y: number, mo: number, d: number, h: number, mi: number) => {
  const w = wallAt(instant, zone);
  return w.year === y && w.month === mo && w.day === d && w.hour === h && w.minute === mi;
};

/**
 * The instant of a wall clock time in a zone. Where the clocks go back, the time happens twice and the first is used.
 * Where they go forward, the time never happens, so it is read with the offset from before the change, which moves it
 * forward by the hour that was skipped.
 */
export function instantOf(y: number, mo: number, d: number, h: number, mi: number, zone: string): number {
  const guess = Date.UTC(y, mo - 1, d, h, mi);
  const before = offsetAt(guess - DAY, zone), after = offsetAt(guess + DAY, zone);
  const found = [...new Set([guess - before, guess - after])].filter((t) => sameWall(t, zone, y, mo, d, h, mi)).sort((a, b) => a - b);
  return found[0] ?? guess - before;
}

/** The calendar date, as YYYY-MM-DD, of an instant in a zone. */
export const dateOf = (instant: number, zone: string) => {
  const w = wallAt(instant, zone);
  return `${w.year}-${String(w.month).padStart(2, "0")}-${String(w.day).padStart(2, "0")}`;
};

/** Minutes after midnight of an instant in a zone. */
export const minutesOf = (instant: number, zone: string) => {
  const w = wallAt(instant, zone);
  return w.hour * 60 + w.minute;
};

export const parseClock = (text: string): Clock | null => {
  const m = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(text);
  return m ? { hour: +m[1], minute: +m[2] } : null;
};

/** The next time a repeating reminder is owed after `after`. Missed occurrences are not counted, so one is never owed twice. */
export function nextOccurrence(repeat: Repeat, at: Clock, zone: string, after: number, anchor = wallAt(after, zone).weekday): number {
  const start = wallAt(after, zone);
  const day0 = Date.UTC(start.year, start.month - 1, start.day);
  for (let i = 0; i < 400; i++) {
    const cal = new Date(day0 + i * DAY);
    const wd = cal.getUTCDay();
    if (repeat === "weekdays" && (wd === 0 || wd === 6)) continue;
    if (repeat === "weekly" && wd !== anchor) continue;
    const t = instantOf(cal.getUTCFullYear(), cal.getUTCMonth() + 1, cal.getUTCDate(), at.hour, at.minute, zone);
    if (t > after) return t;
  }
  throw new Error("no later occurrence was found");
}

/** Whether a quiet period covers an instant. A period that runs past midnight, such as 22:00 to 07:00, is handled. */
export function inQuiet(instant: number, quiet: { from: string; to: string }, zone: string): boolean {
  const a = parseClock(quiet.from), b = parseClock(quiet.to);
  if (!a || !b) return false;
  const from = a.hour * 60 + a.minute, to = b.hour * 60 + b.minute, now = minutesOf(instant, zone);
  if (from === to) return false;
  return from < to ? now >= from && now < to : now >= from || now < to;
}

/** When a quiet period ends, for an instant that falls inside it. Otherwise the instant itself. */
export function quietEnd(instant: number, quiet: { from: string; to: string }, zone: string): number {
  if (!inQuiet(instant, quiet, zone)) return instant;
  const b = parseClock(quiet.to)!, a = parseClock(quiet.from)!;
  const w = wallAt(instant, zone);
  const late = w.hour * 60 + w.minute >= a.hour * 60 + a.minute; // after the start, so the end is tomorrow morning
  const cal = new Date(Date.UTC(w.year, w.month - 1, w.day + (late ? 1 : 0)));
  return instantOf(cal.getUTCFullYear(), cal.getUTCMonth() + 1, cal.getUTCDate(), b.hour, b.minute, zone);
}
