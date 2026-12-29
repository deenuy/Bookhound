/** Part of a statement that has the answer in `mine (id)`: puts scores in the outbox, from where the worker sends them to Langfuse. In the same statement as the
 *  verdict, so there is never one without the other, and nobody waits for Langfuse. `values` is SQL written in this repository, never input. */
export const toLangfuse = (values: string) => `sent AS (INSERT INTO score_outbox (run_id, name, value, kind) SELECT s.* FROM mine, LATERAL (VALUES ${values}) s
  ON CONFLICT (run_id, name) DO UPDATE SET value = excluded.value, kind = excluded.kind, tries = 0, next_try = now())`;
