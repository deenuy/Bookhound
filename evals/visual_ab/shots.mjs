// Step 2. Opens every saved answer on the real page, measures what a reader sees before any click, and takes the pictures.
//
// usage: node shots.mjs FOLDER     PAGE_A and PAGE_B are the addresses of the page for each way. They may be two versions of the page.
// It uses the Chrome that is installed, so nothing is downloaded.
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";

const folder = process.argv[2], PAGES = { A: process.env.PAGE_A ?? "http://127.0.0.1:3000", B: process.env.PAGE_B ?? process.env.PAGE_A ?? "http://127.0.0.1:3000" };
const SIZES = { desktop: { width: 1440, height: 900 }, mobile: { width: 390, height: 844 } };
const raw = join(folder, "raw"), shots = join(folder, "shots");
mkdirSync(shots, { recursive: true });

/** Runs in the page. The key answer is the first sentence that is about the subject: a line on how a name was read, or how many books were found, is not. */
function measure() {
  const turn = [...document.querySelectorAll(".turn")].at(-1), region = turn.querySelector("[aria-live]"), count = (t) => (t.match(/[\p{L}\p{N}][\p{L}\p{N}'’.,/+-]*/gu) ?? []).length;
  const shown = [region, ...[...region.parentElement.children].filter((e) => e !== region && e.tagName !== "H2" && !e.querySelector("[data-click]") && !e.matches("[data-click]"))];
  const chips = [...region.querySelectorAll(".cite")].map((e) => e.innerText).join(" ");
  const OWN = /^(?:I read “|I searched the books by |I found no book by “|“[^”]+” is not by |\d+ titles? in your library )/;
  const texts = [], walk = document.createTreeWalker(region, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) if (!walk.currentNode.parentElement.closest(".cite, button, thead") && walk.currentNode.data.trim()) texts.push(walk.currentNode);
  let before = 0, key = null;
  for (const block of new Set(texts.map((t) => t.parentElement.closest("p, li, dd, dt, td, th, blockquote, h3, h4, b") ?? t.parentElement))) {
    const text = block.innerText.trim();
    if (block.tagName !== "DT" && block.tagName !== "TH" && !OWN.test(text)) { key = block; break; }
    before += count(text);
  }
  let fold = false;
  if (key) {
    const range = document.createRange(), first = texts.find((t) => key.contains(t));
    range.setStart(first, 0); range.setEnd(first, Math.min(first.length, Math.max(first.data.search(/[.!?](\s|$)/) + 1, 40)));
    const r = range.getBoundingClientRect(), box = document.querySelector(".ask form")?.getBoundingClientRect();
    fold = r.top >= 0 && r.bottom <= (box && box.top > r.top ? Math.min(innerHeight, box.top) : innerHeight);
  }
  return { words: shown.reduce((n, e) => n + count(e.innerText), 0), chip_words: count(chips), before_key: before, fold, height: Math.round(region.getBoundingClientRect().height), overflow: document.documentElement.scrollWidth > innerWidth + 1,
    blocks: [...region.querySelectorAll("[data-block]")].map((e) => e.dataset.block), text: region.innerText };
}

const browser = await chromium.launch({ channel: "chrome", headless: true }), seen = {};
for (const [name, viewport] of Object.entries(SIZES)) {
  const context = await browser.newContext({ viewport, deviceScaleFactor: 1, isMobile: name === "mobile", hasTouch: name === "mobile", reducedMotion: "reduce", colorScheme: "light" }), page = await context.newPage();
  for (const file of readdirSync(raw).filter((f) => f.endsWith(".json")).sort()) {
    const r = JSON.parse(readFileSync(join(raw, file), "utf8"));
    if (r.error) continue;
    await page.goto(`${PAGES[r.mode]}/search?run=${r.run}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => [...document.querySelectorAll(".turn [aria-live]")].at(-1)?.innerText.trim(), null, { timeout: 60000 });
    await page.addStyleTag({ content: "nextjs-portal { display: none }" });
    await page.evaluate(() => document.fonts.ready);
    await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
    await page.evaluate(() => scrollTo(0, 0));
    (seen[`${r.case}_${r.mode}_${r.repeat}`] ??= {})[name] = await page.evaluate(measure);
    if (r.repeat === 1) {
      // How long it took is measured elsewhere. On the picture it would tell the judge which one was slow, and that depends on what else the computer did.
      await page.evaluate(() => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); while (w.nextNode()) if (/^Worked for\b/.test(w.currentNode.parentElement.innerText?.trim() ?? "")) w.currentNode.data = /^Worked/.test(w.currentNode.data.trim()) ? "Worked on it" : ""; });
      const to = (more) => join(shots, `case_${r.case}_${r.mode}_${name}${more}.png`);
      await page.screenshot({ path: to("_fold") });
      // The whole answer. What stays in place while a reader scrolls would lie across the middle of a long picture.
      const still = await page.addStyleTag({ content: "header, .ask form, [role=status] { position: static !important } body > div > header, main > header { display: none !important } .ask { padding: 16px !important; margin: 0 !important }" });
      await page.evaluate(() => document.querySelectorAll("body *").forEach((e) => { if (["fixed", "sticky"].includes(getComputedStyle(e).position) && !e.closest("nav, aside")) e.style.setProperty(e.closest(".ask") ? "position" : "display", e.closest(".ask") ? "static" : "none", "important"); }));
      await page.locator(".ask").first().screenshot({ path: to("") });
      await still.evaluate((e) => e.remove());
    }
    console.log(name, file);
  }
  await context.close();
}
await browser.close();
writeFileSync(join(folder, "seen.json"), JSON.stringify(seen, null, 1));
