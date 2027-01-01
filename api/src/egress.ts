// What the web service itself sends to another computer, for the record of conversations: only the daily check for known vulnerabilities.
// The rest is noted by ai/bookhound/record.py. docs/CONVERSATION-RECORD-GUIDE.md.
import { rows } from "./db.ts";

const ON = /^(on|true|1|yes)$/i;
type Write = (sql: string, params: unknown[]) => Promise<unknown>;

/** The same fetch, which notes the exact text first. A failure of the note is logged, and never stops the request. */
export const noted = (send: typeof fetch, warn: (err: unknown) => void, write: Write = rows, on = ON.test(process.env.RECORD_CONVERSATIONS ?? "")): typeof fetch => !on ? send : async (input, init) => {
  const url = input instanceof Request ? input.url : String(input), method = init?.method ?? "GET";
  const text = `${method} ${url}${typeof init?.body === "string" ? `\n${init.body}` : ""}`;
  await write(`INSERT INTO egress_log (destination, host, exact_text_sent, allowed_by_rule) VALUES ('security_advisories', $1, $2, 'the daily check for known vulnerabilities, or the Scan button')`, [new URL(url).hostname, text]).catch(warn);
  return send(input, init);
};
