"""S8 R5: fixture contract and honest capability gating."""

from app.evaluation import chat_insight_eval as evaluation


def test_synthetic_fixture_contract():
    rows = evaluation.load_fixtures()
    evaluation.validate_fixtures(rows)
    assert len(rows) == 200
    assert len({row["id"] for row in rows}) == 200
    assert sum(row["split"] == "holdout" for row in rows) >= 40


def test_capability_never_unlocks_semantic_levels_without_reviewed_report():
    offline = evaluation.capability(False)
    assert offline["enabled"] == "L0"
    connected = evaluation.capability(True)
    assert connected["enabled"] == "L1"
    assert connected["report_present"] is False
    assert connected["blocked_reason"]
