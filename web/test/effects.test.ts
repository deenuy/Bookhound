// What an effect returns is called when the page changes. Newer browsers return a promise from the scroll methods, which the type check does not know, and calling it took down every page.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

const web = join(import.meta.dirname, "..");
const sources = ["app", "components"].flatMap((dir) => readdirSync(join(web, dir), { recursive: true, encoding: "utf8" }).filter((f) => /\.tsx?$/.test(f)).map((f) => join(dir, f)));
const RETURNS = /use(?:Layout)?Effect\(\(\) => (?!\{)[^\n]*\.(?:scroll\w*|play|animate|requestFullscreen)\(/;

test("no effect returns what a scroll or play method gives back", () => {
  assert.ok(sources.length > 20, "the sources were found");
  assert.match("useEffect(() => box.current?.scrollIntoView(), []);", RETURNS);
  assert.doesNotMatch("useEffect(() => { box.current?.scrollIntoView(); }, []);", RETURNS);
  assert.deepEqual(sources.filter((f) => RETURNS.test(readFileSync(join(web, f), "utf8"))), []);
});
