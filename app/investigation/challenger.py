"""HypothesisChallenger: an independent attempt to DISPROVE the leading hypothesis.

It does not reuse the validator's lists. It re-derives facts straight from the raw evidence and the graph
(earliest symptoms, suspected origin, scope of affected components, source diversity) and applies penalties.
Penalties can change the ranking, i.e. the challenger CAN reject the leader.
"""
from __future__ import annotations

from datetime import timedelta

from app.graph.builder import CausalEvidenceGraph
from app.investigation.timeline import CHANGE_TYPES, norm_entity
from app.schemas.models import ChallengeFinding, ChallengeResult, Evidence, Hypothesis, Severity, SEVERITY_ORDER

PENALTY_CAP = 40.0
MAX_ROUNDS = 4  # each contender is challenged at most once, when it reaches the lead
TOL = timedelta(minutes=2)
STALE_AFTER = timedelta(minutes=90)


def _first_symptoms(evidence: list[Evidence]) -> dict[str, Evidence]:
    first: dict[str, Evidence] = {}
    for e in sorted((e for e in evidence if e.timestamp), key=lambda x: x.timestamp):  # type: ignore[arg-type,return-value]
        if e.event_type in ("error_log", "metric_anomaly") and SEVERITY_ORDER[e.severity] >= SEVERITY_ORDER[Severity.HIGH] and not e.injection_flagged:
            first.setdefault(norm_entity(e.entity), e)
    return first


def challenge_once(h: Hypothesis, hyps: list[Hypothesis], evidence: list[Evidence], graph: CausalEvidenceGraph) -> list[ChallengeFinding]:
    by_id = {e.evidence_id: e for e in evidence}
    locus = norm_entity(h.component)
    findings: list[ChallengeFinding] = []
    n = 0

    def add(check: str, desc: str, ids: list[str], pen: float) -> None:
        nonlocal n
        n += 1
        findings.append(ChallengeFinding(finding_id=f"{h.hypothesis_id}-C{n}", hypothesis_id=h.hypothesis_id, check=check,
                                         description=desc, evidence_ids=sorted(set(ids)), penalty=pen))

    first = _first_symptoms(evidence)
    sup = [by_id[i] for i in h.supporting_ids if i in by_id]
    changes = [e for e in sup if e.event_type in CHANGE_TYPES and e.timestamp]
    downstream = graph.dependents_of(locus) | {locus}

    # 1. temporal order: did symptoms precede the change?
    if changes and first:
        earliest_sym = min(first.values(), key=lambda e: e.timestamp)  # type: ignore[arg-type,return-value]
        late = [c for c in changes if c.timestamp > earliest_sym.timestamp + TOL]  # type: ignore[operator]
        if late and len(late) == len(changes):
            add("temporal_order", "Every supporting change happened AFTER the first observed symptom, so it cannot be the origin.",
                [c.evidence_id for c in late] + [earliest_sym.evidence_id], 25.0)
        # stale change: a very old change with symptoms much later
        stale = [c for c in changes if earliest_sym.timestamp - c.timestamp > STALE_AFTER]  # type: ignore[operator]
        if stale and len(stale) == len(changes):
            add("stale_change", "The supporting change is older than the correlation window; it is a weak candidate for a recent failure.",
                [c.evidence_id for c in stale], 10.0)

    # 2. origin consistency using the graph
    origin = graph.suspected_origin()
    if origin and origin != locus:
        if origin in graph.dependencies_of(locus):
            add("origin_consistency", f"The earliest symptoms appear on '{origin}', which '{locus}' depends on; '{locus}' may be a victim rather than the origin.",
                [first[origin].evidence_id] if origin in first else [], 15.0)
        elif origin not in downstream:
            add("origin_consistency", f"The earliest symptoms appear on '{origin}', which is unrelated to '{locus}' in the dependency graph.",
                [first[origin].evidence_id] if origin in first else [], 15.0)

    # 3. unexplained symptomatic components (outside the blast radius of the hypothesis)
    unexplained = [c for c in first if c not in downstream and c != "unknown"]
    if unexplained:
        add("scope_mismatch", f"Symptoms on {sorted(unexplained)} cannot be explained by a failure at '{locus}'.",
            [first[c].evidence_id for c in unexplained], min(20.0, 10.0 * len(unexplained)))

    # 4. predicted propagation not observed: dependents that report healthy error/latency metrics
    healthy = [e for e in evidence if e.event_type == "metric_normal" and norm_entity(e.entity) in graph.dependents_of(locus)
               and any(k in str(e.metadata.get("metric", "")).lower() for k in ("error", "latency", "5xx", "failure"))]
    if healthy:
        add("propagation_not_observed", "Components that depend on the suspected origin show normal error/latency metrics.",
            [e.evidence_id for e in healthy], 10.0)

    # 5. single-source support
    if len({e.source_type for e in sup}) <= 1:
        add("single_source", "All supporting evidence comes from one source type and has not been independently corroborated.",
            [e.evidence_id for e in sup], 12.0)

    # 6. low-reliability support
    if sup and sum(e.reliability for e in sup) / len(sup) < 0.6:
        add("low_reliability", "Supporting evidence is mostly low-reliability (e.g. tickets or flagged text).", [e.evidence_id for e in sup], 8.0)

    # 7. a rival explains the earliest symptom at least as well
    earliest = min(first.values(), key=lambda e: e.timestamp) if first else None  # type: ignore[arg-type,return-value]
    if earliest:
        for rival in hyps:
            if rival.hypothesis_id != h.hypothesis_id and earliest.evidence_id in rival.supporting_ids \
                    and earliest.evidence_id not in h.supporting_ids and h.score - rival.score <= 15:
                add("rival_explains_onset", f"{rival.hypothesis_id} ({rival.mechanism_id} at '{rival.component}') accounts for the earliest symptom, which {h.hypothesis_id} does not cite.",
                    [earliest.evidence_id], 10.0)
                break

    # 8. validator contradictions that still stand
    if h.contradicting_ids:
        add("standing_contradictions", f"{len(h.contradicting_ids)} item(s) of contradicting evidence remain unresolved.", h.contradicting_ids, 0.0)
    return findings


