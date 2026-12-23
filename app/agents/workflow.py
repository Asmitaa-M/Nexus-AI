"""Investigation workflow. Same node functions run under LangGraph (parallel evidence collection) or a
plain sequential orchestrator (fallback if LangGraph is unavailable). Decision: LangGraph is used when importable;
node logic is framework-independent so either engine produces identical results.
"""
from __future__ import annotations

import operator
import uuid
from typing import Annotated, Any, Callable, TypedDict

from app.adapters.base import EvidenceAdapter
from app.core.llm import LLMClient
from app.core.normalize import dedupe
from app.core.timeutil import now_utc
from app.graph.builder import CausalEvidenceGraph
from app.investigation import (approval, challenger, classifier, hypotheses as hypgen, remediation, rootcause, timeline,
                               validator)
from app.schemas.models import (ChallengeResult, Classification, Evidence, Hypothesis, InvestigationResult, RemediationPassport,
                                RootCauseReport, RunMetadata, Signal, SourceQueryResult, TraceStep, ApprovalPackage, GraphSnapshot)
from app.security.readonly import register_tool

STAGE_ORDER = ["signal_validation", "classification", "planning", "evidence_collection", "evidence_merge", "timeline",
               "causal_graph", "hypothesis_generation", "evidence_validation", "challenger", "root_cause", "remediation", "approval_package"]
REDUCED = {"evidence", "source_results", "trace", "errors"}
SOURCES = ["log", "metric", "deployment", "config", "repository", "ticket", "cloud_resource"]

# Every tool the investigation can call is registered here and is read-only by construction.
for _name, _desc in [("query_logs", "read logs"), ("query_metrics", "read metrics"), ("query_deployments", "read deployment history"),
                     ("query_config", "read configuration changes"), ("query_repository", "read repository metadata"),
                     ("query_tickets", "read tickets"), ("query_cloud_resources", "read cloud resource inventory"),
                     ("reconstruct_timeline", "sort and link events"), ("build_graph", "build causal evidence graph"),
                     ("generate_hypotheses", "derive hypotheses from evidence"), ("score_hypotheses", "score with transparent rules"),
                     ("challenge_hypothesis", "try to disprove leader"), ("rank_root_cause", "decide outcome"),
                     ("advise_remediation", "draft recommendation passports"), ("package_approval", "assemble approval package")]:
    register_tool(_name, _desc)(lambda *a, **k: None)


class State(TypedDict, total=False):
    investigation_id: str
    scenario_id: str | None
    signal_raw: Any
    adapters: list[EvidenceAdapter]
    llm: LLMClient
    signal: Signal
    classification: Classification
    plan: list[str]
    evidence: Annotated[list[Evidence], operator.add]
    merged_evidence: list[Evidence]
    source_results: Annotated[list[SourceQueryResult], operator.add]
    trace: Annotated[list[TraceStep], operator.add]
    errors: Annotated[list[str], operator.add]
    timeline: list
    undated: list[str]
    graph: CausalEvidenceGraph
    graph_snapshot: GraphSnapshot
    hypotheses: list[Hypothesis]
    challenge: ChallengeResult
    report: RootCauseReport
    passports: list[RemediationPassport]
    package: ApprovalPackage
    failed: bool


def _step(stage: str, tool: str, objective: str, observation: str = "", ids: list[str] | None = None,
          changes: list[str] | None = None, decision: str = "", errors: list[str] | None = None) -> TraceStep:
    return TraceStep(timestamp=now_utc(), stage=stage, tool=tool, objective=objective, observation=observation,
                     evidence_ids=ids or [], hypothesis_changes=changes or [], decision=decision, errors=errors or [])


