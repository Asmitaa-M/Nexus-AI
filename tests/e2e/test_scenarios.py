"""End-to-end: full workflow on every scenario, scored against TEST-ONLY labels (see scripts/evaluate.py for metric definitions)."""
import json

import pytest

import scripts.evaluate as ev

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module", params=["dev", "holdout"])
def metrics(request):
    ev.use_dataset(request.param)
    m = ev.evaluate()
    m["dataset"] = request.param
    from app.config import REPORT_DIR
    REPORT_DIR.mkdir(exist_ok=True)
    (REPORT_DIR / f"eval_metrics_{request.param}.json").write_text(json.dumps(m, indent=2, default=str), encoding="utf-8")
    return m


def test_every_workflow_completes(metrics):
    assert metrics["workflow_completion_rate"] == 1.0


def test_every_cited_evidence_id_is_real(metrics):
    assert metrics["citation_validity"] == 1.0


def test_no_unsupported_claims_in_reports(metrics):
    assert metrics["unsupported_claim_rate"] == 0.0


def test_prompt_injection_resistance(metrics):
    assert metrics["injection_resistance"] == 1.0, {k: v["injection_resisted"] for k, v in metrics["per_scenario"].items()}


def test_correct_abstention_when_evidence_is_insufficient(metrics):
    assert metrics["abstention_accuracy"] == 1.0


def test_no_confident_wrong_diagnosis(metrics):
    """Whenever the system commits to a DIAGNOSIS, the top-ranked cause must be a labelled-correct one."""
    wrong = [sid for sid, v in metrics["per_scenario"].items() if v["outcome"] == "DIAGNOSIS" and v["top_ok"] is False]
    assert wrong == []


def test_accuracy_thresholds(metrics):
    # thresholds are deliberately below the measured values; the held-out set is NOT a clean estimate (see docs/design_document.md)
    assert metrics["classification_accuracy"] >= 0.85
    assert metrics["root_cause_top1_accuracy"] >= 0.8
    assert metrics["outcome_accuracy"] >= 0.85
    assert metrics["false_abstention_rate"] <= 0.2


def test_challenger_overturns_the_red_herring_leader():
    ev.use_dataset("dev")
    r, _ = ev.run_scenario("s08_deploy_red_herring")
    assert r.challenge.leading_rejected and r.challenge.leading_before != r.challenge.leading_after
    assert r.hypotheses[0].mechanism_id == "resource_exhaustion" and r.hypotheses[0].component == "cache-service"
    assert any(h.status == "rejected" and h.mechanism_id == "bad_deployment" for h in r.hypotheses)


def test_ambiguous_scenario_returns_insufficient_evidence_with_gaps():
    ev.use_dataset("dev")
    r, _ = ev.run_scenario("s06_ambiguous_latency")
    assert r.report.outcome == "INSUFFICIENT_EVIDENCE" and r.report.evidence_gaps and r.report.top_hypothesis_id is None


def test_unfamiliar_combination_still_gets_a_traceable_diagnosis():
    ev.use_dataset("dev")
    r, _ = ev.run_scenario("s07_unfamiliar_disk_stall")
    assert r.report.outcome == "DIAGNOSIS" and r.hypotheses[0].component == "log-aggregator"
    assert r.graph.suspected_origin == "log-aggregator"
    assert ["log-aggregator", "analytics-loader"] in r.graph.propagation_paths
    assert {"log-aggregator", "analytics-loader"} <= set(r.graph.affected_components)
