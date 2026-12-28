const UNITS = [["y", "year", 31_536_000], ["mo", "month", 2_629_800], ["w", "week", 604_800], ["d", "day", 86_400], ["h", "hour", 3600], ["m", "minute", 60], ["s", "second", 1]] as const;
/** How long ago, in one unit and rounded down: 45s, 12m, 3h, 2d, 5w, 4mo, 1y. Months begin when two are full, so five weeks are 5w and not 1mo. */
export function age(at: string, now = Date.now()) {
  const s = Math.floor((now - Date.parse(at)) / 1000);
  const [short, name, size] = UNITS.find(([u, , size]) => s >= size * (u === "mo" ? 2 : 1)) ?? [];
  if (!size) return { short: "now", long: "just now" }; // under a second, or a clock that is slightly ahead
  const n = Math.floor(s / size);
  return { short: `${n}${short}`, long: `${n.toLocaleString("en")} ${name}${n === 1 ? "" : "s"} ago` };
}