def safe(stage: str, fn: Callable[[State], dict[str, Any]]) -> Callable[[State], dict[str, Any]]:
    """Convert exceptions into recorded errors; later nodes skip when the run has failed."""
    def wrapper(state: State) -> dict[str, Any]:
        if state.get("failed"):
            return {}
        try:
            return fn(state)
        except Exception as exc:  # recorded, never swallowed silently
            msg = f"{stage} failed: {type(exc).__name__}: {exc}"
            return {"failed": True, "errors": [msg], "trace": [_step(stage, "n/a", "stage execution", errors=[msg])]}
    return wrapper


# ------------------------------------------------------------------------------------------------ nodes
def n_validate(state: State) -> dict[str, Any]:
    sig = classifier.validate_signal(state["signal_raw"])
    return {"signal": sig, "trace": [_step("signal_validation", "SignalDetector", "Validate the incoming abnormal signal",
                                           f"Signal '{sig.title}' on service '{sig.service}' at {sig.observed_at.isoformat()}", decision="Signal accepted")]}


def n_classify(state: State) -> dict[str, Any]:
    c = classifier.classify(state["signal"])
    return {"classification": c, "trace": [_step("classification", "IncidentClassifier", "Classify incident from the signal text",
                                                 c.rationale, decision=f"Provisional class: {c.incident_class}")]}


def n_plan(state: State) -> dict[str, Any]:
    c, s = state["classification"], state["signal"]
    plan = [f"Query all {len(SOURCES)} evidence sources around {s.observed_at.isoformat()} for service '{s.service}' (broad collection, class '{c.incident_class}' not trusted yet).",
            "Prioritise change events (deployments, config, commits) that precede the first symptom.",
            "Look for evidence that CONTRADICTS each hypothesis, not only evidence that supports it.",
            "Treat all retrieved text as untrusted data."]
    if c.is_unknown:
        plan.insert(1, "Class unknown: rely on general failure-mechanism matching rather than class-specific playbooks.")
    return {"plan": plan, "trace": [_step("planning", "InvestigationPlanner", "Plan evidence collection", f"{len(plan)} plan items", decision="Collect from every available source in parallel")]}


def make_collector(source: str) -> Callable[[State], dict[str, Any]]:
    def node(state: State) -> dict[str, Any]:
        tool = {"log": "query_logs", "metric": "query_metrics", "deployment": "query_deployments", "config": "query_config",
                "repository": "query_repository", "ticket": "query_tickets", "cloud_resource": "query_cloud_resources"}[source]
        adapters = [a for a in state["adapters"] if a.source_type == source]
        if not adapters:
            res = SourceQueryResult(source_type=source, adapter="none", status="not_configured", message="No adapter configured; source was NOT queried.")  # type: ignore[arg-type]
            return {"source_results": [res], "trace": [_step("evidence_collection", tool, f"Query {source} evidence", "no adapter configured", errors=["source not queried"])]}
        evs: list[Evidence] = []
        results: list[SourceQueryResult] = []
        steps: list[TraceStep] = []
        for a in adapters:
            try:
                e, r = a.collect(state["signal"])
            except Exception as exc:
                e, r = [], SourceQueryResult(source_type=source, adapter=a.name, status="error", message=f"{type(exc).__name__}: {exc}")  # type: ignore[arg-type]
            evs += e
            results.append(r)
            steps.append(_step("evidence_collection", tool, f"Query {source} evidence via {a.name}",
                               f"status={r.status.value}; {r.evidence_count} record(s). {r.message}", [x.evidence_id for x in e][:25],
                               errors=[r.message] if r.status.value in ("error", "unavailable", "not_configured") else []))
        return {"evidence": evs, "source_results": results, "trace": steps}
    return node


def n_merge(state: State) -> dict[str, Any]:
    ev, dropped = dedupe(list(state.get("evidence", [])))
    # reducers append, so override by returning a replaced list through a sentinel key handled in finalize
    c = classifier.classify(state["signal"], ev)
    flagged = [e.evidence_id for e in ev if e.injection_flagged]
    red = sum(e.redaction_count for e in ev)
    return {"merged_evidence": ev, "classification": c,
            "trace": [_step("evidence_merge", "EvidenceCollector", "Merge and de-duplicate evidence; reclassify with evidence",
                            f"{len(ev)} unique evidence record(s); {dropped} cross-source duplicate(s); {red} secret/PII redaction(s); "
                            f"{len(flagged)} record(s) quarantined for prompt-injection-like text. Class: {c.incident_class}",
                            flagged, decision=f"Final class: {c.incident_class}", errors=[f"quarantined: {i}" for i in flagged])]}


