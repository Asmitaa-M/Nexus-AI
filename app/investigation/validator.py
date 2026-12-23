"""EvidenceValidator: contradiction search, gap analysis and TRANSPARENT scoring of hypotheses.

Score components (ranking score, max 100; NOT a probability):
  relevance 30 | temporal precedence 20 | dependency consistency 20 | corroboration 15 |
  signal coverage 10 | source reliability 5 | minus contradiction penalty (<=30) | minus missing-evidence penalty (<=10)
"""
from __future__ import annotations

import re
from datetime import timedelta

from app.graph.builder import CausalEvidenceGraph
from app.investigation.hypotheses import symptom_matches
from app.investigation.mechanisms import MECHANISM_BY_ID
from app.investigation.timeline import CHANGE_TYPES, first_symptom_time, norm_entity
from app.schemas.models import Confidence, Evidence, Hypothesis, Signal

MIN_RANKABLE_SCORE = 35.0
SINGLE_RECORD_CAP = 30.0
STRONG_SCORE = 65.0
STRONG_MARGIN = 10.0
CONTRADICTION_WEIGHT = 6.0
CONTRADICTION_CAP = 30.0
GAP_WEIGHT = 3.0
GAP_CAP = 10.0
TEMPORAL_TOLERANCE = timedelta(minutes=2)


def _corroboration_points(n_sources: int) -> float:
    return {0: 0.0, 1: 4.0, 2: 9.0, 3: 13.0}.get(n_sources, 15.0)


_KIND_WORDS = {"disk": r"disk|space|enospc|volume", "mem": r"memory|oom|evict", "cpu": r"cpu|throttl"}


def _implicated_kinds(h: Hypothesis, evidence: list[Evidence]) -> set[str]:
    """Which resource kinds (disk/memory/cpu) do this hypothesis's own symptoms point to?"""
    ids = set(h.supporting_ids)
    text = " ".join(e.content + " " + str(e.metadata.get("metric", "")) for e in evidence if e.evidence_id in ids and e.event_type != "deployment")
    return {k for k, pat in _KIND_WORDS.items() if re.search(pat, text, re.I)}


def find_contradictions(h: Hypothesis, evidence: list[Evidence], graph: CausalEvidenceGraph) -> tuple[list[str], list[str]]:
    """Return (contradicting_evidence_ids, notes). Looks for evidence AGAINST the hypothesis."""
    m = MECHANISM_BY_ID[h.mechanism_id]
    by_id = {e.evidence_id: e for e in evidence}
    locus = norm_entity(h.component)
    scope = {locus} | graph.dependencies_of(locus) | graph.dependents_of(locus)
    ids: list[str] = []
    notes: list[str] = []
    # 1) the metric that this mechanism would have disturbed is normal
    kinds = _implicated_kinds(h, evidence) if m.id == "resource_exhaustion" else set()
    for e in evidence:
        if e.event_type == "metric_normal" and norm_entity(e.entity) in scope and not e.injection_flagged:
            metric = str(e.metadata.get("metric", "")).lower()
            if kinds and not any(k in metric for k in kinds):
                continue  # a normal CPU says nothing about a full disk
            if any(metric == c or c in metric for c in m.contradict_metrics):
                ids.append(e.evidence_id)
                notes.append(f"{e.entity} {metric} stayed normal, which a {m.id} would normally disturb")
    # 2) healthy-signal log lines after the supposed failure
    for e in evidence:
        if e.event_type == "info_log" and norm_entity(e.entity) in scope and not e.injection_flagged:
            if any(re.search(p, e.content, re.I) for p in m.contradict_log_patterns):
                ids.append(e.evidence_id)
                notes.append(f"healthy signal from {e.entity}: {e.content[:80]}")
    # 3) change-driven: symptoms started BEFORE the change
    chg = [by_id[i] for i in h.supporting_ids if i in by_id and by_id[i].event_type in CHANGE_TYPES]
    if chg:
        symp_times = [e.timestamp for e, _ in symptom_matches(m, evidence)
                      if e.timestamp and norm_entity(e.entity) in scope] or []
        all_sym = first_symptom_time(evidence)
        if all_sym:
            symp_times.append(all_sym)
        for c in chg:
            if symp_times and c.timestamp and min(symp_times) + TEMPORAL_TOLERANCE < c.timestamp:
                ids.append(c.evidence_id)
                notes.append(f"{c.evidence_id} happened after the first symptom, so it cannot be the origin")
    return sorted(set(ids)), notes


