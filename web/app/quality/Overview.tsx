"use client";
import Link from "next/link";
import { Icon } from "@/components/Icon";
import { useState } from "react";
import { attention, readiness, type Item, type Quality, type Readiness } from "./model";
import { Badge, Card } from "./parts";

function AttentionRow({ item }: { item: Item }) {
  return (
    <li>
      <Link href={item.href} className="qp-row">
        <span className={`qp-icon ${item.problem ? "problem" : "warn"}`}><Icon name="alert" /></span>
        <span className="qp-text"><strong>{item.title}</strong><span className="quiet">{item.detail}</span></span>
        <span className="qp-end"><Icon name="next" /></span>
      </Link>
    </li>
  );
}

const tone = (r: Readiness) => (r.ready === null ? "none" : r.ready ? "ok" : "warn") as "none" | "ok" | "warn";

/** The worst five problems show; the rest open with one control, so the panel stays the height of its neighbour. */
const SHOWN = 5;

/** What needs a person now, and how far the figures can be relied on. The targets follow below. */
export function QualityOverview({ q }: { q: Quality }) {
  const items = attention(q), rows = readiness(q), [more, setMore] = useState(false);
  const shown = more ? items : items.slice(0, SHOWN);
  return (
    <div className="qp-pair">
      <Card id="attention" title="Needs attention">
        {items.length === 0 ? <p className="quiet">Nothing needs attention right now.</p> : <>
          <ul className="qp-list">{shown.map((i) => <AttentionRow key={i.key} item={i} />)}</ul>
          {items.length > SHOWN && <p className="qp-more"><button type="button" className="plain qp-linkbutton" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Show fewer" : `Show ${items.length - SHOWN} more`}</button></p>}
        </>}
      </Card>
      <Card id="tested" title="What has been tested" side={`${rows.filter((r) => r.ready).length} of ${rows.length} can be relied on`}>
        <ul className="qp-readiness">
          {rows.map((r) => (
            <li key={r.area}>
              <span className="qp-text"><strong>{r.area}</strong>{r.ran && <span className="quiet">{r.ran}</span>}</span>
              <Badge tone={tone(r)}>{r.status}</Badge>
            </li>
          ))}
        </ul>
        <div className="qp-actions"><Link className="button main" href="/review">Review answers</Link></div>
      </Card>
    </div>
  );
}
