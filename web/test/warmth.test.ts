import assert from "node:assert/strict";
import { test } from "node:test";
import { nameProblem, type Opening, sorry } from "../warmth.ts";

const opening: Opening = { id: "ask.2", text: "Let me look.", wait: "Still reading.", after: 20, sorry: { timeout: "Too long.", other: "Not finished." } };

test("an apology is only for what went wrong on our side", () => {
  assert.equal(sorry(opening, "MODEL_TIMEOUT"), "Too long.");
  assert.equal(sorry(opening, "MODEL_UNAVAILABLE"), "Not finished.");
  assert.equal(sorry(opening, "BUDGET_REACHED"), undefined);
  assert.equal(sorry(opening, undefined), undefined); // stopped by the reader, or only the connection closed
  assert.equal(sorry(undefined, "MODEL_TIMEOUT"), undefined); // warmth is off
});

test("a name is checked before it is sent", () => {
  for (const good of ["", "  ", "Ada", "Jean-Luc", "O’Neil", "Mary Ann", "Zoë"]) assert.equal(nameProblem(good), "", good);
  for (const bad of ["A", "x".repeat(21), "Ada1", "<b>", "ada@example.org", "-Ada"]) assert.notEqual(nameProblem(bad), "", bad);
});
