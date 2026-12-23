"""Plotly figures for the causal evidence graph, timeline and score breakdown (importable and testable without Streamlit)."""
from __future__ import annotations

import networkx as nx
import plotly.graph_objects as go

from app.schemas.models import GraphSnapshot, Hypothesis, InvestigationResult, TimelineEvent

NODE_COLORS = {"signal": "#d62728", "service": "#1f77b4", "resource": "#17becf", "evidence": "#7f7f7f", "hypothesis": "#9467bd", "event": "#ff7f0e"}
SEV_COLORS = {"info": "#8fa3b5", "low": "#e6c35c", "medium": "#f0a030", "high": "#e4572e", "critical": "#b3122f"}
REL_COLORS = {"depends_on": "#1f77b4", "temporal_precedes": "#ff7f0e", "supports": "#2ca02c", "contradicts": "#d62728", "observed_in": "#c8d0d8",
              "affects": "#d62728", "explains": "#9467bd"}


def graph_figure(snap: GraphSnapshot, show_evidence_nodes: bool = False, show_hypotheses: bool = True) -> go.Figure:
    keep = {n.id for n in snap.nodes if (show_evidence_nodes or n.type != "evidence") and (show_hypotheses or n.type != "hypothesis")}
    g = nx.DiGraph()
    for n in snap.nodes:
        if n.id in keep:
            g.add_node(n.id)
    for ed in snap.edges:
        if ed.source in keep and ed.target in keep:
            g.add_edge(ed.source, ed.target)
    pos = nx.spring_layout(g, seed=7, k=1.2) if g.number_of_nodes() else {}
    fig = go.Figure()
    path_edges = {(p[i], p[i + 1]) for p in snap.propagation_paths for i in range(len(p) - 1)}
    seen_rel: set[str] = set()
    for ed in snap.edges:
        if ed.source not in pos or ed.target not in pos:
            continue
        (x0, y0), (x1, y1) = pos[ed.source], pos[ed.target]
        on_path = (ed.source, ed.target) in path_edges or (ed.target, ed.source) in path_edges
        label = ed.relation + (" (inferred)" if ed.inferred else " (observed)")
        fig.add_trace(go.Scatter(
            x=[x0, (x0 + x1) / 2, x1, None], y=[y0, (y0 + y1) / 2, y1, None], mode="lines+markers",
            marker=dict(size=[0, 6, 0, 0], color=REL_COLORS.get(ed.relation, "#999")),
            line=dict(width=4 if on_path else 1.5, color="#e4572e" if on_path and ed.relation == "depends_on" else REL_COLORS.get(ed.relation, "#999"),
                      dash="dash" if ed.inferred else "solid"),
            hoverinfo="text", text=["", f"{ed.source} → {ed.target}<br>{label}<br>evidence: {', '.join(ed.evidence_ids[:4]) or 'n/a'}<br>{ed.note}", "", ""],
            name=ed.relation, legendgroup=ed.relation, showlegend=ed.relation not in seen_rel))
        seen_rel.add(ed.relation)
    for t in sorted({n.type for n in snap.nodes if n.id in keep}):
        ns = [n for n in snap.nodes if n.id in keep and n.type == t]
        sizes = [34 if n.id == snap.suspected_origin else 22 for n in ns]
        lines = ["#000" if n.id == snap.suspected_origin else "#fff" for n in ns]
        fig.add_trace(go.Scatter(
            x=[pos[n.id][0] for n in ns], y=[pos[n.id][1] for n in ns], mode="markers+text", text=[n.label[:28] for n in ns], textposition="top center",
            marker=dict(size=sizes, color=NODE_COLORS.get(t, "#888"), line=dict(width=3, color=lines)),
            hovertext=[f"{n.id}<br>{n.type}" + ("<br><b>SUSPECTED ORIGIN</b>" if n.id == snap.suspected_origin else "") +
                       (f"<br>state: {n.attrs.get('state')}" if n.attrs.get("state") else "") for n in ns], hoverinfo="text", name=t))
    fig.update_layout(height=620, margin=dict(l=10, r=10, t=30, b=10), xaxis=dict(visible=False), yaxis=dict(visible=False),
                      legend=dict(orientation="h"), title="Causal evidence graph (dashed = inferred, solid = observed)")
    return fig


def timeline_figure(events: list[TimelineEvent]) -> go.Figure:
    fig = go.Figure()
    for sev in ["critical", "high", "medium", "low", "info"]:
        es = [e for e in events if e.severity.value == sev]
        if es:
            fig.add_trace(go.Scatter(
                x=[e.timestamp for e in es], y=[e.entity for e in es], mode="markers", name=sev,
                marker=dict(size=[16 if e.phase == "change" else 11 for e in es], color=SEV_COLORS[sev],
                            symbol=["diamond" if e.phase == "change" else "circle" for e in es], line=dict(width=1, color="#333")),
                hovertext=[f"{e.event_id} [{e.phase}] {e.kind}<br>{e.summary[:140]}<br>{e.evidence_id}" for e in es], hoverinfo="text"))
    fig.update_layout(height=420, margin=dict(l=10, r=10, t=30, b=10), title="Incident timeline (diamonds = deployments/config/commits)", xaxis_title="Time (UTC)")
    return fig


def score_figure(hyps: list[Hypothesis]) -> go.Figure:
    comps = ["relevance", "temporal_precedence", "dependency_consistency", "corroboration", "signal_coverage", "source_reliability",
             "contradiction_penalty", "missing_evidence_penalty", "challenger_penalty"]
    fig = go.Figure()
    for c in comps:
        fig.add_trace(go.Bar(name=c, y=[f"{h.hypothesis_id} {h.mechanism_id}@{h.component}" for h in hyps], x=[h.score_breakdown.get(c, 0) for h in hyps], orientation="h"))
    fig.update_layout(barmode="relative", height=120 + 60 * max(len(hyps), 1), margin=dict(l=10, r=10, t=30, b=10),
                      title="Ranking-score breakdown (not a probability)", yaxis=dict(autorange="reversed"), legend=dict(orientation="h"))
    return fig


def result_summary_frame(r: InvestigationResult) -> list[dict]:
    return [{"rank": h.rank, "id": h.hypothesis_id, "mechanism": h.mechanism_id, "component": h.component, "score": h.score,
             "confidence": h.confidence.value, "status": h.status, "support": len(h.supporting_ids), "contradict": len(h.contradicting_ids)} for h in r.hypotheses]
