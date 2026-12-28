"""Eval runs say what they were measured on, so the Quality page can tell a reviewed result from one that is not."""
from bookhound import evals


def test_a_retrieval_run_says_whether_unreviewed_questions_were_used(library):
    reviewed = evals.retrieval(k=5)
    assert reviewed["config"]["unreviewed"] is False
    everything = evals.retrieval(k=5, include_unreviewed=True)
    assert everything["config"]["unreviewed"] is True
    assert everything["config"]["questions"] >= reviewed["config"]["questions"]


def test_the_catalogue_check_counts_the_entries_with_a_fault(library):
    m = evals.identification()["metrics"]
    assert 0 <= m["with a known fault"] <= m["entries"]
    # The rate is stored to three decimals, so the count it implies may be off by a fraction of an entry.
    assert abs((m["entries"] - m["with a known fault"]) - m["without a known fault"] * m["entries"]) < 1
