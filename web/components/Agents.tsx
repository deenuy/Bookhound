"use client";
import { type KeyboardEvent, type RefObject, useEffect, useId, useRef, useState } from "react";
import { type Agent, matching, pressed, typed, without } from "@/agents";
import { api } from "@/lib";
import { Icon } from "./Icon";
import css from "./Agents.module.css";

type Known = { agents: Agent[]; names: Record<string, string>; /** False until the server has answered, or failed to */ ready: boolean };
const NONE: Known = { agents: [], names: {}, ready: false };
let asked: Promise<Known> | undefined;

/** The agents of this library, asked for once. Without an answer there are none, and the box is what it was. */
export const loadAgents = () => (asked ??= api<Known>("/personas").then((k) => ({ agents: k.agents ?? [], names: k.names ?? {}, ready: true }), () => { asked = undefined; return { ...NONE, ready: true }; }));
export function useAgents(): Known {
  const [known, setKnown] = useState(NONE);
  useEffect(() => { let live = true; loadAgents().then((k) => live && setKnown(k)); return () => { live = false; }; }, []);
  return known;
}

type Field = HTMLInputElement | HTMLTextAreaElement;
type Box = { agents: Agent[]; text: string; setText: (t: string) => void; box: RefObject<Field | null>; chosen: string; onChoose: (id: string) => void; talk?: string; onTalk?: (value: string) => void; /** The lists open under the box and not above it */ below?: boolean };

/** Everything that a question box needs for agents: `lead` stands at its left end, `field` goes on the text field, `moved` hears where the caret is, and `key` is true when a key belonged to the list. */
export function useAgentBox({ agents, text, setText, box, chosen, onChoose, talk, onTalk, below }: Box) {
  const id = useId(), [caret, setCaret] = useState(0), [closed, setClosed] = useState<number | null>(null), [active, setActive] = useState(0), [menu, setMenu] = useState(false);
  const around = useRef<HTMLSpanElement>(null);
  const at = agents.length ? typed(text, caret) : null, found = at && at.at !== closed ? matching(agents, at.word) : [], open = found.length > 0, on = Math.min(active, found.length - 1);
  const who = agents.find((a) => a.id === chosen), place = below ? `${css.list} ${css.below}` : css.list;
  useEffect(() => setActive(0), [at?.word]);
  useEffect(() => { if (!at) setClosed(null); }, [!at]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!menu) return;
    around.current?.querySelector<HTMLElement>("[role=menu] button")?.focus();
    const away = (e: PointerEvent) => { if (!around.current?.contains(e.target as Node)) setMenu(false); };
    addEventListener("pointerdown", away);
    return () => removeEventListener("pointerdown", away);
  }, [menu]);
  const back = (to?: number) => requestAnimationFrame(() => { box.current?.focus(); if (to !== undefined) { box.current?.setSelectionRange(to, to); setCaret(to); } });
  const choose = (a: Agent) => {
    onChoose(a.id); setMenu(false);
    if (at && open) { const left = without(text, at.at, caret); setText(left.text); setCaret(left.caret); back(left.caret); } else back();
  };
  const inMenu = (e: KeyboardEvent) => {
    const items = [...e.currentTarget.querySelectorAll("button")], p = pressed(e.key, items.indexOf(document.activeElement as HTMLButtonElement), items.length);
    if (e.key === "Tab" || p?.act === "close") { e.preventDefault(); setMenu(false); back(); } else if (p?.act === "move") { e.preventDefault(); items[p.to].focus(); }
  };
  const lead = !agents.length ? null : (
    <>
      <span className={css.at} ref={around}>
        <button type="button" className={`plain ${css.plus}`} data-click="agents" aria-label="Choose an agent" title="Choose an agent" aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu(!menu)}><Icon name="plus" /></button>
        {menu && <div role="menu" aria-label="Agents" className={place} onKeyDown={inMenu}>
          <p aria-hidden>Agents</p>
          {agents.map((a) => <button key={a.id} type="button" role="menuitemradio" aria-checked={a.id === chosen} data-click="agent" onClick={() => choose(a)}><b>{a.name}</b><span>{a.about}</span></button>)}
          {onTalk && !!who?.talk?.length && <div role="group" aria-label="How long to speak"><p aria-hidden>How long to speak</p>{who.talk.map((t) => <button key={t.value} type="button" role="menuitemradio" aria-checked={t.value === talk} data-click="agent.length" onClick={() => { onTalk(t.value); setMenu(false); back(); }}>{t.name}</button>)}</div>}
        </div>}
        {open && !menu && <ul role="listbox" id={`${id}list`} aria-label="Agents" className={place}>
          {found.map((a, i) => <li key={a.id} role="option" id={`${id}${i}`} aria-selected={i === on} onMouseDown={(e) => e.preventDefault()} onMouseEnter={() => setActive(i)} onClick={() => choose(a)}><b>{a.name}</b><span>{a.about}</span></li>)}
        </ul>}
      </span>
      {who && <span className={css.chip}><Icon name="user" /><b>{who.name}{onTalk && talk !== who.talk?.[0]?.value && who.talk?.some((t) => t.value === talk) ? `, ${who.talk.find((t) => t.value === talk)!.name}` : ""}</b>
        <button type="button" className="plain" data-click="agent.remove" aria-label={`Remove ${who.name}`} title={`Remove ${who.name}`} onClick={() => { onChoose(""); back(); }}><Icon name="close" /></button></span>}
    </>
  );
  return {
    lead,
    moved: (el: Field) => setCaret(el.selectionStart ?? el.value.length),
    field: agents.length ? { role: "combobox", "aria-autocomplete": "list" as const, "aria-expanded": open, "aria-controls": open ? `${id}list` : undefined, "aria-activedescendant": open ? `${id}${on}` : undefined, onBlur: () => at && setClosed(at.at) } : {},
    key: (e: KeyboardEvent): boolean => {
      const p = open && !e.nativeEvent.isComposing && !e.shiftKey ? pressed(e.key, on, found.length) : null;
      if (!p) return false;
      e.preventDefault();
      if (p.act === "move") setActive(p.to); else if (p.act === "choose") choose(found[on]); else setClosed(at!.at);
      return true;
    },
  };
}