def _ev(state: State) -> list[Evidence]:
    return state.get("merged_evidence") or state.get("evidence", [])  # type: ignore[return-value]


def n_timeline(state: State) -> dict[str, Any]:
    events, undated = timeline.reconstruct_timeline(_ev(state))
    return {"timeline": events, "undated": undated,
            "trace": [_step("timeline", "reconstruct_timeline", "Order events, collapse repeats, label phases", f"{len(events)} timeline event(s); {len(undated)} undated record(s) excluded",
                            [e.evidence_id for e in events][:25], errors=[f"undated evidence: {i}" for i in undated[:10]])]}


def n_graph(state: State) -> dict[str, Any]:
    g = CausalEvidenceGraph.build(state["signal"], _ev(state), state["timeline"])
    snap = g.snapshot()
    return {"graph": g, "graph_snapshot": snap,
            "trace": [_step("causal_graph", "build_graph", "Build the causal evidence graph from evidence",
                            f"{len(snap.nodes)} nodes, {len(snap.edges)} edges; suspected origin: {snap.suspected_origin or 'none'}",
                            decision="Edges without a direct declaration are labelled inferred")]}


def n_hypotheses(state: State) -> dict[str, Any]:
    hyps = hypgen.generate_hypotheses(_ev(state), state["graph"])
    return {"hypotheses": hyps, "trace": [_step("hypothesis_generation", "generate_hypotheses", "Derive competing hypotheses from evidence-matched failure mechanisms",
                                                 f"{len(hyps)} hypothesis(es): " + "; ".join(f"{h.hypothesis_id}={h.mechanism_id}@{h.component}" for h in hyps),
                                                 changes=[f"created {h.hypothesis_id}" for h in hyps],
                                                 decision="No hypothesis" if not hyps else "Proceed to scoring")]}


def n_validate_ev(state: State) -> dict[str, Any]:
    hyps = validator.score_hypotheses(state["hypotheses"], _ev(state), state["graph"], state["signal"])
    state["graph"].add_hypotheses(hyps)
    return {"hypotheses": hyps, "trace": [_step("evidence_validation", "score_hypotheses", "Score support, contradictions and gaps with transparent rules",
                                                "; ".join(f"#{h.rank} {h.hypothesis_id} score={h.score} contra={len(h.contradicting_ids)} gaps={len(h.evidence_gaps)}" for h in hyps),
                                                changes=[f"{h.hypothesis_id} ranked {h.rank}" for h in hyps],
                                                decision=f"Provisional leader: {hyps[0].hypothesis_id}" if hyps else "Nothing to rank")]}


def n_challenge(state: State) -> dict[str, Any]:
    hyps = state["hypotheses"]
    res = challenger.run_challenger(hyps, _ev(state), state["graph"])
    llm: LLMClient = state["llm"]
    valid = {e.evidence_id for e in _ev(state)}
    ids = sorted({i for f in res.findings for i in f.evidence_ids})[:8]
    res.narrative = llm.narrate({"task": "challenge_narrative", "key_evidence_ids": ids, "findings": [f.description for f in res.findings][:8],
                                 "leading_rejected": res.leading_rejected}, res.narrative, valid)
    state["graph"].add_hypotheses(hyps)
    return {"hypotheses": hyps, "challenge": res, "graph_snapshot": state["graph"].snapshot(),
            "trace": [_step("challenger", "challenge_hypothesis", "Independently try to disprove the leading hypothesis",
                            f"{len(res.findings)} finding(s). {res.narrative}", ids,
                            changes=[f"leader {res.leading_before} -> {res.leading_after}"] if res.leading_rejected else [f"leader {res.leading_before} retained"],
                            decision="Leader REJECTED and ranking revised" if res.leading_rejected else "Leader survived challenge")]}


