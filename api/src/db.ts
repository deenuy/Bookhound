import pg from "pg";

pg.types.setTypeParser(20, Number); // bigint ids fit comfortably in a JS number here

export const pool = new pg.Pool({ connectionString: process.env.DATABASE_URL, max: 10 });

export async function rows<T = any>(sql: string, params: unknown[] = []): Promise<T[]> {
  return (await pool.query(sql, params)).rows;
}

/** The permission rule. Every query that touches documents includes it. $1 is always the user. */
export const VISIBLE = `d.collection IN (SELECT name FROM collections WHERE members = '{}' OR $1 = ANY(members))`;
