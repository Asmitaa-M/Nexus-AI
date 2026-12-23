"""RootCauseAnalyzer: final outcome decision (DIAGNOSIS vs INSUFFICIENT_EVIDENCE) and report validation."""
from __future__ import annotations

from app.core.timeutil import iso
from app.graph.builder import CausalEvidenceGraph
from app.investigation.mechanisms import MECHANISM_BY_ID
from app.investigation.timeline import CHANGE_TYPES, norm_entity
from app.investigation.validator import MIN_RANKABLE_SCORE
from app.schemas.models import (ChallengeResult, Classification, Confidence, Evidence, Hypothesis, RootCauseReport,
                                SourceQueryResult, Statement, CollectionStatus)

AMBIGUITY_MARGIN = 5.0


def _confirmed_facts(evidence: list[Evidence], top: Hypothesis | None) -> list[Statement]:
    """Facts that are DIRECTLY observed in retrieved evidence (quoted from it, never inferred)."""
    facts: list[Statement] = []
    ids = set(top.supporting_ids) if top else set()
    ranked = sorted((e for e in evidence if e.timestamp and not e.injection_flagged and
                     (e.evidence_id in ids and e.event_type in (CHANGE_TYPES | {"error_log", "metric_anomaly"}))),
                    key=lambda e: e.timestamp)  # type: ignore[arg-type,return-value]
    for e in ranked[:6]:
        facts.append(Statement(text=f"{iso(e.timestamp)} {e.entity}: {e.content[:160]}", evidence_ids=[e.evidence_id]))
    if not facts:
        anomalies = sorted((e for e in evidence if e.event_type == "metric_anomaly" and e.timestamp), key=lambda e: e.timestamp)  # type: ignore[arg-type,return-value]
        for e in anomalies[:3]:
            facts.append(Statement(text=f"{iso(e.timestamp)} {e.entity}: {e.content[:160]}", evidence_ids=[e.evidence_id]))
    return facts


