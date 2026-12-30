"use client";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { type Arrow, type Colours, draw, onlyShapes } from "@/diagram";
import { Copy } from "./Prose";
import css from "./Diagram.module.css";

/** The colours of the page as they are now. A drawing needs them as numbers, also because a copy of it has no page around it. */
function colours(at: HTMLElement): Colours {
  const probe = at.appendChild(document.createElement("i")), of = (name: string) => { probe.style.color = `var(--bh-${name})`; return getComputedStyle(probe).color; };
  const page = of("bg-canvas"), c = { page, part: of("bg-response"), edge: of("border-input"), ink: of("ink-primary"), line: of("ink-secondary") };
  probe.remove();
  const light = (page.match(/[\d.]+/g) ?? []).slice(0, 3).reduce((n, x) => n + Number(x), 0);
  return { ...c, dark: light < 380, font: getComputedStyle(at).fontFamily };
}

/** Parts and arrows as a drawing, and always as an outline too: for a reader who can not see it, for the notes, and for when it can not be drawn. */
export function Diagram({ arrows, outline, own }: { arrows: Arrow[]; outline: ReactNode; own?: boolean }) {
  const id = `d${useId().replace(/\W/g, "")}`, box = useRef<HTMLElement>(null), [svg, setSvg] = useState(""), [look, setLook] = useState(0);
  const same = JSON.stringify(arrows.map(({ source, label, target }) => ({ source, label, target })));
  useEffect(() => { // light and dark can change while the page is open
    const on = () => setLook((n) => n + 1), system = matchMedia("(prefers-color-scheme: dark)"), theme = new MutationObserver(on);
    system.addEventListener("change", on); theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => { system.removeEventListener("change", on); theme.disconnect(); };
  }, []);
  useEffect(() => {
    let gone = false;
    const t = setTimeout(async () => { // an answer that is still being written changes many times a second
      try {
        const [drawn, { default: clean }] = await Promise.all([draw(id, JSON.parse(same), colours(box.current!)), import("dompurify")]);
        const safe = drawn && clean.sanitize(drawn, { USE_PROFILES: { svg: true, svgFilters: true }, FORBID_TAGS: ["a", "image", "script", "foreignObject"] });
        if (!gone) setSvg(safe && onlyShapes(safe) ? safe : "");
      } catch { if (!gone) setSvg(""); }
    }, 300);
    return () => { gone = true; clearTimeout(t); };
  }, [id, same, look]);
  return (
    <figure className={css.diagram} ref={box}>
      <figcaption><b>{own ? "The plan as a picture" : "How it fits together"}</b>{svg && <Copy text={() => svg} label="Copy SVG" />}</figcaption>
      {svg && <div className={css.drawing} role="img" aria-label="Diagram. The outline below says the same in words." dangerouslySetInnerHTML={{ __html: svg }} />}
      {svg ? <details><summary>{own ? "In words" : "In words, with sources"}</summary>{outline}</details> : outline}
    </figure>
  );
}
