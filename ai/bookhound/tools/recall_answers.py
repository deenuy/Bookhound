"""Memory of this reader's own questions."""
import re

from .. import db, record
from ..retrieval.search import Scope
from .base import Call, Tool


def run(c: Call, s: Scope):
    """Long-term memory of this reader's own questions. It returns notes, never evidence, so an old answer
    can guide a search but can not be cited as a source. Runs that used a document the reader can no longer see are left out."""
    where, params = s.where()
    past = db.rows(f"""SELECT r.id, r.question, r.answer, r.created_at::date AS day FROM agent_runs r, websearch_to_tsquery('english', %(q)s) tq
        WHERE r.user_id=%(user)s AND (r.checks->>'answered')::boolean AND coalesce(r.feedback, 0) >= 0
          AND to_tsvector('english', r.question || ' ' || r.answer) @@ tq
          AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(r.sources) x WHERE NOT EXISTS (
                SELECT 1 FROM documents d WHERE d.id=(x->>'document_id')::bigint AND {where}))
          AND NOT EXISTS (SELECT 1 FROM jsonb_path_query(r.answer_blocks, '$[*].items[*].document_id') x WHERE NOT EXISTS (
                SELECT 1 FROM documents d WHERE d.id=(x #>> '{{}}')::bigint AND {where}))
        ORDER BY ts_rank_cd(to_tsvector('english', r.question || ' ' || r.answer), tq) DESC, r.created_at DESC LIMIT 3""",
        params | {"q": " OR ".join(re.findall(r"[^\W_]{3,}", c.query)) or c.query})
    record.memory("read", "earlier_answers", runs=[p["id"] for p in past])
    return [], "\n".join(f"{p['day']} asked: {p['question']} Answer began: {p['answer'][:300]}" for p in past) or "Nothing asked before on this"


TOOL = Tool("recall_answers", "look up what this reader asked before and what was answered. Use when they refer to an earlier question", run)
