from types import SimpleNamespace

from app.course_fact_verifier import bind_research, verify_result_task


def test_stale_research_is_unverified_and_empty():
    research = SimpleNamespace(
        evidence_hash=lambda: "old",
        model_context=lambda: {"evidence_chunks": [{"text": "stale"}]},
    )
    assert bind_research(research, "new") == {
        "status": "unverified", "evidence_chunks": [], "binding": None,
    }


def test_bound_research_has_stable_binding():
    research = SimpleNamespace(
        evidence_hash=lambda: "same",
        model_context=lambda: {"evidence_chunks": [{"text": "source", "url": "x"}]},
    )
    bound = bind_research(research, "same")
    assert bound["status"] == "verified"
    assert bound["binding"]


def test_numeric_result_requires_explanation_basis():
    output = SimpleNamespace(name="total", value="16")
    task = SimpleNamespace(outputs=[output], explanation="unique values are 4 and 12")
    assert verify_result_task(task) == []