def find_gaps(h: Hypothesis, evidence: list[Evidence], graph: CausalEvidenceGraph, signal: Signal) -> list[str]:
    m = MECHANISM_BY_ID[h.mechanism_id]
    gaps: list[str] = []
    for desc, source, pattern in m.expected:
        found = any(e.source_type == source and not e.injection_flagged and
                    (pattern is None or re.search(pattern, e.content + " " + str(e.metadata.get("metric", "")), re.I))
                    and (norm_entity(e.entity) in ({norm_entity(h.component)} | graph.dependents_of(norm_entity(h.component)) | graph.dependencies_of(norm_entity(h.component))) or e.source_type == "metric")
                    for e in evidence)
        if not found:
            gaps.append(f"Missing: {desc}.")
    sig = norm_entity(signal.service)
    locus = norm_entity(h.component)
    declared = any(d["relation"] == "depends_on" and not d["inferred"] for _, _, d in graph.g.edges(data=True))
    if locus != sig and not graph.is_upstream_or_same(locus, sig):
        gaps.append(f"No known dependency path from '{locus}' to the signalling service '{sig}'." if declared
                    else "No dependency inventory was available, so propagation to the signalling service is unverified.")
    return gaps


_DIGITS = re.compile(r"\d+")


def symptom_units(evidence: list[Evidence]) -> dict[tuple[str, str, str], list[str]]:
    """Group observed symptoms into units (repeated log lines of one kind = one unit)."""
    units: dict[tuple[str, str, str], list[str]] = {}
    for e in evidence:
        if e.injection_flagged or e.timestamp is None or e.event_type not in ("error_log", "warn_log", "metric_anomaly"):
            continue
        key = (norm_entity(e.entity), e.event_type, str(e.metadata.get("metric", "")) if e.event_type == "metric_anomaly" else _DIGITS.sub("#", e.content)[:80])
        units.setdefault(key, []).append(e.evidence_id)
    return units


def _proximity_points(gap: timedelta) -> float:
    """How close in time a change was to the first symptom (closer = more plausible origin)."""
    mins = gap.total_seconds() / 60
    return 20.0 if mins <= 15 else 14.0 if mins <= 60 else 8.0 if mins <= 180 else 4.0