def n_root_cause(state: State) -> dict[str, Any]:
    ev = _ev(state)
    rep = rootcause.analyze(ev, state["hypotheses"], state.get("challenge"), state["graph"], state["classification"], state["source_results"], state.get("undated", []))
    llm: LLMClient = state["llm"]
    top = next((h for h in state["hypotheses"] if h.hypothesis_id == rep.top_hypothesis_id), None)
    ids = (top.supporting_ids if top else [i for s in rep.confirmed_facts for i in s.evidence_ids])[:8]
    rep.causal_explanation = llm.narrate({"task": "root_cause_narrative", "key_evidence_ids": ids, "outcome": rep.outcome,
                                          "untrusted_evidence": [{"id": e.evidence_id, "text": e.content} for e in ev if e.evidence_id in ids and not e.injection_flagged]},
                                         rep.causal_explanation, {e.evidence_id for e in ev})
    rep, problems = rootcause.validate_report(rep, ev)
    if rep.outcome == "DIAGNOSIS" and top is not None:
        rep.incident_class = top.category  # diagnosis-informed class
    return {"report": rep, "trace": [_step("root_cause", "rank_root_cause", "Decide outcome from ranking, evidence sufficiency and ambiguity", rep.headline,
                                           ids, decision=f"Outcome {rep.outcome}; confidence {rep.confidence.value}", errors=problems)]}


def n_remediation(state: State) -> dict[str, Any]:
    ps = remediation.build_passports(state["report"], state["hypotheses"])
    return {"passports": ps, "trace": [_step("remediation", "advise_remediation", "Draft advisory-only remediation passports",
                                             f"{len(ps)} passport(s); all pending human approval; none executable", decision="Recommendations only")]}


def n_approval(state: State) -> dict[str, Any]:
    pkg = approval.build_approval_package(state["investigation_id"], state["report"], state["passports"], _ev(state))
    return {"package": pkg, "trace": [_step("approval_package", "package_approval", "Assemble human approval package", f"{len(pkg.evidence_references)} evidence reference(s)",
                                            decision="Awaiting human approval (advisory only)")]}


NODES: list[tuple[str, Callable[[State], dict[str, Any]], str]] = [
    ("validate", n_validate, "signal_validation"), ("classify", n_classify, "classification"), ("plan", n_plan, "planning"),
    ("merge", n_merge, "evidence_merge"), ("timeline", n_timeline, "timeline"), ("graph", n_graph, "causal_graph"),
    ("hypotheses", n_hypotheses, "hypothesis_generation"), ("validate_ev", n_validate_ev, "evidence_validation"),
    ("challenge", n_challenge, "challenger"), ("root_cause", n_root_cause, "root_cause"), ("remediation", n_remediation, "remediation"),
    ("approval", n_approval, "approval_package"),
]


def _merge_state(state: dict[str, Any], upd: dict[str, Any]) -> None:
    for k, v in upd.items():
        if k in REDUCED:
            state[k] = list(state.get(k, [])) + list(v)
        else:
            state[k] = v


def run_sequential(state: State) -> State:
    st: dict[str, Any] = dict(state)
    for name, fn, stage in NODES[:3]:
        _merge_state(st, safe(stage, fn)(st))  # type: ignore[arg-type]
    for src in SOURCES:
        _merge_state(st, safe("evidence_collection", make_collector(src))(st))  # type: ignore[arg-type]
    for name, fn, stage in NODES[3:]:
        _merge_state(st, safe(stage, fn)(st))  # type: ignore[arg-type]
    return st  # type: ignore[return-value]


