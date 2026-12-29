// A diagram of an answer: the Mermaid text that our own code writes from the arrows, the drawing, and the check of what was drawn.
// The model never writes Mermaid. It names parts and what they do, and the answer service keeps the limits (ai/bookhound/agent/blocks.py).
export type Arrow = { source: string; label: string; target: string };

const SPECIAL = /["'`<>&#;:|\\[\](){}]/g; // what could mean something to Mermaid or to a page. The letters stay, in any language
const words = (x: string) => x.replace(SPECIAL, " ").replace(/\s+/g, " ").trim();

/** Every part has a number for a name and its words in quotes, so that a word such as "end" can not be read as an order. */
export function mermaidText(arrows: Arrow[]): string {
  const ids = new Map<string, string>(), id = (name: string) => ids.get(name) ?? (ids.set(name, `n${ids.size}`), ids.get(name)!);
  const lines = arrows.map((a) => `  ${id(a.source)} -->|"${words(a.label)}"| ${id(a.target)}`);
  return [`flowchart ${ids.size > 4 ? "TB" : "LR"}`, ...[...ids].map(([name, n]) => `  ${n}["${words(name)}"]`), ...lines].join("\n");
}

/** Whether a drawing holds shapes and words only: nothing that runs, nothing to press and no address outside this page. */
export function onlyShapes(svg: string): boolean {
  const rest = svg.replace(/\sxmlns(?::\w+)?="http:\/\/www\.w3\.org\/[^"]*"/g, "");
  return /^\s*<svg[\s>]/.test(rest) && !/<(?:script|foreignObject|image|img|a|iframe|animate|set)[\s/>]|\son\w+\s*=|@import|javascript:|https?:|\/\/|url\(\s*["']?(?!#|["'])|href\s*=\s*["'](?!#)/i.test(rest);
}

export type Colours = { dark: boolean; font: string; part: string; edge: string; ink: string; line: string; page: string };

let loaded: Promise<(typeof import("@mermaid-js/mermaid-base"))["default"]> | undefined;
/** Mermaid with the one kind of diagram that is used, loaded with the first diagram from our own server. Only once, because it refuses the same kind a second time. */
export const load = () => (loaded ??= Promise.all([import("@mermaid-js/mermaid-base"), import("@mermaid-js/diagram-flowchart")])
  .then(async ([{ default: mermaid }, { flowchart }]) => { await mermaid.registerPlugins([flowchart]); return mermaid; })
  .catch((e) => { loaded = undefined; throw e; })); // a file that did not arrive is asked for again with the next diagram

/** The drawing as SVG, or null when it can not be made or holds more than shapes. */
export async function draw(id: string, arrows: Arrow[], c: Colours): Promise<string | null> {
  const mermaid = await load();
  mermaid.initialize({
    startOnLoad: false, securityLevel: "strict", theme: "base", fontFamily: c.font,
    themeVariables: { darkMode: c.dark, fontFamily: c.font, fontSize: "16px", background: c.page, primaryColor: c.part, primaryBorderColor: c.edge, primaryTextColor: c.ink, textColor: c.ink, lineColor: c.line, edgeLabelBackground: c.page },
  });
  const { svg } = await mermaid.render(id, mermaidText(arrows));
  return onlyShapes(svg) ? svg : null;
}
