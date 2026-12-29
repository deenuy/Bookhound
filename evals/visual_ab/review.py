"""Step 4. A page on which a person rates twelve pairs without knowing which is which. The ratings are kept in a file beside it.

usage: python review.py REPORT_FOLDER [PORT]     It listens on this computer only.
"""
import json
import random
import re
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAIRS = 12

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Which answer is easier to read?</title>
<style>
:root { color-scheme: light dark; --line: light-dark(#d9dde6, #3a3f4b); --soft: light-dark(#f5f7fa, #1b1e25); --ink: light-dark(#14171f, #e8eaf0); --mute: light-dark(#5a6272, #a3abba); --blue: light-dark(#0b57d0, #9dbdff); }
* { box-sizing: border-box; } body { margin: 0; font: 16px/1.5 system-ui, sans-serif; color: var(--ink); background: light-dark(#fff, #12141a); }
header { position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap; gap: 4px 20px; align-items: baseline; padding: 14px 24px; border-bottom: 1px solid var(--line); background: inherit; } h1 { margin: 0; font-size: 18px; } header p { margin: 0; color: var(--mute); }
section { max-width: 1500px; margin: 0 auto; padding: 28px 24px; border-bottom: 1px solid var(--line); } h2 { margin: 0 0 14px; font-size: 20px; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; } figure { margin: 0; } figcaption { margin-bottom: 6px; font-weight: 600; } .shot { height: 620px; overflow: auto; border: 1px solid var(--line); border-radius: 10px; background: #fff; } .shot img { display: block; width: 100%; }
fieldset { display: inline-flex; flex-wrap: wrap; gap: 6px 14px; margin: 14px 24px 0 0; padding: 8px 14px; border: 1px solid var(--line); border-radius: 10px; } legend { padding: 0 6px; color: var(--mute); font-size: 14px; } label { display: inline-flex; gap: 6px; align-items: center; min-height: 32px; cursor: pointer; } input { accent-color: var(--blue); width: 18px; height: 18px; }
section.done h2::after { content: " \\2713"; color: light-dark(#0b6b3a, #8fd6a8); } @media (max-width: 800px) { .two { grid-template-columns: 1fr; } .shot { height: 460px; } }
</style><header><h1>Which answer is easier to read?</h1><p id="state" role="status"></p><p>Twelve pairs, about ten minutes. Each side is another way to show an answer to the same question. The sides change places at random.</p></header><main></main>
<script>
const PAIRS = __PAIRS__, KEY = "visual-ab-ratings", served = location.protocol.startsWith("http"), kept = JSON.parse(localStorage.getItem(KEY) ?? "{}");
const state = document.querySelector("#state"), whole = (r) => r?.better && r.left && r.right;
async function keep() {
  localStorage.setItem(KEY, JSON.stringify(kept)); const n = PAIRS.filter((p) => whole(kept[p.id])).length;
  let where = "kept in this browser only"; if (served) try { if ((await fetch("ratings", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(kept) })).ok) where = "saved"; } catch {}
  state.textContent = `${n} of ${PAIRS.length} rated, ${where}`;
}
const ask = (id, field, title, options) => { const f = document.createElement("fieldset"); f.innerHTML = `<legend>${title}</legend>`; for (const [v, name] of options) { const l = document.createElement("label"), i = document.createElement("input"); i.type = "radio"; i.name = `${id}-${field}`; i.checked = kept[id]?.[field] === v; i.onchange = () => { (kept[id] ??= {})[field] = v; f.closest("section").classList.toggle("done", !!whole(kept[id])); keep(); }; l.append(i, name); f.append(l); } return f; };
for (const [k, p] of PAIRS.entries()) {
  const s = document.createElement("section"), h = document.createElement("h2"), two = document.createElement("div"); h.textContent = `${k + 1}. ${p.question}`; two.className = "two";
  for (const side of ["left", "right"]) { const f = document.createElement("figure"); f.innerHTML = `<figcaption>${side === "left" ? "Left" : "Right"}</figcaption><div class="shot" tabindex="0"><img alt="The answer on the ${side}" loading="lazy"></div>`; f.querySelector("img").src = p[side]; two.append(f); }
  s.append(h, two, ask(p.id, "better", "Which one do you prefer?", [["left", "Left"], ["tie", "No difference"], ["right", "Right"]]), ask(p.id, "left", "Left: found the answer in under 5 seconds?", [["y", "Yes"], ["n", "No"]]), ask(p.id, "right", "Right: found the answer in under 5 seconds?", [["y", "Yes"], ["n", "No"]]));
  if (whole(kept[p.id])) s.className = "done"; document.querySelector("main").append(s);
}
keep();
</script></html>"""


def build(folder: Path, report: Path) -> None:
    """One pair of each intent and then more, always the same ones for the same run. Neutral names for the pictures, and the key in a file that the page does not read."""
    report.mkdir(parents=True, exist_ok=True)
    cases = [json.loads(f.read_text()) for f in sorted((folder / "raw").glob("*_A_1.json")) if (folder / "shots" / f"case_{f.name.split('_')[0]}_B_desktop.png").exists() and "error" not in json.loads(f.read_text())]
    rng, by_intent = random.Random(11), {}
    for c in cases:
        by_intent.setdefault(c["intent"], []).append(c)
    for v in by_intent.values():
        rng.shuffle(v)
    chosen = [v[0] for v in by_intent.values()] + [v[1] for v in by_intent.values() if len(v) > 1 and v[0]["intent"] not in ("chit_chat", "unanswerable")]
    chosen = chosen[:PAIRS]
    rng.shuffle(chosen)
    (report / "pairs").mkdir(exist_ok=True)
    shown, key = [], {}
    for i, c in enumerate(chosen, 1):
        order = rng.choice(["AB", "BA"])
        for side, m in zip(("left", "right"), order):
            (report / "pairs" / f"{i:02}_{side}.png").write_bytes((folder / "shots" / f"case_{c['case']}_{m}_desktop.png").read_bytes())
        shown.append({"id": f"p{i:02}", "question": c["question"], "left": f"pairs/{i:02}_left.png", "right": f"pairs/{i:02}_right.png"})
        key[f"p{i:02}"] = {"case": c["case"], "intent": c["intent"], "left": order[0], "right": order[1]}
    (report / "human_key.json").write_text(json.dumps(key, indent=1))
    (report / "human_review.html").write_text(PAGE.replace("__PAIRS__", json.dumps(shown, ensure_ascii=False).replace("</", "<\\/")))


def serve(report: Path, port: int) -> None:
    class Page(SimpleHTTPRequestHandler):
        def __init__(self, *a):
            super().__init__(*a, directory=str(report))

        def do_POST(self):
            size = int(self.headers.get("content-length", 0))
            host = self.headers.get("origin", "")
            if self.path != "/ratings" or size > 20_000 or not re.fullmatch(rf"http://(127\.0\.0\.1|localhost):{port}", host):
                return self.send_error(400)
            given = json.loads(self.rfile.read(size))
            ok = {k: {f: v for f, v in r.items() if (f == "better" and v in ("left", "right", "tie")) or (f in ("left", "right") and v in ("y", "n"))} for k, r in given.items() if re.fullmatch(r"p\d\d", k)}
            (report / "human_ratings.json").write_text(json.dumps(ok, indent=1))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_):
            pass

    print(f"http://127.0.0.1:{port}/human_review.html", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Page).serve_forever()


if __name__ == "__main__":
    serve(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 8765)