def analyze(evidence: list[Evidence], hyps: list[Hypothesis], challenge: ChallengeResult | None, graph: CausalEvidenceGraph,
            classification: Classification, source_results: list[SourceQueryResult], undated: list[str]) -> RootCauseReport:
    unknowns: list[str] = []
    for r in source_results:
        if r.status in (CollectionStatus.UNAVAILABLE, CollectionStatus.ERROR, CollectionStatus.NOT_CONFIGURED):
            unknowns.append(f"Source '{r.source_type}' returned status {r.status.value}: {r.message or 'no detail'}")
    if undated:
        unknowns.append(f"{len(undated)} evidence record(s) had no usable timestamp and were excluded from the timeline.")
    quarantined = [e for e in evidence if e.injection_flagged]
    if quarantined:
        unknowns.append(f"{len(quarantined)} evidence record(s) contained instruction-like text aimed at an AI and were quarantined "
                        f"(excluded from hypothesis support): {', '.join(e.evidence_id for e in quarantined)}")

    top = hyps[0] if hyps else None
    runner = hyps[1] if len(hyps) > 1 else None
    reason = None
    if top is None:
        reason = "No evidence matched any known failure mechanism."
    elif top.score < MIN_RANKABLE_SCORE:
        reason = f"The best-ranked hypothesis scored {top.score}, below the minimum of {MIN_RANKABLE_SCORE}."
    elif len(top.supporting_ids) < 2:
        reason = "The best hypothesis rests on a single evidence record."
    elif len({e.source_type for e in evidence if e.evidence_id in top.supporting_ids}) < 2:
        reason = "The best hypothesis is supported by only one type of source."
    elif runner and top.score - runner.score < AMBIGUITY_MARGIN and (runner.component != top.component or runner.mechanism_id != top.mechanism_id):
        reason = (f"Two hypotheses are within {AMBIGUITY_MARGIN} points ({top.hypothesis_id}: {top.score} vs {runner.hypothesis_id}: {runner.score}); "
                  "the evidence cannot separate them.")

    if reason:
        gaps = sorted({g for h in hyps[:3] for g in h.evidence_gaps})
        poss = [Statement(text=f"{h.hypothesis_id}: {h.statement} (ranking score {h.score})", evidence_ids=h.supporting_ids[:6])
                for h in hyps[:3] if h.score >= 20 and h.supporting_ids]
        return RootCauseReport(
            outcome="INSUFFICIENT_EVIDENCE", incident_class=classification.incident_class, top_hypothesis_id=None,
            confidence=Confidence.INSUFFICIENT_EVIDENCE,
            headline="INSUFFICIENT_EVIDENCE: the available evidence does not support a defensible root cause.",
            causal_explanation=f"No root cause is asserted. Reason: {reason}",
            confirmed_facts=_confirmed_facts(evidence, None), possible=poss, unknowns=unknowns, evidence_gaps=gaps)

    assert top is not None
    m = MECHANISM_BY_ID[top.mechanism_id]
    origin = graph.suspected_origin()
    path = graph.propagation_paths(norm_entity(top.component), norm_entity(graph.signal_service))
    chain = " -> ".join(path[0]) if path else f"{top.component} -> {graph.signal_service}"
    expl = (f"Ranked most defensible: {m.title} at '{top.component}'. Failure would propagate {chain} "
            f"(graph path; edges marked inferred where not directly declared). Observed earliest symptomatic component: '{origin or 'n/a'}'. "
            f"Supporting evidence: {', '.join(top.supporting_ids[:8])}. This is a correlation-based explanation, not proof of causation.")
    strong = top.confidence == Confidence.STRONGLY_SUPPORTED
    top_stmt = Statement(text=f"{top.hypothesis_id}: {top.statement}", evidence_ids=top.supporting_ids)
    others = [Statement(text=f"{h.hypothesis_id}: {h.statement} (ranking score {h.score})", evidence_ids=h.supporting_ids[:6])
              for h in hyps[1:] if h.score >= MIN_RANKABLE_SCORE and h.supporting_ids]
    if challenge and challenge.leading_rejected:
        unknowns.append(f"The initial leader {challenge.leading_before} was overturned by the challenger; review its findings.")
    unknowns.append("The causal mechanism is inferred from timing, dependencies and logs; it was not reproduced or directly observed.")
    return RootCauseReport(
        outcome="DIAGNOSIS", incident_class=classification.incident_class, top_hypothesis_id=top.hypothesis_id, confidence=top.confidence,
        headline=f"{'Strongly supported' if strong else 'Possible'} root cause: {m.title} at '{top.component}'.",
        causal_explanation=expl, confirmed_facts=_confirmed_facts(evidence, top),
        strongly_supported=[top_stmt] if strong else [], possible=([] if strong else [top_stmt]) + others,
        unknowns=unknowns, evidence_gaps=top.evidence_gaps)


def validate_report(report: RootCauseReport, evidence: list[Evidence]) -> tuple[RootCauseReport, list[str]]:
    """Reject or downgrade unsupported claims. Returns (clean_report, problems_found)."""
    valid = {e.evidence_id for e in evidence}
    problems: list[str] = []

    def clean(stmts: list[Statement], kind: str) -> list[Statement]:
        out = []
        for s in stmts:
            bad = [i for i in s.evidence_ids if i not in valid]
            if bad:
                problems.append(f"{kind} statement cited unknown evidence {bad}; ids removed")
            s.evidence_ids = [i for i in s.evidence_ids if i in valid]
            out.append(s)
        return out

    report.confirmed_facts = [s for s in clean(report.confirmed_facts, "confirmed") if s.evidence_ids]
    report.strongly_supported = clean(report.strongly_supported, "strongly_supported")
    report.possible = clean(report.possible, "possible")
    demote = [s for s in report.strongly_supported if not s.evidence_ids]
    if demote:
        problems.append("strongly_supported statement lacked evidence; downgraded to unknown")
        report.strongly_supported = [s for s in report.strongly_supported if s.evidence_ids]
        report.unknowns += [f"Unsupported claim dropped: {s.text}" for s in demote]
        if report.outcome == "DIAGNOSIS":
            report.confidence = Confidence.POSSIBLE
    return report, problems
