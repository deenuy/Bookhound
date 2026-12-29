"use client";
import { Due } from "@/components/Again";
import { AllStories } from "@/components/Stories";
import css from "./practise.module.css";

/** What a reader keeps for interviews: the questions that come back, and their own stories. */
export default function Page() {
  return (
    <div className={css.page}>
      <h1>Practise</h1>
      <Due />
      <AllStories />
    </div>
  );
}
