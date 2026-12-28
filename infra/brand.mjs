// Makes every picture of the brand from the five drawings in docs/brand. Run it after a change to one of them: node infra/brand.mjs
// It needs rsvg-convert (brew install librsvg), and iconutil, which comes with macOS, for the Mac icon.
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";

const root = join(import.meta.dirname, ".."), tmp = mkdtempSync(join(tmpdir(), "bookhound-brand-"));
const read = (f) => readFileSync(join(root, "docs/brand", f), "utf8").trim();
const save = (f, data) => { mkdirSync(dirname(join(root, f)), { recursive: true }); writeFileSync(join(root, f), data); };
const NAVY = "#101B35", SOFT = "#D3E3FD", WHITE = "#FFFFFF", CANVAS = "#F8F9FA", MUTED = "#444746";
const svg = (w, h, inside) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}">${inside}</svg>\n`;
const inner = (text) => text.replace(/^<svg[^>]*>|<\/svg>$/g, "");
const png = (text, width) => { const f = join(tmp, "in.svg"); writeFileSync(f, text); return execFileSync("rsvg-convert", ["-w", String(width), f], { maxBuffer: 1 << 26 }); };
/** Lettering at a place and height. */
const word = (name, x, y, height, fill) => {
  const text = read(name), [, a, b, w, h] = /viewBox="(\S+) (\S+) (\S+) (\S+)"/.exec(text), k = height / h;
  return { width: w * k, svg: `<g fill="${fill}" transform="translate(${x - a * k} ${y - b * k}) scale(${k})">${inner(text)}</g>` };
};

const master = { navy: read("master-navy.svg"), white: read("master-white.svg") };
const mark = (name) => inner(master[name]).replace(/<path fill="[^"]*" d="M0 0h1024v1024H0z"\/>/, ""); // without the background
/** The badge: the whole mark inside a ring. The circle around each mark is given by its centre and radius in the master. */
const badge = (dark) => {
  const [name, r] = dark ? ["navy", 471] : ["white", 440], k = 0.93 * 480 / r;
  return `<circle cx="512" cy="512" r="496" fill="${dark ? NAVY : WHITE}" stroke="${dark ? SOFT : NAVY}" stroke-width="32"/><g transform="translate(${512 - 512 * k} ${512 - 540 * k}) scale(${k})">${mark(name)}</g>`;
};
const light = svg(1024, 1024, badge(false)), dark = svg(1024, 1024, badge(true));

// Web: the header, the browser tab, and a phone's home screen
save("web/components/badge-light.svg", light);
save("web/components/badge-dark.svg", dark);
save("web/app/icon.svg", svg(1024, 1024, `<style>.d{display:none}@media(prefers-color-scheme:dark){.l{display:none}.d{display:inline}}</style><g class="l">${badge(false)}</g><g class="d">${badge(true)}</g>`));
const small = [16, 32, 48].map((size) => [size, png(light, size)]); // for browsers that do not draw an SVG in the tab
const head = Buffer.alloc(6 + 16 * small.length);
head.writeUInt16LE(1, 2); head.writeUInt16LE(small.length, 4);
let at = head.length;
small.forEach(([size, data], i) => {
  const o = 6 + 16 * i;
  head.writeUInt8(size, o); head.writeUInt8(size, o + 1); head.writeUInt16LE(1, o + 4); head.writeUInt16LE(32, o + 6); head.writeUInt32LE(data.length, o + 8); head.writeUInt32LE(at, o + 12);
  at += data.length;
});
save("web/app/favicon.ico", Buffer.concat([head, ...small.map(([, data]) => data)]));
save("web/app/apple-icon.png", png(master.navy, 180)); // square, because the phone cuts the corners
for (const size of [192, 512]) save(`web/public/icons/badge-${size}.png`, png(light, size));
save("web/public/icons/maskable-512.png", png(svg(1024, 1024, `<path fill="${NAVY}" d="M0 0h1024v1024H0z"/><g transform="translate(102 82) scale(.8)">${mark("navy")}</g>`), 512)); // Android may cut it to a circle

// The lockup for documents, and the picture that a shared link shows
for (const [name, isDark] of [["light", false], ["dark", true]]) {
  const w = word("wordmark.svg", 356, 110, 100, isDark ? WHITE : "#000000");
  save(`docs/images/bookhound-${name}.svg`, svg(Math.ceil(356 + w.width + 8), 320, `<g transform="scale(.3125)">${badge(isDark)}</g>${w.svg}`));
}
const name = word("wordmark.svg", 470, 210, 98, "#000000"), line = word("tagline.svg", 472, 356, 27, MUTED), motto = word("motto.svg", 472, 408, 21, MUTED);
save("docs/images/bookhound-social.png", png(svg(1280, 640, `<path fill="${CANVAS}" d="M0 0h1280v640H0z"/><g transform="translate(100 160) scale(.3125)">${badge(false)}</g>${name.svg}${line.svg}${motto.svg}`), 1280));

// The Mac app: the light badge on a full white square. macOS cuts the corners of the square, so nothing is rounded or shaded here
const app = svg(1024, 1024, `<path fill="${WHITE}" d="M0 0h1024v1024H0z"/><g transform="translate(112.6 112.6) scale(.78)">${badge(false)}</g>`);
for (const [name, text] of Object.entries(master)) save(`docs/brand/icon-${name}-1024.png`, png(text, 1024));
save("desktop/build/icon.png", png(app, 1024));
const page = readFileSync(join(root, "desktop/src/starting.html"), "utf8"), uri = (text) => `data:image/svg+xml;base64,${Buffer.from(text.trim()).toString("base64")}`;
save("desktop/src/starting.html", page.replace(/<picture>.*<\/picture>/s, `<picture><source srcset="${uri(dark)}" media="(prefers-color-scheme: dark)"><img src="${uri(light)}" width="56" height="56" alt=""></picture>`));
if (process.platform === "darwin") {
  const set = join(tmp, "icon.iconset"); mkdirSync(set);
  // Without the plain 16 and 32 pixel pictures: iconutil packs those two in an old form that macOS draws with a damaged edge on a grey plate.
  for (const size of [16, 32, 128, 256, 512]) for (const [end, k] of [["", 1], ["@2x", 2]]) if (size * k > 16 && !(size === 32 && k === 1)) writeFileSync(join(set, `icon_${size}x${size}${end}.png`), png(app, size * k));
  execFileSync("iconutil", ["-c", "icns", set, "-o", join(root, "desktop/build/icon.icns")]);
}
rmSync(tmp, { recursive: true });
