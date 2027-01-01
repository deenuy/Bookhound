import assert from "node:assert/strict";
import { test } from "node:test";
import { noted } from "../src/egress.ts";

const order: unknown[] = [];
const send = (async (url: string) => { order.push(url); return new Response("{}"); }) as typeof fetch;
const write = async (_sql: string, params: unknown[]) => { order.push(params); };
const never = (err: unknown) => { throw err; };
const ask = { method: "POST", body: '{"package":{"name":"fastify"}}', headers: { authorization: "secret" } };

test("the scan notes the exact text before it leaves, without the headers", async () => {
  order.length = 0;
  await noted(send, never, write, true)("https://api.osv.dev/v1/query", ask);
  assert.deepEqual(order, [["api.osv.dev", 'POST https://api.osv.dev/v1/query\n{"package":{"name":"fastify"}}'], "https://api.osv.dev/v1/query"]);
});

test("off, nothing is noted, and a note that fails stops nothing", async () => {
  order.length = 0;
  await noted(send, never, write, false)("https://api.osv.dev/v1/query", ask);
  assert.deepEqual(order, ["https://api.osv.dev/v1/query"]);
  const told: unknown[] = [];
  assert.equal((await noted(send, (e) => told.push(e), () => Promise.reject(new Error("no table")), true)("https://api.osv.dev/v1/query", ask)).status, 200);
  assert.equal(told.length, 1);
});
