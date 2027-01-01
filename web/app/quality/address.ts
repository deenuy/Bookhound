"use client";
import { useCallback } from "react";

export type Change = (changes: Record<string, string | null>) => void;

/** Keeps filters, the open part and the selected conversation in the address, so that a link, a reload and the back button from another page find them again.
 *  The address is replaced without loading anything, so the page keeps its place. A section after the # is done with once something is pressed. */
export function useAddress(): Change {
  return useCallback((changes) => {
    const p = new URLSearchParams(location.search);
    for (const [key, value] of Object.entries(changes)) if (value === null) p.delete(key); else p.set(key, value);
    history.replaceState(null, "", p.size ? `${location.pathname}?${p}` : location.pathname);
  }, []);
}
