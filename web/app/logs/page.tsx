"use client";
// The Logs page: owner only, like Services. The search itself is in components/Logs.tsx.
import { Suspense } from "react";
import { LogSearch } from "@/components/Logs";
import { useMe } from "@/components/Shell";

export default function Logs() {
  const { me } = useMe();
  if (!me.owner) return <div className="services"><h1>Logs</h1><p className="quiet">Only the owner of this library can read the logs.</p></div>;
  return <Suspense fallback={null}><LogSearch /></Suspense>;
}
