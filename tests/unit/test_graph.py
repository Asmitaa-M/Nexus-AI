from app.graph.builder import CausalEvidenceGraph
from app.investigation.timeline import reconstruct_timeline
from app.schemas.models import Signal
from tests.helpers import ev

SIG = Signal(title="t", service="web", observed_at="2026-01-10T10:10:00Z")


def inv(name, deps, kind="service"):
    return ev(source_type="cloud_resource", entity=name, event_type="resource_inventory", severity="info", ts="2026-01-10T00:00:00Z",
              content=f"Resource {name}", metadata={"kind": kind, "depends_on": deps, "state": "healthy"})


def build(extra=()):
    evs = [inv("web", ["api"]), inv("api", ["db", "cache"]), inv("db", [], "cloud_sql"), inv("cache", [], "memorystore"), *extra]
    tl, _ = reconstruct_timeline(evs)
    return CausalEvidenceGraph.build(SIG, evs, tl)


def test_dependency_traversal_both_directions():
    g = build()
    assert g.dependencies_of("web") == {"api", "db", "cache"}
    assert g.dependents_of("db") == {"api", "web"}
    assert g.is_upstream_or_same("db", "web") and not g.is_upstream_or_same("web", "db") and g.is_upstream_or_same("web", "web")


def test_declared_edges_are_observed_with_evidence_ids():
    g = build()
    deps = [d for u, v, d in g.g.edges(data=True) if d["relation"] == "depends_on"]
    assert deps and all(not d["inferred"] and d["evidence_ids"] for d in deps)


def test_inferred_edge_from_error_log_naming_another_component():
    g = build([ev(entity="web", content="call to cache failed hard")])
    # web -> cache already reachable only via api, but a direct inferred edge must be labelled inferred
    inferred = [(u, v) for u, v, d in g.g.edges(data=True) if d["relation"] == "depends_on" and d["inferred"]]
    assert ("web", "cache") in inferred


def test_suspected_origin_is_earliest_upstream_symptom_and_propagation_path():
    g = build([ev(entity="db", ts="2026-01-10T10:00:00Z", content="disk full"), ev(entity="web", ts="2026-01-10T10:05:00Z", content="500s"),
               ev(entity="api", ts="2026-01-10T10:03:00Z", content="upstream failure")])
    snap = g.snapshot()
    assert snap.suspected_origin == "db"
    assert ["db", "api", "web"] in snap.propagation_paths
    assert {"db", "api", "web"} <= set(snap.affected_components)


def test_no_symptoms_means_no_origin_not_a_guess():
    assert build().suspected_origin() is None


def test_temporal_edge_is_labelled_inferred_correlation():
    dep = ev(source_type="deployment", event_type="deployment", entity="api", ts="2026-01-10T09:50:00Z", severity="info", content="deploy api")
    g = build([dep, ev(entity="web", ts="2026-01-10T10:00:00Z", content="500s")])
    edges = [d for u, v, d in g.g.edges(data=True) if d["relation"] == "temporal_precedes"]
    assert edges and all(d["inferred"] and "not proof" in d["note"] for d in edges)


def test_every_evidence_node_exists_in_evidence_set():
    evs = [ev(entity="web", content="500s"), inv("web", ["api"])]
    tl, _ = reconstruct_timeline(evs)
    snap = CausalEvidenceGraph.build(SIG, evs, tl).snapshot()
    valid = {e.evidence_id for e in evs}
    assert {n.id for n in snap.nodes if n.type == "evidence"} <= valid
    assert all(i in valid for e in snap.edges for i in e.evidence_ids)