def run_challenger(hyps: list[Hypothesis], evidence: list[Evidence], graph: CausalEvidenceGraph) -> ChallengeResult:
    from app.investigation.validator import rank

    if not hyps:
        return ChallengeResult(leading_before=None, leading_after=None, narrative="No hypotheses to challenge.")
    before = hyps[0].hypothesis_id
    all_findings: list[ChallengeFinding] = []
    challenged: set[str] = set()
    for _ in range(MAX_ROUNDS):
        leader = hyps[0]
        if leader.hypothesis_id in challenged:
            break
        challenged.add(leader.hypothesis_id)
        fs = challenge_once(leader, hyps, evidence, graph)
        all_findings.extend(fs)
        penalty = min(PENALTY_CAP, sum(f.penalty for f in fs))
        if penalty:
            leader.score = round(max(0.0, leader.score - penalty), 1)
            leader.score_breakdown["challenger_penalty"] = -round(penalty, 1)
        leader.challenger_notes.extend(f"[challenger:{f.check}] {f.description}" for f in fs)
        rank(hyps)
        if hyps[0].hypothesis_id == leader.hypothesis_id:
            break  # the current leader survived its challenge
    after = hyps[0].hypothesis_id
    for h in hyps:
        if h.hypothesis_id == before and after != before:
            h.status = "rejected"
    missing = sorted({g for h in hyps[:1] for g in h.evidence_gaps})
    alternatives = [f"{h.hypothesis_id}: {h.mechanism_id} at '{h.component}' (score {h.score})" for h in hyps[1:4] if h.score >= 20]
    narrative = (f"Leading hypothesis {before} " + ("was REJECTED by the challenger; {0} now leads.".format(after) if after != before else
                 f"survived {len(all_findings)} challenge finding(s)." if all_findings else "survived with no findings."))
    result = ChallengeResult(leading_before=before, leading_after=after, leading_rejected=after != before, findings=all_findings,
                             missing_evidence=missing, alternatives=alternatives, narrative=narrative)
    return result
