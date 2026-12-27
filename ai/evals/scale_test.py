"""Index size, build time and filtered recall at scale, on synthetic clustered vectors.

    python evals/scale_test.py postgresql://bookhound:bookhound@127.0.0.1/bookhound_scale 100000
The database must exist and is overwritten. Latency depends on the machine, size per row does not.
"""
import sys
import time

import numpy as np
import psycopg
from pgvector import HalfVector
from pgvector.psycopg import register_vector

url, n = sys.argv[1], int(sys.argv[2])
rng = np.random.default_rng(0)
centres = rng.normal(size=(500, 1024)).astype(np.float32)


def sample(k):
    v = centres[rng.integers(0, 500, k)] + rng.normal(scale=1.0, size=(k, 1024)).astype(np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


with psycopg.connect(url, autocommit=True) as c:
    c.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(c)
    c.execute("DROP TABLE IF EXISTS t")
    c.execute("CREATE TABLE t (id int, owner int, embedding halfvec(1024))")  # each owner holds 2% of the rows
    with c.cursor().copy("COPY t FROM STDIN WITH (FORMAT BINARY)") as copy:
        copy.set_types(["int4", "int4", "halfvec"])
        for start in range(0, n, 5000):
            for i, v in enumerate(sample(min(5000, n - start)), start):
                copy.write_row((i, i % 50, HalfVector(v)))
    c.execute("SET maintenance_work_mem='3GB'")
    t = time.perf_counter()
    c.execute("CREATE INDEX t_hnsw ON t USING hnsw (embedding halfvec_cosine_ops) WITH (m=16, ef_construction=64)")
    build = time.perf_counter() - t
    c.execute("ANALYZE t")
    table, index = c.execute("SELECT pg_table_size('t'), pg_relation_size('t_hnsw')").fetchone()
    print(f"rows {n}  build {build:.0f}s  table {table / n:.0f} bytes/row  index {index / n:.0f} bytes/row")
    queries = [HalfVector(q) for q in sample(100)]
    c.execute("SET hnsw.ef_search=100")
    for label, where, iterative in (("everything", "", "off"), ("2% permitted, plain scan", "WHERE owner=7", "off"), ("2% permitted, iterative scan", "WHERE owner=7", "relaxed_order")):
        c.execute(f"SET hnsw.iterative_scan={iterative}")
        sql = f"SELECT id FROM t {where} ORDER BY embedding <=> %s LIMIT 10"
        ms, got, right = [], 0, 0
        for q in queries:
            c.execute("SET enable_indexscan=off")
            exact = {r[0] for r in c.execute(sql, (q,)).fetchall()}
            c.execute("SET enable_indexscan=on; SET enable_seqscan=off")
            t = time.perf_counter()
            found = {r[0] for r in c.execute(sql, (q,)).fetchall()}
            ms.append((time.perf_counter() - t) * 1000)
            c.execute("SET enable_seqscan=on")
            got += len(found)
            right += len(found & exact)
        print(f"{label:<30} returned {got / 100:.1f} of 10  recall {right / 1000:.2f}  p50 {np.median(ms):.1f} ms  p95 {np.percentile(ms, 95):.1f} ms")
