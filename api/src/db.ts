import pg from "pg";
import { line, scrub } from "./log.ts";

pg.types.setTypeParser(20, Number); // bigint ids fit comfortably in a JS number here

// A query waits at most 5 s for a connection and 30 s to finish, so a stuck database shows as an error, not a hang.
export const pool = new pg.Pool({ connectionString: process.env.DATABASE_URL, max: 10, connectionTimeoutMillis: 5000, query_timeout: 30_000 });
// A connection that breaks while idle (for example when Postgres restarts) is dropped here. Without a listener it would end the process.
pool.on("error", (err) => line("warn", { event: "database.connection_lost", code: "DATABASE_UNAVAILABLE", detail: scrub(err.message) }));

export async function rows<T = any>(sql: string, params: unknown[] = []): Promise<T[]> {
  return (await pool.query(sql, params)).rows;
}

/** The permission rule. Every query that touches documents includes it. $1 is always the user. */
export const VISIBLE = `d.collection IN (SELECT name FROM collections WHERE members = '{}' OR $1 = ANY(members))`;
