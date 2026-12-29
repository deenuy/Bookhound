// When a question comes back. A small fixed rule: a weak result tomorrow, and each good one in a row later than the one before.
const DAYS = [3, 7, 14, 30, 60], GOOD = 0.6, DAY = 86_400_000;

/** `good` counts the good results in a row, and `due` is the day it comes back, as YYYY-MM-DD in the reader's own zone. */
export type Turn = { good: number; due: string };
const later = (today: string, days: number) => new Date(Date.parse(`${today}T00:00:00Z`) + days * DAY).toISOString().slice(0, 10);

/** The next turn after a result of `total` out of `most`. A good result before its day changes nothing, because what is learnt twice on one day is not learnt for longer. */
export function next(total: number, most: number, today: string, last?: Turn): Turn {
  if (total / most < GOOD) return { good: 0, due: later(today, 1) };
  if (last && today < last.due) return { good: last.good, due: last.due };
  const good = (last?.good ?? 0) + 1;
  return { good, due: later(today, DAYS[Math.min(good, DAYS.length) - 1]) };
}