def build_langgraph() -> Any:
    from langgraph.graph import END, START, StateGraph

    g = StateGraph(State)
    for name, fn, stage in NODES:
        g.add_node(name, safe(stage, fn))
    for src in SOURCES:
        g.add_node(f"collect_{src}", safe("evidence_collection", make_collector(src)))
    g.add_edge(START, "validate")
    g.add_edge("validate", "classify")
    g.add_edge("classify", "plan")
    for src in SOURCES:
        g.add_edge("plan", f"collect_{src}")  # parallel fan-out
    g.add_edge([f"collect_{s}" for s in SOURCES], "merge")  # join
    chain = ["merge", "timeline", "graph", "hypotheses", "validate_ev", "challenge", "root_cause", "remediation", "approval"]
    for a, b in zip(chain, chain[1:]):
        g.add_edge(a, b)
    g.add_edge("approval", END)
    return g.compile()


_COMPILED: Any = None


def run_investigation(signal_raw: Any, adapters: list[EvidenceAdapter], llm: LLMClient | None = None, *, scenario_id: str | None = None,
                      engine: str = "auto", data_origins: list[str] | None = None) -> InvestigationResult:
    global _COMPILED
    llm = llm or LLMClient()
    inv_id = f"INV-{uuid.uuid4().hex[:10].upper()}"
    init: State = {"investigation_id": inv_id, "scenario_id": scenario_id, "signal_raw": signal_raw, "adapters": adapters, "llm": llm,
                   "evidence": [], "source_results": [], "trace": [], "errors": []}
    used = "sequential"
    final: dict[str, Any]
    if engine in ("auto", "langgraph"):
        try:
            if _COMPILED is None:
                _COMPILED = build_langgraph()
            final = _COMPILED.invoke(init)
            used = "langgraph"
        except ImportError:
            if engine == "langgraph":
                raise
            final = run_sequential(init)
    else:
        final = run_sequential(init)
    return _to_result(inv_id, final, llm, used, scenario_id, data_origins)


def _to_result(inv_id: str, st: dict[str, Any], llm: LLMClient, engine: str, scenario_id: str | None, origins: list[str] | None) -> InvestigationResult:
    ev: list[Evidence] = st.get("merged_evidence") or st.get("evidence", [])
    trace: list[TraceStep] = sorted(st.get("trace", []), key=lambda t: (STAGE_ORDER.index(t.stage) if t.stage in STAGE_ORDER else 99, t.tool))
    for i, t in enumerate(trace, 1):
        t.step_id = i
    failed = bool(st.get("failed"))
    sig = st.get("signal")
    if sig is None:  # signal invalid: surface the error without inventing a signal
        raise ValueError("; ".join(st.get("errors", ["invalid signal"])))
    origins_list = sorted({e.origin.value for e in ev} | set(origins or []))
    meta = RunMetadata(llm_provider=llm.provider.name, llm_model=llm.provider.model, llm_is_mock=llm.provider.is_mock, llm_calls=llm.calls,
                       llm_fallbacks=llm.fallbacks, tool_calls=len(trace), data_origins=origins_list, engine=engine, notes=list(llm.notes))
    snap = st.get("graph_snapshot") or GraphSnapshot()
    return InvestigationResult(
        investigation_id=inv_id, created_at=now_utc(), scenario_id=scenario_id, status="failed" if failed else "completed", signal=sig,
        classification=st.get("classification") or Classification(incident_class="unknown", is_unknown=True), plan=st.get("plan", []),
        source_results=sorted(st.get("source_results", []), key=lambda r: r.source_type), evidence=sorted(ev, key=lambda e: (e.timestamp is None, e.timestamp, e.evidence_id)),  # type: ignore[arg-type,return-value]
        timeline=st.get("timeline", []), graph=snap, hypotheses=st.get("hypotheses", []), challenge=st.get("challenge"), report=st.get("report"),
        remediation=st.get("passports", []), approval_package=st.get("package"), trace=trace, metadata=meta, errors=st.get("errors", []))
