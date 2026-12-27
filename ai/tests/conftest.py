import os
import sys
from pathlib import Path

import psycopg
import pytest

ADMIN = os.environ.get("TEST_ADMIN_URL", "postgresql://bookhound:bookhound@127.0.0.1:5432/bookhound")
TEST_DB = "bookhound_test"
os.environ |= {"DATABASE_URL": ADMIN.rsplit("/", 1)[0] + "/" + TEST_DB, "MODEL_PROVIDER": "offline", "LANGFUSE_PUBLIC_KEY": "", "RERANK_MODEL": ""}
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))


@pytest.fixture(scope="session")
def library(tmp_path_factory):
    """The sample library, ingested once with the offline baseline."""
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {TEST_DB} TEMPLATE {os.environ.get('TEST_TEMPLATE', 'template1')}")
    root = tmp_path_factory.mktemp("library")
    os.environ["DATA_DIR"] = str(tmp_path_factory.mktemp("data"))
    import make_samples
    from bookhound import db
    from bookhound.ingestion import ingest
    make_samples.build(root)
    db.migrate()
    db.check_embedding_profile()
    ingest.add_documents(root)
    db.rows("UPDATE collections SET ai_enabled=false, members='{lawyer}' WHERE name='Client matters'")
    ingest.process_documents()
    ingest.build_search_index()
    yield root
    db.pool().close()
