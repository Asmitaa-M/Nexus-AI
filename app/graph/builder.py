"""DependencyGraphBuilder: a NetworkX causal evidence graph built dynamically from collected evidence.

Edges are labelled `inferred=True` unless directly stated by an inventory/config record. Temporal
correlation edges are NEVER proof of causation; the UI and reports label them accordingly.
"""
from __future__ import annotations

import re
from datetime import timedelta

import networkx as nx

from app.investigation.timeline import CHANGE_TYPES, SYMPTOM_TYPES, norm_entity
from app.schemas.models import (Evidence, GraphEdge, GraphNode, GraphSnapshot, Hypothesis, Severity, SEVERITY_ORDER,
                                Signal, TimelineEvent)

CHANGE_LOOKBACK = timedelta(hours=6)


class CausalEvidenceGraph:
    def __init__(self) -> None:
        self.g: nx.MultiDiGraph = nx.MultiDiGraph()
        self.symptom_time: dict[str, object] = {}
        self.signal_service: str = ""

    # ---------------------------------------------------------------- build
    @classmethod
    def build(cls, signal: Signal, evidence: list[Evidence], timeline: list[TimelineEvent]) -> "CausalEvidenceGraph":
        cg = cls()
        g = cg.g
        cg.signal_service = norm_entity(signal.service)
        g.add_node("signal", type="signal", label=f"Signal: {signal.title}", attrs={"observed_at": signal.observed_at.isoformat()})

        def ensure(entity: str, kind: str = "service") -> str:
            n = norm_entity(entity)
            if n not in g:
                g.add_node(n, type=kind, label=n, attrs={})
            return n

        ensure(signal.service)
        g.add_edge("signal", cg.signal_service, relation="affects", inferred=False, evidence_ids=[], note="Signal reported on this service")

        # 1) declared dependencies (direct observations from inventory evidence)
        for ev in evidence:
            if ev.event_type != "resource_inventory":
                continue
            kind = str(ev.metadata.get("kind") or "resource")
            node = ensure(ev.entity, "service" if "service" in kind or kind in {"app", "pipeline", "job", "function"} else "resource")
            g.nodes[node]["attrs"].update({"kind": kind, "state": ev.metadata.get("state")})
            for dep in ev.metadata.get("depends_on", []) or []:
                d = ensure(dep, "resource")
                g.add_edge(node, d, relation="depends_on", inferred=False, evidence_ids=[ev.evidence_id],
                           note="Declared in resource inventory")

        # 2) entities seen in any evidence
        for ev in evidence:
            if ev.entity and ev.entity != "unknown":
                ensure(ev.entity)

        # 3) inferred dependencies: an error log of A that names another known node B
        known = [n for n, d in g.nodes(data=True) if d["type"] in ("service", "resource")]
        for ev in evidence:
            if ev.event_type != "error_log" or ev.injection_flagged:
                continue
            src = norm_entity(ev.entity)
            text = ev.content.lower()
            for other in known:
                if other != src and len(other) >= 4 and re.search(rf"(?<![\w-]){re.escape(other)}(?![\w-])", text):
                    if not g.has_edge(src, other) or not any(d["relation"] == "depends_on" for d in g[src][other].values()):
                        g.add_edge(src, other, relation="depends_on", inferred=True, evidence_ids=[ev.evidence_id],
                                   note="Inferred: error log of this component names the other component")

        # 4) evidence + event nodes
        timeline_ids = {t.evidence_id for t in timeline}
        for ev in evidence:
            keep = ev.evidence_id in timeline_ids or ev.event_type in {"metric_normal", "resource_inventory"}
            if not keep:
                continue
            g.add_node(ev.evidence_id, type="evidence", label=f"{ev.source_type}:{ev.event_type}",
                       attrs={"severity": ev.severity.value, "timestamp": ev.timestamp.isoformat() if ev.timestamp else None,
                              "reliability": ev.reliability})
            g.add_edge(ev.evidence_id, ensure(ev.entity), relation="observed_in", inferred=False, evidence_ids=[ev.evidence_id], note="")

        # 5) symptom onset per entity
        for ev in evidence:
            if ev.event_type in SYMPTOM_TYPES and ev.timestamp and SEVERITY_ORDER[ev.severity] >= SEVERITY_ORDER[Severity.HIGH] and not ev.injection_flagged:
                n = norm_entity(ev.entity)
                if n not in cg.symptom_time or ev.timestamp < cg.symptom_time[n]:  # type: ignore[operator]
                    cg.symptom_time[n] = ev.timestamp
        # 6) temporal correlation edges: change evidence -> entities whose symptoms began after it
        for ev in evidence:
            if ev.event_type not in CHANGE_TYPES or not ev.timestamp or ev.evidence_id not in g:
                continue
            for ent, t0 in cg.symptom_time.items():
                if timedelta(0) <= (t0 - ev.timestamp) <= CHANGE_LOOKBACK:  # type: ignore[operator]
                    related = cg.is_upstream_or_same(norm_entity(ev.entity), ent)
                    g.add_edge(ev.evidence_id, ent, relation="temporal_precedes", inferred=True,
                               evidence_ids=[ev.evidence_id],
                               note=("Change precedes symptoms on a dependent component (correlation, not proof of causation)"
                                     if related else "Change precedes symptoms but no dependency link is known (weak correlation)"))
        return cg

    # ---------------------------------------------------------------- queries
    def _dep_graph(self) -> nx.DiGraph:
        d = nx.DiGraph()
        for u, v, data in self.g.edges(data=True):
            if data["relation"] == "depends_on":
                d.add_edge(u, v)
        return d

    def dependencies_of(self, node: str) -> set[str]:
        d = self._dep_graph()
        return set(nx.descendants(d, node)) if node in d else set()

    def dependents_of(self, node: str) -> set[str]:
        d = self._dep_graph()
        return set(nx.ancestors(d, node)) if node in d else set()

    def is_upstream_or_same(self, a: str, b: str) -> bool:
        """True if failure of `a` can propagate to `b` (b == a, or b depends on a transitively)."""
        return a == b or a in self.dependencies_of(b)

    def propagation_paths(self, origin: str, target: str, cutoff: int = 6) -> list[list[str]]:
        d = self._dep_graph()
        if origin not in d or target not in d or origin == target:
            return []
        # failure travels from dependency -> dependent, i.e. against depends_on edges
        return [list(reversed(p)) for p in nx.all_simple_paths(d, target, origin, cutoff=cutoff)]

    def suspected_origin(self) -> str | None:
        """Earliest symptomatic component that has no earlier-symptomatic dependency. Returns None without symptoms."""
        if not self.symptom_time:
            return None
        cands = []
        for ent, t in self.symptom_time.items():
            upstream_symptomatic_earlier = [u for u in self.dependencies_of(ent)
                                            if u in self.symptom_time and self.symptom_time[u] <= t]  # type: ignore[operator]
            if not upstream_symptomatic_earlier:
                cands.append((t, -len(self.dependents_of(ent)), ent))
        return sorted(cands, key=lambda x: (x[0], x[1], x[2]))[0][2] if cands else None

    # ---------------------------------------------------------------- hypotheses
    def add_hypotheses(self, hypotheses: list[Hypothesis]) -> None:
        for h in hypotheses:
            self.g.add_node(h.hypothesis_id, type="hypothesis", label=f"{h.hypothesis_id}: {h.mechanism_id}",
                            attrs={"score": h.score, "rank": h.rank, "status": h.status})
            comp = norm_entity(h.component)
            if comp not in self.g:
                self.g.add_node(comp, type="service", label=comp, attrs={})
            self.g.add_edge(h.hypothesis_id, comp, relation="explains", inferred=True, evidence_ids=[], note="Hypothesised cause location")
            for eid in h.supporting_ids:
                if eid not in self.g:
                    continue
                self.g.add_edge(eid, h.hypothesis_id, relation="supports", inferred=True, evidence_ids=[eid], note="")
            for eid in h.contradicting_ids:
                if eid in self.g:
                    self.g.add_edge(eid, h.hypothesis_id, relation="contradicts", inferred=True, evidence_ids=[eid], note="")

    # ---------------------------------------------------------------- export
    def snapshot(self) -> GraphSnapshot:
        nodes = [GraphNode(id=n, type=d["type"], label=d.get("label", n), attrs=d.get("attrs", {})) for n, d in self.g.nodes(data=True)]
        edges = [GraphEdge(source=u, target=v, relation=d["relation"], inferred=d["inferred"],
                           evidence_ids=d["evidence_ids"], note=d.get("note", "")) for u, v, d in self.g.edges(data=True)]
        origin = self.suspected_origin()
        affected = sorted({e for e in self.symptom_time} | {self.signal_service})
        paths = self.propagation_paths(origin, self.signal_service) if origin else []
        return GraphSnapshot(nodes=nodes, edges=edges, suspected_origin=origin, affected_components=affected,
                             propagation_paths=paths)
