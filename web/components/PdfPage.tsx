"use client";
import type { PDFDocumentProxy, RenderTask, TextLayer } from "pdfjs-dist";
import { useEffect, useRef, useState } from "react";
import type { Mark } from "./Reader";
import { Problem } from "./ui";

const flat = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

/** One PDF page: a canvas for the picture and an invisible text layer for selection and marks. */
export function PdfPage({ url, page, zoom, marks }: { url: string; page: number; zoom: number; marks: Mark[] }) {
  const canvas = useRef<HTMLCanvasElement>(null), layer = useRef<HTMLDivElement>(null), frame = useRef<HTMLDivElement>(null);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [ready, setReady] = useState(0);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true, close = () => {};
    (async () => {
      const lib = await import("pdfjs-dist");
      lib.GlobalWorkerOptions.workerSrc = "/pdfjs/pdf.worker.min.mjs";
      // Fetch only the byte ranges the open page needs. Large books start as fast as small ones.
      const task = lib.getDocument({ url, disableAutoFetch: true, disableStream: true, cMapUrl: "/pdfjs/cmaps/", standardFontDataUrl: "/pdfjs/standard_fonts/", wasmUrl: "/pdfjs/wasm/" });
      close = () => void task.destroy();
      if (!live) return close();
      const doc = await task.promise;
      if (live) setPdf(doc);
    })().catch((e) => live && setError(`This PDF could not be opened. ${e.message}`));
    return () => { live = false; setPdf(null); close(); };
  }, [url]);

  useEffect(() => {
    if (!pdf || page > pdf.numPages) return;
    let live = true, drawing: RenderTask | undefined, text: TextLayer | undefined;
    (async () => {
      const lib = await import("pdfjs-dist");
      const p = await pdf.getPage(page);
      if (!live || !canvas.current || !layer.current || !frame.current) return;
      const width = Math.min(frame.current.parentElement!.clientWidth - 32, 860) * zoom;
      const viewport = p.getViewport({ scale: width / p.getViewport({ scale: 1 }).width });
      const ratio = devicePixelRatio || 1, c = canvas.current;
      c.width = viewport.width * ratio;
      c.height = viewport.height * ratio;
      Object.assign(frame.current.style, { width: `${viewport.width}px`, height: `${viewport.height}px` });
      frame.current.style.setProperty("--total-scale-factor", String(viewport.scale));
      drawing = p.render({ canvas: c, viewport, transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0] });
      layer.current.replaceChildren();
      text = new lib.TextLayer({ textContentSource: p.streamTextContent(), container: layer.current, viewport });
      await Promise.all([drawing.promise, text.render()]);
      if (live) setReady((n) => n + 1);
    })().catch((e) => { if (live && e.name !== "RenderingCancelledException" && e.name !== "AbortException") setError(e.message); });
    return () => { live = false; drawing?.cancel(); text?.cancel(); };
  }, [pdf, page, zoom]);

  const key = JSON.stringify(marks);
  useEffect(() => {
    const spans = [...(layer.current?.querySelectorAll<HTMLElement>("span:not(.markedContent)") ?? [])];
    // Compare letters only. Line breaks and hyphens differ between the index and the page.
    let all = "";
    const starts = spans.map((s) => { const at = all.length; all += flat(s.textContent ?? ""); s.classList.remove("found", "highlight"); return at; });
    let first: HTMLElement | undefined;
    for (const m of JSON.parse(key) as Mark[]) {
      const start = flat(m.start), end = flat(m.end);
      const a = all.indexOf(start), e = a < 0 ? -1 : all.indexOf(end, a);
      if (a < 0 || !start) continue;
      const b = e < 0 ? a + start.length : e + end.length;
      spans.forEach((s, i) => { const len = flat(s.textContent ?? "").length; if (len && starts[i] < b && starts[i] + len > a) { s.classList.add(m.kind); if (m.kind === "found") first ??= s; } });
    }
    first?.scrollIntoView({ block: "center" });
  }, [ready, key]);

  return <><Problem text={error} /><div ref={frame} className="pdf"><canvas ref={canvas} /><div ref={layer} className="textLayer" /></div></>;
}
