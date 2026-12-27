// Clicks as a stream. With NATS_URL set, each click goes to a JetStream log on this computer, and one consumer writes it to Postgres.
// Without it, or while the broker is away, publish says no and the caller writes to Postgres itself. Nothing here can stop the api.
import { createHash } from "node:crypto";
import type { JetStreamClient, JetStreamManager } from "@nats-io/jetstream";

/** One click as it travels. `v` is the shape of the message, so a later consumer can still read what an earlier api wrote. */
export type Message<E> = { v: 1; user: string; received: string; event: E };
type Handler<E> = (m: Message<E>) => Promise<unknown>;

const STREAM = "CLICKS", CONSUMER = "store", ANSWER = 1000, RETRY = 5000, S = 1_000_000_000; // JetStream counts in nanoseconds
const url = process.env.NATS_URL ?? "";
let live: { js: JetStreamClient; jsm: JetStreamManager } | null = null;

export const streaming = () => !!live;
const wait = (ms: number) => new Promise((ok) => setTimeout(ok, ms).unref());
// A subject can not hold an address with dots, and a reader's own subject lets their clicks be removed from the log alone.
const subject = (user: string, name = ">") => `clicks.v1.${createHash("sha256").update(user).digest("hex").slice(0, 16)}.${name}`;

/** True only when the broker has every click on disk. After a false some may be there as well, which is harmless: each is stored once. */
export async function publish<E extends { id: string; name: string }>(user: string, received: Date, events: E[]): Promise<boolean> {
  const js = live?.js;
  if (!js) return false;
  try {
    await Promise.all(events.map((event) => js.publish(subject(user, event.name), JSON.stringify({ v: 1, user, received: received.toISOString(), event } satisfies Message<E>),
      { msgID: `${subject(user, "")}${event.id}`, timeout: ANSWER })));
    return true;
  } catch { return false; }
}

/** Removes one reader's clicks from the log. Without a broker there is nothing to remove, and the store refuses what turns up later. */
export const forget = async (user: string) => { await live?.jsm.streams.purge(STREAM, { filter: subject(user) }).catch(() => {}); };

export function consume<E>(handle: Handler<E>, say: (text: string) => void) {
  if (url) void (async () => {
    for (let said = "";;) {
      // Reconnecting is this loop's job alone, so there is one place that knows whether the stream can be used.
      try { await session(handle, say); said = ""; } catch (e) { const text = `The click stream is not available, so clicks go straight to the database. ${(e as Error).message}`; if (text !== said) say(said = text); }
      live = null;
      await wait(RETRY);
    }
  })();
}

async function session<E>(handle: Handler<E>, say: (text: string) => void) {
  const [{ connect }, { AckPolicy, DiscardPolicy, jetstream, jetstreamManager, StorageType }] = await Promise.all([import("@nats-io/transport-node"), import("@nats-io/jetstream")]);
  const nc = await connect({ servers: url, token: process.env.NATS_TOKEN || undefined, name: "bookhound-api", reconnect: false, timeout: 2000 });
  void nc.closed().then(() => { live = null; });
  try {
    const jsm = await jetstreamManager(nc), js = jetstream(nc);
    const shape = { subjects: ["clicks.v1.>"], storage: StorageType.File, max_age: 7 * 86400 * S, max_bytes: 64 * 2 ** 20, discard: DiscardPolicy.Old, duplicate_window: 120 * S };
    await jsm.streams.info(STREAM).then(() => jsm.streams.update(STREAM, shape), () => jsm.streams.add({ name: STREAM, ...shape }));
    await jsm.consumers.add(STREAM, { durable_name: CONSUMER, ack_policy: AckPolicy.Explicit, ack_wait: 30 * S, max_ack_pending: 256 });
    const messages = await (await js.consumers.get(STREAM, CONSUMER)).consume({ max_messages: 100, abort_on_missing_resource: true });
    live = { js, jsm };
    for await (const m of messages) {
      let message: Message<E>;
      try { message = m.json(); if (message.v !== 1) throw new Error(); } catch { m.term("This version is not known here"); continue; }
      // Acknowledged only after the row is in Postgres. A crash in between means it comes again, and the second copy changes nothing.
      try { await handle(message); m.ack(); } catch (e) {
        if (/^2[23]/.test((e as { code?: string }).code ?? "")) m.term("Postgres can not hold this row"); // it never will, so it must not block the rest
        else { m.nak(RETRY); say(`A click could not be stored and will be tried again. ${(e as Error).message}`); }
      }
    }
  } finally { live = null; await nc.close(); }
}
