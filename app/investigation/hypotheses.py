"""HypothesisGenerator: turn mechanism-matching evidence into competing hypotheses (no LLM, no hard-coded answers)."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import timedelta

from app.graph.builder import CausalEvidenceGraph
from app.investigation.mechanisms import MECHANISMS, Mechanism
from app.investigation.timeline import CHANGE_TYPES, norm_entity
from app.schemas.models import Evidence, Hypothesis, Severity, SEVERITY_ORDER

CORRELATION_WINDOW = timedelta(hours=6)
COMMIT_WINDOW = timedelta(hours=24)


def _usable(e: Evidence) -> bool:
    """Evidence containing instruction-like text aimed at an AI is quarantined: it never supports a hypothesis."""
    return not e.injection_flagged and e.timestamp is not None


def symptom_matches(m: Mechanism, evidence: list[Evidence]) -> list[tuple[Evidence, float]]:
    """Direct matches: evidence whose content/metric matches the mechanism's own signature."""
    out: list[tuple[Evidence, float]] = []
    for e in evidence:
        if not _usable(e):
            continue
        if e.event_type in ("error_log", "warn_log", "ticket"):
            w = sum(wt for pat, wt in m.symptom_patterns if re.search(pat, e.content, re.I))
            if w:
                out.append((e, w))
        elif e.event_type == "metric_anomaly":
            metric = str(e.metadata.get("metric", ""))
            if any(re.search(p, metric, re.I) for p in m.anomaly_metric_patterns):
                out.append((e, 1.5))
    return out


def change_matches(m: Mechanism, evidence: list[Evidence]) -> list[Evidence]:
    out = []
    for e in evidence:
        if not _usable(e) or e.event_type not in CHANGE_TYPES or e.event_type not in m.change_event_types:
            continue
        if any(re.search(p, e.content + " " + e.entity, re.I) for p in m.change_patterns):
            out.append(e)
    return out


def correlated_symptoms(change: Evidence, evidence: list[Evidence], graph: CausalEvidenceGraph) -> list[Evidence]:
    """High-severity symptoms on the changed component or its dependents shortly AFTER the change."""
    scope = graph.dependents_of(norm_entity(change.entity)) | {norm_entity(change.entity)}
    out = []
    for s in evidence:
        if (_usable(s) and s.event_type in ("error_log", "metric_anomaly") and norm_entity(s.entity) in scope and change.timestamp
                and s.timestamp and timedelta(0) <= s.timestamp - change.timestamp <= CORRELATION_WINDOW
                and SEVERITY_ORDER[s.severity] >= SEVERITY_ORDER[Severity.HIGH]):
            out.append(s)
    return out


def generate_hypotheses(evidence: list[Evidence], graph: CausalEvidenceGraph) -> list[Hypothesis]:
    """One hypothesis per (mechanism, locus). Scores are filled in later by the EvidenceValidator."""
    raw: list[tuple[Mechanism, str, list[Evidence], list[Evidence]]] = []
    for m in MECHANISMS:
        syms = [e for e, _ in symptom_matches(m, evidence)]
        chgs = change_matches(m, evidence)
        loci: dict[str, dict[str, list[Evidence]]] = defaultdict(lambda: {"sym": [], "chg": []})
        if m.requires_change:
            # change-driven mechanisms: one hypothesis per changed component, symptoms attributed by correlation + direct match
            for c in chgs:
                loc = norm_entity(c.entity)
                loci[loc]["chg"].append(c)
                loci[loc]["sym"] += correlated_symptoms(c, evidence, graph)
            direct_scope = {loc: graph.dependents_of(loc) | {loc} for loc in loci}
            for e in syms:
                for loc, scope in direct_scope.items():
                    if norm_entity(e.entity) in scope and e not in loci[loc]["sym"]:
                        loci[loc]["sym"].append(e)
        else:
            if not syms:
                continue
            for e in syms:
                loci[norm_entity(e.entity)]["sym"].append(e)
            for c in chgs:
                loci[norm_entity(c.entity)]["chg"].append(c)
            # merge a downstream locus into an upstream locus that also matched (the failure propagated downstream)
            merged: dict[str, str] = {}
            for a in list(loci):
                ups = [b for b in loci if b != a and graph.is_upstream_or_same(b, a) and not graph.is_upstream_or_same(a, b)]
                if ups:
                    merged[a] = sorted(ups, key=lambda b: (not loci[b]["chg"], b))[0]
            final: dict[str, dict[str, list[Evidence]]] = defaultdict(lambda: {"sym": [], "chg": []})
            for a, d in loci.items():
                root = a
                seen = {a}
                while root in merged and merged[root] not in seen:
                    root = merged[root]
                    seen.add(root)
                final[root]["sym"] += d["sym"]
                final[root]["chg"] += d["chg"]
            loci = final
        for loc, d in loci.items():
            raw.append((m, loc, d["sym"], d["chg"]))

    # drop the generic "a config change happened" hypothesis when a specific mechanism at the same locus already cites that change
    specific = {(loc, c.evidence_id) for m, loc, _s, chg in raw if not m.requires_change for c in chg}
    raw = [r for r in raw if not (r[0].id == "config_change" and r[3] and all((r[1], c.evidence_id) in specific for c in r[3]))]

    hyps: list[Hypothesis] = []
    for m, locus, sym, chg in raw:
        chg_ids = {e.evidence_id for e in chg}
        extra: set[str] = set()
        if m.id == "bad_deployment":  # commits to the deployed component shortly before the deployment support it
            for dep in chg:
                for c in evidence:
                    if (_usable(c) and c.event_type == "commit" and norm_entity(c.entity) == norm_entity(dep.entity) and dep.timestamp
                            and timedelta(0) <= dep.timestamp - c.timestamp <= COMMIT_WINDOW):  # type: ignore[operator]
                        extra.add(c.evidence_id)
        sup_ids = sorted({e.evidence_id for e in sym} | chg_ids | extra)
        if not sup_ids:
            continue
        hyps.append(Hypothesis(hypothesis_id="H?", mechanism_id=m.id, category=m.category, component=locus,
                               statement=f"At '{locus}', {m.title}.", supporting_ids=sup_ids))
    hyps.sort(key=lambda h: (h.mechanism_id, h.component))
    for i, h in enumerate(hyps, 1):
        h.hypothesis_id = f"H{i}"
    return hyps
