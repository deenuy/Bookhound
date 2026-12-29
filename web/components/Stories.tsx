"use client";
import Link from "next/link";
import { useId, useState } from "react";
import { api } from "@/lib";
import { EMPTY, fitting, PARTS, type Parts, type Story, storyText } from "@/stories";
import { Copy } from "./Prose";
import { Problem, useApi } from "./ui";
import css from "./Stories.module.css";

type Kept = { on: boolean; stories: Story[] };

/** The empty form, or a story to change. What stands in it is saved as it was typed. */
function Form({ story, onSaved, onClose }: { story?: Story; onSaved: () => void; onClose?: () => void }) {
  const id = useId(), [title, setTitle] = useState(story?.title ?? ""), [parts, setParts] = useState<Parts>({ ...EMPTY, ...story?.story }), [busy, setBusy] = useState(false), [problem, setProblem] = useState("");
  const save = (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setProblem("");
    api(story ? `/stories/${story.id}` : "/stories", { method: story ? "PUT" : "POST", body: { title, ...parts } })
      .then(() => { setBusy(false); onClose?.(); onSaved(); }, (x) => { setBusy(false); setProblem(x.message); });
  };
  return (
    <form className={css.form} onSubmit={save}>
      <label htmlFor={`${id}title`}>Title</label><input id={`${id}title`} value={title} maxLength={120} required placeholder="A few words to find it again" onChange={(e) => setTitle(e.target.value)} />
      {PARTS.map(([key, name, hint]) => <div key={key}><label htmlFor={id + key}>{name}</label><textarea id={id + key} rows={2} maxLength={2500} value={parts[key]} placeholder={hint} onChange={(e) => setParts({ ...parts, [key]: e.target.value })} /></div>)}
      <Problem text={problem} />
      <p className={css.actions}>{onClose && <button type="button" onClick={onClose}>Cancel</button>}<button className="main" data-click="story.save" disabled={busy || !title.trim() || !Object.values(parts).some((x) => x.trim())}>{busy ? "Saving" : "Save story"}</button></p>
    </form>
  );
}

function Card({ s, on, onChanged }: { s: Story; on: boolean; onChanged: () => void }) {
  const [edit, setEdit] = useState(false), [problem, setProblem] = useState("");
  const remove = () => confirm(`Delete the story “${s.title}”? This can not be undone.`) && api(`/stories/${s.id}`, { method: "DELETE" }).then(onChanged, (e) => setProblem(e.message));
  if (edit) return <li><Form story={s} onSaved={onChanged} onClose={() => setEdit(false)} /></li>;
  return (
    <li>
      <header><h3>{s.title}</h3><Copy text={() => storyText(s)} label="Copy story" /></header>
      <dl>{PARTS.filter(([k]) => s.story[k]).map(([k, name]) => <div key={k}><dt>{name}</dt><dd>{s.story[k]}</dd></div>)}</dl>
      <Problem text={problem} />
      <p className={css.actions}>{on && <button type="button" data-click="story.edit" onClick={() => setEdit(true)}>Edit</button>}<button type="button" data-click="story.delete" onClick={remove}>Delete</button></p>
    </li>
  );
}

const List = ({ of, on, onChanged }: { of: Story[]; on: boolean; onChanged: () => void }) => <ul className={css.list}>{of.map((s) => <Card key={`${s.id}/${s.updated_at}`} s={s} on={on} onChanged={onChanged} />)}</ul>;

/** Under a question on personal experience: the stories that fit it, or the empty form. They are not a part of the answer, of a copy or of an export. */
export function StoriesFor({ question }: { question: string }) {
  const { data, error, reload } = useApi<Kept>("/stories"), [all, setAll] = useState(false);
  if (!data) return <Problem text={error} />;
  const fit = fitting(question, data.stories), shown = all ? data.stories : fit;
  return (
    <section className={css.stories} aria-label="Your own stories">
      <p className="quiet">{shown.length ? "Your own stories, in your own words. Only you can see them, and no model reads them." : `${data.stories.length ? "None of your stories speaks of this yet. " : ""}Write one down. Only you can see it, and no model reads it.`}</p>
      {shown.length ? <List of={shown} on={data.on} onChanged={reload} /> : data.on && <Form key={data.stories.length} onSaved={() => { setAll(true); reload(); }} />}
      <p className={css.actions}>{!all && data.stories.length > fit.length && <button type="button" data-click="story.all" onClick={() => setAll(true)}>Show all {data.stories.length}</button>}<Link className="button" href="/practise#stories">Your stories</Link></p>
    </section>
  );
}

/** Every story, on the page Practise. */
export function AllStories() {
  const { data, error, reload } = useApi<Kept>("/stories"), [adding, setAdding] = useState(false);
  if (!data) return <Problem text={error} />;
  return (
    <section id="stories" className={css.stories}>
      <h2>Your stories</h2>
      <p className="quiet">For questions such as “Tell me about a time when”. They stay as you wrote them. Only you can see them, and no model reads them.</p>
      {data.stories.length > 0 && <List of={data.stories} on={data.on} onChanged={reload} />}
      {!data.on ? null : adding ? <Form onSaved={reload} onClose={() => setAdding(false)} /> : <button type="button" data-click="story.new" onClick={() => setAdding(true)}>Write a story</button>}
    </section>
  );
}
