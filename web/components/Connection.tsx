"use client";
import { useEffect, useRef, useState } from "react";

/**
 * Says whether this page can reach the server that keeps the library, when the server has a name (such as "the Mac mini").
 * A computer that is not a server shows nothing. Checks are rare while connected and quick while not.
 * Good news goes away after a few seconds, so it does not cover the page. Bad news stays.
 */
export function Connection() {
  const [state, setState] = useState<{ host: string; up: boolean } | null>(null);
  const [seen, setSeen] = useState(false);
  const host = useRef("");
  useEffect(() => {
    let timer = 0, live = true;
    const check = async () => {
      let up = false;
      try {
        const r = await fetch("/api/ready", { cache: "no-store" });
        const d = await r.json().catch(() => ({}));
        if (d.host) host.current = d.host;
        up = r.ok;
      } catch {
        up = false; // the network or the server is gone
      }
      if (!live) return;
      setState({ host: host.current, up });
      timer = window.setTimeout(check, up ? 20000 : 4000);
    };
    check();
    return () => { live = false; clearTimeout(timer); };
  }, []);
  const up = state?.up;
  useEffect(() => {
    setSeen(false);
    if (!up) return;
    const timer = window.setTimeout(() => setSeen(true), 4000);
    return () => clearTimeout(timer);
  }, [up]);
  if (!state?.host || (up && seen)) return null;
  return state.up
    ? <p className="link-state" role="status">Connected to {state.host}</p>
    : <p className="link-state down" role="alert">Can&rsquo;t reach {state.host}. Bookhound reconnects by itself when it is back.</p>;
}
