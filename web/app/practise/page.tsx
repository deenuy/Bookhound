"use client";
import { AllStories } from "@/components/Stories";
import css from "./practise.module.css";

/** What a reader keeps for interviews. */
export default function Page() {
  return (
    <div className={css.page}>
      <h1>Practise</h1>
      <AllStories />
    </div>
  );
}
