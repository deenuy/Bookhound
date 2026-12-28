"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { addDropped, useUpload } from "@/adding";
import { api } from "@/lib";

export type Progress = {
  counts: Record<string, number>; total: number; waiting: number; eta_seconds: number | null; paused: boolean; making_room?: boolean;
  worker: "processing" | "paused" | "idle" | "waiting for models" | "stopped";
  active: { id: number; title: string; stage: string; page_count: number }[];
  recent: { id: number; title: string; doc_type: string; page_count: number }[];
  folders: { path: string; label: string; status: "waiting" | "scanning" | "watching" | "missing"; files: number; scanned_at: string | null; skipped: Record<string, number> }[];
  problems: { error: string; n: number; titles: string[] }[];
  incomplete: { id: number; title: string; faults: string[] }[];
};

/** Asks often while there is work and rarely when there is none. */
export function useProgress() {
  const [data, setData] = useState<Progress | null>(null);
  const [error, setError] = useState("");
  const again = useRef(() => {});
  useEffect(() => {
    let timer = 0, live = true;
    const load = async () => {
      clearTimeout(timer);
      let busy = true;
      try {
        const p = await api<Progress>("/ingestion");
        busy = p.waiting > 0 || p.folders.some((f) => f.status === "waiting" || f.status === "scanning");
        if (live) { setData(p); setError(""); }
      } catch (e) { if (live) setError((e as Error).message); }
      if (live) timer = window.setTimeout(load, document.hidden ? 20000 : busy ? 2000 : 8000);
    };
    again.current = load;
    load();
    return () => { live = false; clearTimeout(timer); };
  }, []);
  return { data, error, reload: () => again.current() };
}

/** Covers the window while something is dragged over it, on every page. */
export function DropAnywhere() {
  const [over, setOver] = useState(false);
  const router = useRouter();
  useEffect(() => {
    let depth = 0;
    const files = (e: DragEvent) => e.dataTransfer?.types.includes("Files");
    const enter = (e: DragEvent) => { if (files(e)) { e.preventDefault(); depth++; setOver(true); } };
    const move = (e: DragEvent) => { if (files(e)) e.preventDefault(); };
    const leave = (e: DragEvent) => { if (files(e) && --depth <= 0) { depth = 0; setOver(false); } };
    const drop = (e: DragEvent) => { if (!files(e)) return; e.preventDefault(); depth = 0; setOver(false); void addDropped(e.dataTransfer!); router.push("/add"); };
    addEventListener("dragenter", enter); addEventListener("dragover", move); addEventListener("dragleave", leave); addEventListener("drop", drop);
    return () => { removeEventListener("dragenter", enter); removeEventListener("dragover", move); removeEventListener("dragleave", leave); removeEventListener("drop", drop); };
  }, [router]);
  return over ? <div className="dropping"><p>Drop to add to your library</p></div> : null;
}

/** The small status above the account. It is there only while something is happening. */
export function Working() {
  const { data } = useProgress();
  const up = useUpload(), page = usePathname();
  if (page === "/add") return null;
  if (up && up.done < up.total) return <Link href="/add" className="working">Copying {up.done + 1} of {up.total}</Link>;
  if (!data?.waiting) return null;
  const ready = (data.counts.ready ?? 0).toLocaleString();
  return <Link href="/add" className="working">{data.worker === "waiting for models" ? "Models needed" : data.paused ? "Processing paused" : `${ready} of ${data.total.toLocaleString()} ready`}</Link>;
}
