"""Step 5. Puts the numbers together, holds them against the goals that were set before the test, and writes report/index.html and SUMMARY.md.

usage: python report.py FOLDER REPORT_FOLDER     It needs no model and can be repeated, for example after the ratings of a person came in.
"""
import html
import json
import random
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

BOOT = 4000
NEEDS = {"comparison": "compare_table", "navigational": "book_list", "definition": "definition", "unanswerable": "abstain"}  # the forms that the test names. The rest is checked by the app itself
esc = html.escape


def load(folder: Path) -> list[dict]:
    seen, out = json.loads((folder / "seen.json").read_text()), []
    for f in sorted((folder / "raw").glob("*.json")):
        r = json.loads(f.read_text())
        r["seen"] = seen.get(f.stem, {})
        j = folder / "faithful" / f.name
        r["judge"] = json.loads(j.read_text()).get("verdicts") if j.exists() else None
        out.append(r)
    return out


def mean(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def median(v):
    v = [x for x in v if x is not None]
    return st.median(v) if v else None


def p95(v):
    v = sorted(x for x in v if x is not None)
    return v[min(len(v) - 1, round(0.95 * (len(v) - 1)))] if v else None


def compare(rows, value, how, change=False):
    """A, B and the 95% interval of the difference. Whole cases are drawn, with all their repeats and both ways together: repeats of one question are not
    independent, and a hard question is hard for both. Only cases that have a value for both ways take part, so that both are measured on the same questions."""
    by = defaultdict(lambda: {"A": [], "B": []})
    for r in rows:
        if (v := value(r)) is not None:
            by[r["case"]][r["mode"]].append(v)
    cases = [c for c in by.values() if c["A"] and c["B"]]
    if not cases:
        return None

    def both(sample):
        a, b = (how([x for c in sample for x in c[m]]) for m in "AB")
        return a, b, ((b / a - 1) if a else 0.0) if change else b - a

    rng = random.Random(1)
    draws = sorted(both(rng.choices(cases, k=len(cases)))[2] for _ in range(BOOT))
    a, b, d = both(cases)
    spread = {m: mean([st.pstdev(c[m]) for c in cases if len(c[m]) > 1]) for m in "AB"}
    return {"A": a, "B": b, "diff": d, "low": draws[int(0.025 * BOOT)], "high": draws[int(0.975 * BOOT)], "cases": len(cases), "spread": spread}


def refused(r):
    return not r["checks"]["answered"]


def right_form(r):
    """The block that the test asks for, or what the app itself checks for the other kinds. A refusal of a question that has an answer is counted as a refusal and not here."""
    kinds = [b["type"] for b in r["answer_blocks"] or []]
    if r["intent"] in NEEDS and not (refused(r) and r["intent"] != "unanswerable"):
        return NEEDS[r["intent"]] in kinds
    if r["intent"] == "chit_chat":
        return kinds == ["markdown"]
    return bool(r["checks"].get("measured", {}).get("format_compliance"))


def invalid(r):
    """Citations that point at no passage, as a share of all. Blocks drop them before the answer is shown, and running text keeps them in the sentence that failed the check."""
    bad = (r["checks"].get("format") or {}).get("invalid", 0) if r["mode"] == "B" else sum(u.get("reason") == "cites a passage that does not exist" for u in r["checks"].get("unsupported", []))
    good = len({(s["n"]) for s in r["sources"] if f"[{s['n']}]" in r["answer"]})
    return bad / (bad + good) if bad + good else None


def kappa(pairs):
    if not pairs:
        return None
    n, a, b = len(pairs), Counter(x for x, _ in pairs), Counter(y for _, y in pairs)
    seen, chance = sum(x == y for x, y in pairs) / n, sum(a[k] * b[k] for k in a) / n ** 2
    return 1.0 if chance == 1 else (seen - chance) / (1 - chance)


def main() -> None:
    folder, report = Path(sys.argv[1]), Path(sys.argv[2])
    everything = load(folder)
    failed, rows = [r for r in everything if r.get("error")], [r for r in everything if not r.get("error") and r["seen"]]
    known = [r for r in rows if r["intent"] not in ("unanswerable", "chit_chat")]
    found = [r for r in rows if r["intent"] != "chit_chat"]
    judged = [json.loads(f.read_text()) for f in sorted((folder / "judged").glob("*.json"))]
    B = [r for r in rows if r["mode"] == "B"]
    desk = lambda k: lambda r: r["seen"]["desktop"][k]  # noqa: E731
    phone = lambda k: lambda r: r["seen"]["mobile"][k]  # noqa: E731
    yes = lambda k: lambda r: None if not r["judge"] or r["judge"].get(k) not in ("pass", "fail") else float(r["judge"][k] == "pass")  # noqa: E731
    support = lambda r: r["checks"]["supported"] / r["checks"]["claims"] if r["checks"]["answered"] and r["checks"]["claims"] else None  # noqa: E731
    written = lambda r: sum(c["o"] or 0 for c in r["calls"] if c["purpose"] in ("write", "write_blocks", "pick_books", "verify"))  # noqa: E731
    # Time that does not depend on what else the graphics chip is doing: tokens at a speed that is the same for both.
    table = [  # name, result, unit, note
        ("Visible words, computer", compare(known, desk("words"), median, True), "words", "Everything shown before a click, with the labels of the sources"),
        ("Visible words without source labels", compare(known, lambda r: r["seen"]["desktop"]["words"] - r["seen"]["desktop"]["chip_words"], median, True), "words", "The same, only the words of the answer"),
        ("Words before the key answer", compare(known, desk("before_key"), mean), "words", "Before the first sentence about the subject"),
        ("Key answer in view, computer", compare(found, lambda r: float(desk("fold")(r)), mean), "%", "Without scrolling, at 1440 by 900"),
        ("Key answer in view, phone", compare(found, lambda r: float(phone("fold")(r)), mean), "%", "Without scrolling, at 390 by 844"),
        ("Page wider than the phone", compare(found, lambda r: float(phone("overflow")(r)), mean), "%", "Would have to be scrolled sideways"),
        ("Citation precision", compare(known, support, mean), "%", "Statements that the cited passage backs, by the check inside Ask"),
        ("Invalid citations", compare(known, invalid, mean), "%", "Pointed at no passage. Blocks drop them before the reader sees them"),
        ("Faithfulness", compare(known, yes("supported"), mean), "%", "Answers in which the independent judge found every statement backed"),
        ("Every part answered", compare(known, yes("every_part"), mean), "%", "By the same judge"),
        ("Declined although it could be answered", compare(known, lambda r: float(refused(r)), mean), "%", "False abstention"),
        ("Declined when it should", compare([r for r in rows if r["intent"] == "unanswerable"], lambda r: float(refused(r)), mean), "%", "Questions that the library can not answer"),
        ("Time to the whole answer, median", compare(found, lambda r: r["latency_ms"] / 1000, median, True), "s", "Greetings are left out, because blocks answer them without a model"),
        ("Time to the whole answer, 95th percentile", compare(found, lambda r: r["latency_ms"] / 1000, p95, True), "s", ""),
        ("Time to the first sign of progress", compare(found, lambda r: r["first_progress_ms"] / 1000 if r["first_progress_ms"] else None, median, True), "s", "The first step on the page"),
        ("Time to the first words", compare(found, lambda r: r["first_text_ms"] / 1000 if r["first_text_ms"] else None, median, True), "s", ""),
        ("Tokens written for the answer and its check", compare(found, written, median, True), "tokens", "Does not depend on what else the computer is doing"),
    ]
    by_name = {n: r for n, r, *_ in table}

    form, fell = [right_form(r) for r in B], [bool((r["checks"].get("format") or {}).get("fallback")) for r in B]
    votes, by_intent = Counter(j["verdict"] or "failed" for j in judged), defaultdict(Counter)
    for j in judged:
        by_intent[j["intent"]][j["verdict"] or "failed"] += 1
    decided = votes["A"] + votes["B"]
    rate = votes["B"] / decided if decided else None
    rng = random.Random(1)
    v = [j["verdict"] for j in judged if j["verdict"] in ("A", "B")]
    draws = sorted(mean([x == "B" for x in rng.choices(v, k=len(v))]) for _ in range(BOOT)) if v else [0]
    interval = (draws[int(0.025 * len(draws))], draws[int(0.975 * len(draws))])
    lost = {i: c["A"] - c["B"] for i, c in by_intent.items() if c["A"] - c["B"] > 1}

    human, kap = [], None
    if (report / "human_ratings.json").exists():
        key, verdicts = json.loads((report / "human_key.json").read_text()), {j["case"]: j["verdict"] for j in judged}
        for p, r in json.loads((report / "human_ratings.json").read_text()).items():
            if p in key and r.get("better"):
                k = key[p]
                human.append({"case": k["case"], "better": "tie" if r["better"] == "tie" else k[r["better"]], "judge": verdicts.get(k["case"]), "A": r.get("left" if k["left"] == "A" else "right"), "B": r.get("left" if k["left"] == "B" else "right")})
        kap = kappa([(h["better"], h["judge"]) for h in human if h["judge"]])
    mine = Counter(h["better"] for h in human)

    pct = lambda x: "not measured" if x is None else f"{100 * x:.0f}%"  # noqa: E731
    pts = lambda r: f"{100 * r['diff']:+.1f} points, interval {100 * r['low']:+.1f} to {100 * r['high']:+.1f}" if r else "not measured"  # noqa: E731
    chg = lambda r: f"{100 * r['diff']:+.0f}%, interval {100 * r['low']:+.0f}% to {100 * r['high']:+.0f}%" if r else "not measured"  # noqa: E731
    words, prec, faith, no, late, fold = (by_name[k] for k in ("Visible words, computer", "Citation precision", "Faithfulness", "Declined although it could be answered", "Time to the whole answer, median", "Key answer in view, computer"))
    worse = lambda r: None if not r else r["diff"] >= -0.02 and r["low"] >= -0.02  # noqa: E731
    unsure = lambda r: bool(r) and r["diff"] >= -0.02 > r["low"]  # noqa: E731
    goals = [  # goal, result, reached (None: open), remark
        ("Blocks win at least 60% of the pairs that are no tie", f"{pct(rate)} of {decided}, interval {pct(interval[0])} to {pct(interval[1])}", None if rate is None else rate >= 0.6, f"{votes['tie']} ties, {votes['failed']} without a verdict"),
        ("No kind of question is lost by more than one case", ", ".join(f"{k} by {n}" for k, n in lost.items()) or "none", None if not judged else not lost, ""),
        ("At least 30% fewer visible words, median", chg(words), None if not words else words["diff"] <= -0.3, ""),
        ("Key answer in view in at least 90% of the block answers", pct(fold and fold["B"]), None if not fold else fold["B"] >= 0.9, "On a computer. The phone is in the table"),
        ("The right form in at least 95%", f"{pct(mean(form))} of {len(form)}", mean(form) is not None and mean(form) >= 0.95, ""),
        ("Running text needed in at most 5%", f"{pct(mean(fell))} of {len(fell)}", mean(fell) is not None and mean(fell) <= 0.05, ""),
        ("Citation precision no worse than 2 points", pts(prec), worse(prec), "The value is inside the limit, and the interval reaches beyond it" if unsure(prec) else ""),
        ("Faithfulness no worse than 2 points", pts(faith), worse(faith), "The value is inside the limit, and the interval reaches beyond it" if unsure(faith) else ""),
        ("Not more questions declined that have an answer", pts(no), None if not no else no["diff"] <= 0, ""),
        ("At most 10% slower, median", chg(late), None if not late else late["diff"] <= 0.1, "The graphics chip was shared with another program. The number of tokens in the table does not depend on that"),
        ("A person agrees with the direction of the judge", f"{mine['B']} for blocks, {mine['A']} for text, {mine['tie']} the same" if human else "nobody has rated yet", None if not human or rate is None else (mine["B"] > mine["A"]) == (rate > 0.5), "" if kap is None else f"Cohen's kappa {kap:.2f}" + (". Below 0.4, so the judge is not reliable" if kap < 0.4 else "")),
    ]

    # What went wrong with blocks, by pattern, with the cases that show it. Only what can be counted.
    group = defaultdict(set)
    for r in B:
        c, a = r["case"], [x for x in rows if x["case"] == r["case"] and x["mode"] == "A"]
        if r["intent"] not in ("unanswerable", "chit_chat") and refused(r):
            group["Declines a question that " + ("running text answers" if any(not refused(x) for x in a) else "the library can answer, as running text does too")].add(c)
        if r["intent"] == "unanswerable" and not refused(r):
            group["Answers a question that the library can not answer"].add(c)
        if (r["checks"].get("format") or {}).get("fallback"):
            group["The form could not be used, so the answer is running text"].add(c)
        if not right_form(r) and not (refused(r) and r["intent"] != "unanswerable"):
            group["The form does not fit the question"].add(c)
        if r["seen"]["mobile"]["overflow"]:
            group["Wider than a phone"].add(c)
        if a and not refused(r) and r["intent"] not in ("unanswerable", "chit_chat") and r["seen"]["desktop"]["words"] > 1.1 * median([x["seen"]["desktop"]["words"] for x in a]):
            group["More words on the screen than running text"].add(c)
        if (support(r) or 1) < 1:
            group["A statement that its source does not back"].add(c)
        if not r["seen"]["desktop"]["fold"]:
            group["The key answer is below the first screen"].add(c)
    patterns = sorted(group.items(), key=lambda x: -len(x[1]))

    margin = lambda j: mean([m["B"] - m["A"] for x in j["rounds"] if "marks" in x for m in x["marks"].values()]) or 0  # noqa: E731
    ranked = sorted((j for j in judged if j["verdict"]), key=margin, reverse=True)
    wins, losses = [j for j in ranked if j["verdict"] == "B"][:3], [j for j in reversed(ranked) if j["verdict"] == "A"][:3]
    rest = [next(j for j in ranked if j["intent"] == i) for i in by_intent if i not in {x["intent"] for x in wins + losses} and any(j["intent"] == i for j in ranked)]
    marks = {k: {m: mean([x["marks"][k][m] for j in judged for x in j["rounds"] if "marks" in x]) for m in "AB"} for k in ("scannability", "clarity", "structure", "evidence", "complete")}

    value = lambda x, u: "" if x is None else f"{100 * x:.1f}%" if u == "%" else f"{x:.1f} s" if u == "s" else f"{x:.0f}"  # noqa: E731
    diff = lambda r, u: (f"{100 * r['diff']:+.1f} points <small>{100 * r['low']:+.1f} to {100 * r['high']:+.1f}</small>" if u == "%" else f"{r['diff']:+.1f} <small>{r['low']:+.1f} to {r['high']:+.1f}</small>" if u == "words" and abs(r["A"]) < 20 else f"{100 * r['diff']:+.0f}% <small>{100 * r['low']:+.0f}% to {100 * r['high']:+.0f}%</small>")  # noqa: E731
    mark = {True: '<b class="ok">✓ reached</b>', False: '<b class="no">✕ missed</b>', None: '<b class="open">○ open</b>'}

    def gallery(title, items):
        cards = "".join(f"""<article><h3>{esc(j['question'])}</h3><p class="q">{j['case']} · {j['intent'].replace('_', ' ')} · {'blocks win' if j['verdict'] == 'B' else 'text wins' if j['verdict'] == 'A' else 'tie'} · {esc((j['rounds'][0].get('why') or '')[:220])}</p>
        <div class="two"><figure><figcaption>A, running text</figcaption><a href="shots/case_{j['case']}_A_desktop.png"><img loading="lazy" src="shots/case_{j['case']}_A_desktop.png" alt="Answer as running text"></a></figure><figure><figcaption>B, blocks</figcaption><a href="shots/case_{j['case']}_B_desktop.png"><img loading="lazy" src="shots/case_{j['case']}_B_desktop.png" alt="Answer as blocks"></a></figure></div>
        <p class="q">Phone: <a href="shots/case_{j['case']}_A_mobile.png">A</a>, <a href="shots/case_{j['case']}_B_mobile.png">B</a>. First screen: <a href="shots/case_{j['case']}_A_desktop_fold.png">A</a>, <a href="shots/case_{j['case']}_B_desktop_fold.png">B</a></p></article>""" for j in items)
        return f"<h2>{title}</h2>" + (cards or "<p>None.</p>")

    setup = json.loads((folder / "setup.json").read_text())
    judge_name = judged[0]["judge"] if judged else "none"
    open_, missed = [g for g in goals if g[2] is None], [g for g in goals if g[2] is False]
    verdict = "ship" if not open_ and not missed else "not decided yet, because something is still open" if not missed or rate is None else "fix first" if (rate or 0) > 0.5 and (prec and prec["diff"] >= -0.02) else "do not ship"
    steady = sum(j["steady"] for j in judged)
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Blocks against running text</title><style>
:root {{ color-scheme: light dark; --line: light-dark(#d9dde6, #3a3f4b); --mute: light-dark(#5a6272, #a3abba); --soft: light-dark(#f4f6fa, #1b1e25); --a: light-dark(#8a93a5, #7d8699); --b: light-dark(#0b57d0, #7daaf5); }}
body {{ max-width: 1200px; margin: 0 auto; padding: 32px 24px 80px; font: 16px/1.55 system-ui, sans-serif; color: light-dark(#14171f, #e8eaf0); background: light-dark(#fff, #12141a); }} h1 {{ font-size: 28px; line-height: 1.2; margin: 0 0 8px; }} h2 {{ margin: 44px 0 12px; font-size: 21px; }} h3 {{ margin: 0; font-size: 17px; }}
.wide {{ overflow-x: auto; }} table {{ width: 100%; border-collapse: collapse; }} th, td {{ padding: 9px 12px 9px 0; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }} th {{ color: var(--mute); font-weight: 500; font-size: 14px; }} td.n {{ font-variant-numeric: tabular-nums; white-space: nowrap; }} small, .q {{ color: var(--mute); font-size: 14px; }}
.ok {{ color: light-dark(#0b6b3a, #8fd6a8); }} .no {{ color: light-dark(#b3261e, #ffb4ab); }} .open {{ color: var(--mute); }} .bar {{ display: flex; gap: 2px; height: 16px; min-width: 180px; }} .bar i {{ border-radius: 3px; }} .bar .B {{ background: var(--b); }} .bar .tie {{ background: var(--line); }} .bar .A {{ background: var(--a); }}
article {{ margin: 0 0 32px; padding-top: 18px; border-top: 1px solid var(--line); }} .two {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }} figure {{ margin: 0; }} figcaption {{ color: var(--mute); font-size: 14px; }} img {{ width: 100%; max-height: 560px; object-fit: cover; object-position: top; border: 1px solid var(--line); border-radius: 8px; }} a {{ color: light-dark(#0b57d0, #9dbdff); }} @media (max-width: 700px) {{ .two {{ grid-template-columns: 1fr; }} }}
</style><h1>Blocks against running text: {verdict}</h1><p>{setup['cases']} questions, each asked both ways {setup['times']} times. {len(rows)} answers, {len(failed)} that failed. Temperature {setup['temperature']}, seed {setup['seed']}, judge {esc(judge_name)}. Started {setup['started']}.</p>
<h2>Goals</h2><div class="wide"><table><tr><th>Goal, set before the test</th><th>Result</th><th></th></tr>{''.join(f'<tr><td>{esc(g)}</td><td>{esc(r)}{f"<br><small>{esc(n)}</small>" if n else ""}</td><td class="n">{mark[ok]}</td></tr>' for g, r, ok, n in goals)}</table></div>
<h2>Measured by code and by the judge of the answers</h2><div class="wide"><table><tr><th>Measure</th><th>A, text</th><th>B, blocks</th><th>Difference, 95% interval</th><th>Changes between repeats, A and B</th></tr>{''.join(f'<tr><td>{esc(n)}<br><small>{esc(note)} ({r["cases"]} questions)</small></td><td class="n">{value(r["A"], u)}</td><td class="n">{value(r["B"], u)}</td><td class="n">{diff(r, u)}</td><td class="n">{value(r["spread"]["A"], u)}, {value(r["spread"]["B"], u)}</td></tr>' for n, r, u, note in table if r)}</table></div>
<h2>Which screen the judge preferred</h2><p>The judge did not know which was which, and saw each pair twice with the places swapped. In {steady} of {len(judged)} pairs it said the same both times. The others count as ties.</p><p class="q">Blue: blocks. Light: tie. Grey: text.</p><div class="wide"><table><tr><th>Kind of question</th><th>Blocks</th><th>Tie</th><th>Text</th><th></th></tr>{''.join(f'<tr><td>{esc(i.replace("_", " "))}</td><td class="n">{c["B"]}</td><td class="n">{c["tie"]}</td><td class="n">{c["A"]}</td><td><div class="bar" aria-hidden="true">' + "".join(f'<i class="{k}" style="flex:{c[k]}"></i>' for k in ("B", "tie", "A") if c[k]) + '</div></td></tr>' for i, c in [("all", votes), *by_intent.items()])}</table></div>
<h2>Marks from 1 to 5</h2><div class="wide"><table><tr><th></th><th>A, text</th><th>B, blocks</th></tr>{''.join(f'<tr><td>{k}</td><td class="n">{m["A"]:.2f}</td><td class="n">{m["B"]:.2f}</td></tr>' for k, m in marks.items() if m["A"] is not None)}</table></div>
<h2>What went wrong with blocks</h2><table><tr><th>Pattern</th><th>Questions</th></tr>{''.join(f'<tr><td>{esc(k)}</td><td>{", ".join(sorted(v))}</td></tr>' for k, v in patterns) or '<tr><td>Nothing that code can count</td><td></td></tr>'}</table>
{gallery('Clearest wins of blocks', wins)}{gallery('Clearest losses of blocks', losses)}{gallery('The other kinds of question', rest)}
<h2>Rated by a person</h2><p>{f"{len(human)} pairs rated: {mine['B']} for blocks, {mine['A']} for text, {mine['tie']} the same. Found the answer in under five seconds: text {sum(h['A'] == 'y' for h in human)}, blocks {sum(h['B'] == 'y' for h in human)}. " + (f"Cohen's kappa with the judge: {kap:.2f}." if kap is not None else "") if human else 'Nobody yet. Open <a href="human_review.html">the twelve pairs</a>.'}</p></html>"""
    report.mkdir(parents=True, exist_ok=True)
    (report / "index.html").write_text(page)
    if not (report / "shots").exists():
        (report / "shots").symlink_to((folder / "shots").resolve())
    shot = lambda c: f"shots/case_{c}_B_desktop.png"  # noqa: E731
    facts = {"verdict": verdict, "goals": goals, "table": {n: r for n, r, *_ in table}, "votes": votes, "by_intent": by_intent, "patterns": {k: sorted(v) for k, v in patterns}, "marks": marks, "kappa": kap, "failed": [(r["case"], r["mode"], r["repeat"], r["error"]) for r in failed]}
    (report / "numbers.json").write_text(json.dumps(facts, indent=1, default=str))
    text = f"# Blocks against running text: {verdict}\n\n" + "\n".join(f"- {'Reached' if ok else 'Open' if ok is None else 'Missed'}: {g}. {r}.{' ' + n + '.' if n else ''}" for g, r, ok, n in goals) + "\n\n## What went wrong most often with blocks\n\n" + "\n".join(f"{i}. **{k}**: {', '.join(f'[{c}]({shot(c)})' for c in sorted(v))}" for i, (k, v) in enumerate(patterns[:3], 1)) + "\n"
    notes = report / "FIXES.md"  # written by a person after looking at the pictures, and kept when the numbers are made again
    (report / "SUMMARY.md").write_text(text + ("\n" + notes.read_text() if notes.exists() else "\n## Suggested changes\n\nNone written yet. Look at the pictures above, and write them in FIXES.md beside this file.\n"))
    from review import build
    if not (report / "human_ratings.json").exists():  # never change the pairs under ratings that somebody gave
        build(folder, report)
    print(text)


if __name__ == "__main__":
    main()
