from app.graph.builder import CausalEvidenceGraph
from app.investigation.challenger import run_challenger
from app.investigation.hypotheses import generate_hypotheses
from app.investigation.rootcause import analyze, validate_report
from app.investigation.timeline import reconstruct_timeline
from app.investigation.validator import score_hypotheses
from app.schemas.models import Classification, Confidence, RootCauseReport, Statement
from tests.helpers import ev
from tests.unit.test_graph import inv
from tests.unit.test_hypotheses_scoring import SIG, deploy


def run(evs):
    tl, undated = reconstruct_timeline(evs)
    g = CausalEvidenceGraph.build(SIG, evs, tl)
    hyps = score_hypotheses(generate_hypotheses(evs, g), evs, g, SIG)
    return hyps, g, undated


def red_herring_evidence():
    """web deployed just before onset, but its upstream cache failed first."""
    return [inv("web", ["cache"]), inv("cache", [], "memorystore"), deploy("web", "2026-01-10T09:58:00Z"),
            ev(entity="cache", content="OOM command not allowed; out of memory", ts="2026-01-10T10:00:00Z"),
            ev(entity="cache", content="out of memory again, evicted keys", ts="2026-01-10T10:00:30Z"),
            ev(entity="web", content="Unhandled exception: RedisTimeoutException from cache", ts="2026-01-10T10:01:00Z"),
            ev(entity="web", content="Unhandled exception: RedisTimeoutException from cache again", ts="2026-01-10T10:02:00Z")]


def test_challenger_can_reject_the_leader_using_graph_origin():
    evs = red_herring_evidence()
    hyps, g, _ = run(evs)
    res = run_challenger(hyps, evs, g)
    assert any(f.check == "origin_consistency" for f in res.findings)
    assert res.leading_rejected and res.leading_before != res.leading_after
    final = hyps[0]
    assert final.mechanism_id == "resource_exhaustion" and final.component == "cache"
    assert final.hypothesis_id == res.leading_after
    assert any(f.hypothesis_id == final.hypothesis_id for f in res.findings)  # the final leader itself was challenged


def test_challenger_penalty_recorded_in_breakdown_and_notes():
    evs = red_herring_evidence()
    hyps, g, _ = run(evs)
    run_challenger(hyps, evs, g)
    assert any("challenger_penalty" in h.score_breakdown for h in hyps)
    assert any(n.startswith("[challenger:") for h in hyps for n in h.challenger_notes)


def test_challenger_with_no_hypotheses_is_safe():
    res = run_challenger([], [], CausalEvidenceGraph())
    assert res.leading_after is None and not res.leading_rejected


def test_rootcause_returns_insufficient_for_no_hypotheses():
    rep = analyze([], [], None, CausalEvidenceGraph(), Classification(incident_class="unknown"), [], [])
    assert rep.outcome == "INSUFFICIENT_EVIDENCE" and rep.confidence == Confidence.INSUFFICIENT_EVIDENCE and not rep.strongly_supported


def test_rootcause_insufficient_for_single_source_support():
    evs = [inv("web", []), ev(content="429 too many requests"), ev(content="429 too many requests again", ts="2026-01-10T10:00:30Z")]
    hyps, g, und = run(evs)
    rep = analyze(evs, hyps, None, g, Classification(incident_class="x"), [], und)
    assert rep.outcome == "INSUFFICIENT_EVIDENCE"


def test_rootcause_diagnosis_with_corroborated_evidence():
    evs = [inv("web", []), deploy(), ev(entity="web", content="NullPointerException in handler", ts="2026-01-10T10:00:00Z"),
           ev(entity="web", content="Unhandled exception again NullPointerException", ts="2026-01-10T10:00:20Z")]
    hyps, g, und = run(evs)
    rep = analyze(evs, hyps, None, g, Classification(incident_class="x"), [], und)
    assert rep.outcome == "DIAGNOSIS" and rep.top_hypothesis_id == hyps[0].hypothesis_id
    assert "not proof of causation" in rep.causal_explanation


def test_validate_report_removes_unknown_ids_and_downgrades_unsupported_claims():
    evs = [ev()]
    rep = RootCauseReport(outcome="DIAGNOSIS", incident_class="x", headline="h", confidence=Confidence.STRONGLY_SUPPORTED,
                          strongly_supported=[Statement(text="made up claim", evidence_ids=["EV-LOG-DEADBEEF"])],
                          confirmed_facts=[Statement(text="fact", evidence_ids=["EV-LOG-DEADBEEF"])])
    clean, problems = validate_report(rep, evs)
    assert problems and not clean.strongly_supported and not clean.confirmed_facts
    assert clean.confidence == Confidence.POSSIBLE and any("Unsupported claim dropped" in u for u in clean.unknowns)
