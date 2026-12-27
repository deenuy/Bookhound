import { Suspense } from "react";
import { Reader } from "@/components/Reader";

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  return <Suspense><Reader id={Number((await params).id)} /></Suspense>;
}