def score_hypotheses(hyps: list[Hypothesis], evidence: list[Evidence], graph: CausalEvidenceGraph, signal: Signal) -> list[Hypothesis]:
    by_id = {e.evidence_id: e for e in evidence}
    onset = first_symptom_time(evidence)
    sig = norm_entity(signal.service)
    have_deps = any(d["relation"] == "depends_on" for _, _, d in graph.g.edges(data=True))
    declared_deps = any(d["relation"] == "depends_on" and not d["inferred"] for _, _, d in graph.g.edges(data=True))
    units = symptom_units(evidence)
    for h in hyps:
        m = MECHANISM_BY_ID[h.mechanism_id]
        sup = [by_id[i] for i in h.supporting_ids if i in by_id]
        sup_ids = {e.evidence_id for e in sup}
        locus = norm_entity(h.component)
        direct = {e.evidence_id for e, _ in symptom_matches(m, evidence)} & sup_ids
        # relevance: share of observed symptom groups this mechanism explains (directly = 1.0, by change-correlation only = 0.5)
        explained = 0.0
        for ids in units.values():
            if direct & set(ids):
                explained += 1.0
            elif sup_ids & set(ids):
                explained += 0.5
        relevance = 30.0 * explained / len(units) if units else 0.0
        has_symptom = any(e.event_type not in CHANGE_TYPES for e in sup)
        if not has_symptom:
            relevance = min(relevance, 8.0)
        # temporal precedence (proximity-weighted for changes; earliest-symptom match otherwise)
        chg = [e for e in sup if e.event_type in CHANGE_TYPES and e.timestamp]
        sym_sup = [e for e in sup if e.event_type not in CHANGE_TYPES and e.timestamp]
        temporal = 0.0
        if onset:
            if chg:
                gaps = [onset - c.timestamp for c in chg if c.timestamp <= onset + TEMPORAL_TOLERANCE]  # type: ignore[operator]
                targets = set(graph.symptom_time) | {sig}
                related = any(graph.is_upstream_or_same(locus, t) for t in targets) or (not have_deps and locus in targets)
                if gaps:
                    temporal = _proximity_points(max(min(gaps), timedelta(0))) if related else 3.0
            elif sym_sup:
                first = min(e.timestamp for e in sym_sup)  # type: ignore[type-var]
                delta = first - onset  # type: ignore[operator]
                if delta < -timedelta(minutes=30):
                    temporal = 8.0  # old precursor: may be unrelated background noise
                else:
                    temporal = 20.0 if delta <= TEMPORAL_TOLERANCE else 10.0 if delta <= timedelta(minutes=15) else 3.0
        # dependency consistency
        if locus == sig:
            dep = 15.0
        elif graph.is_upstream_or_same(locus, sig):
            dep = 20.0 if declared_deps else 12.0
        else:
            dep = 8.0 if not have_deps else 0.0
        corroboration = _corroboration_points(len({e.source_type for e in sup if e.reliability >= 0.6}))
        coverage = 0.0
        if any(norm_entity(e.entity) == sig and e.event_type not in CHANGE_TYPES for e in sup):
            coverage = 10.0
        elif dep >= 12.0 and has_symptom:
            coverage = 6.0
        reliability = 5.0 * (sum(e.reliability for e in sup) / len(sup)) if sup else 0.0
        contra_ids, notes = find_contradictions(h, evidence, graph)
        contra_pen = min(CONTRADICTION_CAP, CONTRADICTION_WEIGHT * sum(by_id[i].reliability for i in contra_ids if i in by_id) / 0.85)
        gaps_l = find_gaps(h, evidence, graph, signal)
        gap_pen = min(GAP_CAP, GAP_WEIGHT * len(gaps_l))
        total = max(0.0, relevance + temporal + dep + corroboration + coverage + reliability - contra_pen - gap_pen)
        h.contradicting_ids, h.evidence_gaps, h.challenger_notes = contra_ids, gaps_l, [f"[validator] {n}" for n in notes]
        h.score_breakdown = {
            "relevance": round(relevance, 1), "temporal_precedence": round(temporal, 1),
            "dependency_consistency": round(dep, 1), "corroboration": round(corroboration, 1),
            "signal_coverage": round(coverage, 1), "source_reliability": round(reliability, 1),
            "contradiction_penalty": round(-contra_pen, 1), "missing_evidence_penalty": round(-gap_pen, 1),
        }
        if len(sup) < 2 and total > SINGLE_RECORD_CAP:
            total = SINGLE_RECORD_CAP  # one record can never carry a hypothesis
            h.challenger_notes.append(f"[validator] score capped at {SINGLE_RECORD_CAP}: only one supporting record")
        h.score = round(total, 1)
    return rank(hyps)


def rank(hyps: list[Hypothesis]) -> list[Hypothesis]:
    hyps.sort(key=lambda h: (-h.score, h.hypothesis_id))
    for i, h in enumerate(hyps, 1):
        h.rank = i
        if h.status not in ("rejected",):
            h.status = "leading" if i == 1 else "alternative" if h.score >= MIN_RANKABLE_SCORE else "candidate"
    assign_confidence(hyps)
    return hyps


def assign_confidence(hyps: list[Hypothesis]) -> None:
    """Confidence categories are derived from transparent rules, never from LLM text."""
    for i, h in enumerate(hyps):
        if h.score < MIN_RANKABLE_SCORE or len(h.supporting_ids) < 2:
            h.confidence = Confidence.WEAK
            continue
        margin = h.score - hyps[1].score if i == 0 and len(hyps) > 1 else (h.score if i == 0 else 0.0)
        strong = (i == 0 and h.score >= STRONG_SCORE and margin >= STRONG_MARGIN
                  and h.score_breakdown.get("corroboration", 0) >= 9
                  and h.score_breakdown.get("contradiction_penalty", 0) > -12
                  and h.score_breakdown.get("challenger_penalty", 0) > -20)
        h.confidence = Confidence.STRONGLY_SUPPORTED if strong else Confidence.POSSIBLE
