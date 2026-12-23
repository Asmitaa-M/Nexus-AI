"""NEXUS AI dashboard.  Run:  streamlit run frontend/streamlit_app.py
Every control is wired to the real backend service (app.core.service). Approval buttons only record a label."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from app.core.service import NexusService  # noqa: E402
from app.core.timeutil import iso  # noqa: E402
from app.graph.viz import graph_figure, result_summary_frame, score_figure, timeline_figure  # noqa: E402

st.set_page_config(page_title="NEXUS AI", page_icon="🛰️", layout="wide")
st.markdown("""<style>
.block-container{padding-top:1.2rem}.nx-banner{background:#fff4d6;border:1px solid #e6c35c;padding:.5rem .8rem;border-radius:6px;color:#4a3b00;margin-bottom:.6rem}
.nx-mock{background:#e8f0fe;border:1px solid #9bb7ef;padding:.4rem .8rem;border-radius:6px;color:#1a3a7a;margin-bottom:.6rem}
.nx-bad{background:#fde8e8;border:1px solid #e19a9a;padding:.6rem .9rem;border-radius:6px;color:#5c1a1a}
.nx-good{background:#e6f4ea;border:1px solid #86c797;padding:.6rem .9rem;border-radius:6px;color:#14391f}</style>""", unsafe_allow_html=True)

PAGES = ["Overview", "Incident Input", "Investigation Progress", "Incident Timeline", "Causal Evidence Graph", "Hypothesis Tournament",
         "Adversarial Challenger", "Root Cause Report", "Remediation Passport", "Human Approval Package", "Export"]


@st.cache_resource
def get_service() -> NexusService:
    return NexusService()


svc = get_service()
status = svc.system_status()

with st.sidebar:
    st.title("🛰️ NEXUS AI")
    st.caption("Incident reconstruction, causal diagnosis & advisory remediation")
    page = st.radio("Navigate", PAGES, key="page")
    st.divider()
    st.markdown(f"**Mode:** {status['mode_banner']}")
    for n in status["notes"]:
        st.warning(n)
    st.markdown("**Safety:** advisory only. Read-only adapters. No remediation can execute.")
    history = svc.list()
    ids = [h["id"] for h in history]
    if ids:
        cur = st.session_state.get("inv_id")
        sel = st.selectbox("Active investigation", ids, index=ids.index(cur) if cur in ids else 0,
                           format_func=lambda i: f"{i} · {next(h['title'] for h in history if h['id'] == i)[:34]}")
        st.session_state["inv_id"] = sel

if status["llm_is_mock"]:
    st.markdown("<div class='nx-mock'><b>Mock mode:</b> narrative text is produced by the deterministic MOCK provider and data is simulated/local. "
                "No real LLM or GCP service is being used.</div>", unsafe_allow_html=True)
st.markdown("<div class='nx-banner'><b>ADVISORY ONLY.</b> NEXUS AI never executes remediation. Approval changes a local record and nothing else.</div>", unsafe_allow_html=True)

inv = svc.get(st.session_state["inv_id"]) if st.session_state.get("inv_id") else None


def need_investigation() -> bool:
    if inv is None:
        st.info("No investigation selected yet. Go to **Incident Input** and start one.")
        return True
    return False


def ev_lookup() -> dict:
    return {e.evidence_id: e for e in inv.evidence} if inv else {}


def show_evidence(ids: list[str], label: str = "Evidence") -> None:
    lk = ev_lookup()
    rows = [{"evidence_id": i, "time": iso(lk[i].timestamp), "source": lk[i].source_type, "entity": lk[i].entity, "type": lk[i].event_type,
             "reliability": lk[i].reliability, "content": lk[i].content[:240]} for i in ids if i in lk]
    if rows:
        st.caption(label)
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)


# ------------------------------------------------------------------------------------------------ pages
if page == "Overview":
    st.header("Overview")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Investigations", len(history))
    c2.metric("Diagnoses", sum(1 for h in history if h["outcome"] == "DIAGNOSIS"))
    c3.metric("Insufficient evidence", sum(1 for h in history if h["outcome"] == "INSUFFICIENT_EVIDENCE"))
    c4.metric("Failed runs", sum(1 for h in history if h["status"] == "failed"))
    st.subheader("System status")
    st.json({k: status[k] for k in ("llm_provider", "llm_model", "llm_is_mock", "data_mode", "gcp_configured", "advisory_only")})
    st.subheader("Recent investigations")
    if history:
        st.dataframe(pd.DataFrame(history).rename(columns={"id": "investigation"}), width="stretch", hide_index=True)
    else:
        st.info("Nothing yet. Open **Incident Input** and run a sample scenario.")

elif page == "Incident Input":
    st.header("Incident Input")
    tab1, tab2 = st.tabs(["Sample scenario", "Custom signal + evidence upload"])
    with tab1:
        scs = svc.scenarios()
        pick = st.selectbox("Scenario", [s["scenario_id"] for s in scs], format_func=lambda i: f"{i} — {next(s['title'] for s in scs if s['scenario_id'] == i)}")
        st.caption(next(s["description"] for s in scs if s["scenario_id"] == pick))
        if st.button("Start investigation", type="primary", key="go_scn"):
            with st.spinner("Running the investigation workflow..."):
                res = svc.investigate_scenario(pick)
            st.session_state["inv_id"] = res.investigation_id
            st.success(f"Investigation {res.investigation_id} finished: {res.report.outcome if res.report else res.status}. Open the other pages from the sidebar.")
    with tab2:
        with st.form("custom"):
            title = st.text_input("Signal title", "checkout-api error rate spike")
            service = st.text_input("Affected service", "checkout-api")
            desc = st.text_area("Description", "")
            when = st.text_input("Observed at (ISO-8601, UTC)", "2026-03-12T15:21:00Z")
            files = st.file_uploader("Evidence files (logs.jsonl, metrics.csv, deployments.json, config_changes.json, repository.json, tickets.json, cloud_resources.json)",
                                     accept_multiple_files=True)
            submit = st.form_submit_button("Start investigation")
        if submit:
            try:
                texts = {f.name: f.getvalue().decode("utf-8", errors="replace") for f in files}
                with st.spinner("Running the investigation workflow..."):
                    res = svc.investigate_upload({"title": title, "service": service, "description": desc, "observed_at": when}, texts or None)
                st.session_state["inv_id"] = res.investigation_id
                st.success(f"Investigation {res.investigation_id}: {res.report.outcome if res.report else res.status}")
            except ValueError as exc:
                st.error(str(exc))

elif page == "Investigation Progress":
    st.header("Investigation Progress")
    if not need_investigation():
        c1, c2, c3 = st.columns(3)
        c1.metric("Status", inv.status)
        c2.metric("Evidence records", len(inv.evidence))
        c3.metric("Engine", inv.metadata.engine)
        st.subheader("Workflow stages")
        st.dataframe(pd.DataFrame([{"step": s.step_id, "stage": s.stage, "tool": s.tool, "objective": s.objective, "observation": s.observation[:200],
                                    "decision": s.decision, "errors": "; ".join(s.errors)[:160]} for s in inv.trace]), width="stretch", hide_index=True)
        st.subheader("Evidence sources queried")
        st.dataframe(pd.DataFrame([{"source": q.source_type, "adapter": q.adapter, "status": q.status.value, "records": q.evidence_count,
                                    "origin": q.origin.value, "message": q.message} for q in inv.source_results]), width="stretch", hide_index=True)
        bad = [q for q in inv.source_results if q.status.value in ("error", "unavailable", "not_configured")]
        if bad:
            st.warning("Collection problems: " + "; ".join(f"{q.source_type}={q.status.value}" for q in bad))
        for e in inv.errors:
            st.error(e)
        st.caption(f"Model calls: {inv.metadata.llm_calls} (fallbacks {inv.metadata.llm_fallbacks}) · tool calls (trace steps): {inv.metadata.tool_calls} · LLM: "
                   f"{'MOCK' if inv.metadata.llm_is_mock else inv.metadata.llm_model}")

elif page == "Incident Timeline":
    st.header("Incident Timeline")
    if not need_investigation():
        if inv.timeline:
            st.plotly_chart(timeline_figure(inv.timeline), width="stretch")
            st.dataframe(pd.DataFrame([{"id": t.event_id, "time (UTC)": iso(t.timestamp), "entity": t.entity, "phase": t.phase, "severity": t.severity.value,
                                        "event": t.summary, "evidence": t.evidence_id} for t in inv.timeline]), width="stretch", hide_index=True)
            pick = st.selectbox("Inspect evidence for a timeline event", [t.evidence_id for t in inv.timeline])
            show_evidence([pick])
        else:
            st.info("No dated events were found.")

elif page == "Causal Evidence Graph":
    st.header("Causal Evidence Graph")
    if not need_investigation():
        g = inv.graph
        c1, c2 = st.columns([1, 3])
        with c1:
            ev_nodes = st.checkbox("Show evidence nodes", False)
            hyp_nodes = st.checkbox("Show hypothesis nodes", True)
            st.markdown(f"**Suspected origin:** `{g.suspected_origin or 'undetermined'}`")
            st.markdown("**Affected components:** " + (", ".join(f"`{a}`" for a in g.affected_components) or "none"))
            st.markdown("**Propagation paths:**")
            for p in g.propagation_paths:
                st.code(" → ".join(p))
            st.caption("Temporal edges show correlation, not proven causation. Dashed edges are inferred.")
        with c2:
            st.plotly_chart(graph_figure(g, ev_nodes, hyp_nodes), width="stretch")
        st.subheader("Edges and the evidence behind them")
        edf = pd.DataFrame([{"from": e.source, "to": e.target, "relation": e.relation, "basis": "inferred" if e.inferred else "observed",
                             "evidence": ", ".join(e.evidence_ids[:3]), "note": e.note} for e in g.edges if e.relation != "observed_in"])
        st.dataframe(edf, width="stretch", hide_index=True)
        eid = st.selectbox("Open an evidence record", sorted({i for e in g.edges for i in e.evidence_ids}) or ["-"])
        if eid != "-":
            show_evidence([eid])

elif page == "Hypothesis Tournament":
    st.header("Hypothesis Tournament")
    if not need_investigation():
        if not inv.hypotheses:
            st.info("No evidence matched any failure mechanism, so no hypotheses were generated.")
        else:
            st.plotly_chart(score_figure(inv.hypotheses), width="stretch")
            st.dataframe(pd.DataFrame(result_summary_frame(inv)), width="stretch", hide_index=True)
            st.caption("Scores rank hypotheses; they are NOT calibrated probabilities.")
            for h in inv.hypotheses:
                with st.expander(f"#{h.rank} {h.hypothesis_id} — {h.mechanism_id} @ {h.component} — score {h.score} — {h.confidence.value} ({h.status})"):
                    st.write(h.statement)
                    st.json(h.score_breakdown)
                    show_evidence(h.supporting_ids[:12], f"Supporting evidence ({len(h.supporting_ids)} total, first 12 shown)")
                    show_evidence(h.contradicting_ids, "Contradicting evidence")
                    if h.evidence_gaps:
                        st.markdown("**Evidence gaps**")
                        for g_ in h.evidence_gaps:
                            st.write("• " + g_)
                    for n in h.challenger_notes:
                        st.caption(n)

elif page == "Adversarial Challenger":
    st.header("Adversarial Challenger")
    if not need_investigation():
        c = inv.challenge
        if not c:
            st.info("The challenger did not run.")
        else:
            st.markdown(f"<div class='{'nx-bad' if c.leading_rejected else 'nx-good'}'><b>{c.narrative}</b></div>", unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            c1.metric("Leading hypothesis before", c.leading_before or "-")
            c2.metric("Leading hypothesis after", c.leading_after or "-")
            st.subheader("Attempts to disprove the leader")
            if c.findings:
                st.dataframe(pd.DataFrame([{"hypothesis": f.hypothesis_id, "check": f.check, "penalty": f.penalty, "finding": f.description,
                                            "evidence": ", ".join(f.evidence_ids[:4])} for f in c.findings]), width="stretch", hide_index=True)
            else:
                st.success("No disproving findings were discovered.")
            st.subheader("Missing evidence")
            for m_ in c.missing_evidence or ["None identified"]:
                st.write("• " + m_)
            st.subheader("Alternative explanations")
            for a_ in c.alternatives or ["None above the minimum score"]:
                st.write("• " + a_)

elif page == "Root Cause Report":
    st.header("Root Cause Report")
    if not need_investigation() and inv.report:
        r = inv.report
        st.markdown(f"<div class='{'nx-good' if r.outcome == 'DIAGNOSIS' else 'nx-bad'}'><b>{r.headline}</b></div>", unsafe_allow_html=True)
        st.write(f"**Incident class:** {r.incident_class} · **Confidence category:** {r.confidence.value}")
        st.write(r.causal_explanation)
        for title, items in [("Confirmed facts (directly observed)", r.confirmed_facts), ("Strongly supported", r.strongly_supported), ("Possible", r.possible)]:
            st.subheader(title)
            for s in items or []:
                st.write(f"• {s.text}  `{', '.join(s.evidence_ids[:5])}`")
            if not items:
                st.caption("None")
        st.subheader("Unknowns")
        for u in r.unknowns or ["None recorded"]:
            st.write("• " + u)
        st.subheader("Evidence gaps")
        for g_ in r.evidence_gaps or ["None recorded"]:
            st.write("• " + g_)
        st.caption(r.score_note)

elif page == "Remediation Passport":
    st.header("Remediation Passport")
    if not need_investigation():
        for p in inv.remediation:
            with st.expander(f"{p.passport_id} · risk {p.risk_level} · {p.approval_status} — {p.action[:110]}", expanded=True):
                st.write(f"**Action (recommendation only):** {p.action}")
                st.write(f"**Root cause addressed:** {p.root_cause}")
                st.write(f"**Why:** {p.rationale}")
                st.write(f"**Expected impact:** {p.expected_impact}")
                a, b = st.columns(2)
                with a:
                    st.markdown("**Potential side effects**"); [st.write("• " + x) for x in p.potential_side_effects]
                    st.markdown("**Required permissions**"); [st.write("• " + x) for x in p.required_permissions]
                    st.markdown("**Preconditions**"); [st.write("• " + x) for x in p.preconditions]
                with b:
                    st.markdown("**Validation steps**"); [st.write("• " + x) for x in p.validation_steps]
                    st.markdown("**Rollback plan**"); [st.write("• " + x) for x in p.rollback_plan]
                show_evidence(p.supporting_evidence_ids[:10], "Supporting evidence")

elif page == "Human Approval Package":
    st.header("Human Approval Package")
    if not need_investigation() and inv.approval_package:
        pk = inv.approval_package
        st.info(pk.notice)
        st.write(f"**Overall approval status:** `{pk.approval_status}`")
        st.write(pk.diagnosis_summary)
        st.write(f"**Evidence references ({len(pk.evidence_references)}):** " + ", ".join(pk.evidence_references[:15]) + (" ..." if len(pk.evidence_references) > 15 else ""))
        actor = st.text_input("Your name (recorded in the audit trail)", key="actor")
        note = st.text_input("Decision note", key="note")
        for p in pk.remediation:
            c1, c2, c3 = st.columns([5, 1, 1])
            c1.write(f"**{p.passport_id}** — {p.action[:140]} — status: `{p.approval_status}`")
            if c2.button("Approve", key=f"ap_{p.passport_id}"):
                try:
                    svc.decide(inv.investigation_id, p.passport_id, "approved", actor, note); st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
            if c3.button("Reject", key=f"rj_{p.passport_id}"):
                try:
                    svc.decide(inv.investigation_id, p.passport_id, "rejected", actor, note); st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
        st.caption("Approve/Reject updates a local record only. NEXUS AI has no ability to apply the change.")
        st.subheader("Audit history")
        st.dataframe(pd.DataFrame([{"time": iso(a.timestamp), "actor": a.actor, "action": a.action, "detail": a.detail} for a in svc.audit(inv.investigation_id)]),
                     width="stretch", hide_index=True)

elif page == "Export":
    st.header("Export")
    if not need_investigation():
        j = json.dumps(svc.export_json(inv.investigation_id), indent=2, default=str)
        h = svc.export_html(inv.investigation_id)
        r = inv.report
        summary = f"NEXUS AI investigation {inv.investigation_id}\n{r.headline if r else ''}\n\n{r.causal_explanation if r else ''}\n"
        c1, c2, c3 = st.columns(3)
        c1.download_button("Download JSON report", j, file_name=f"{inv.investigation_id}.json", mime="application/json")
        c2.download_button("Download HTML report", h, file_name=f"{inv.investigation_id}.html", mime="text/html")
        c3.download_button("Download summary (txt)", summary, file_name=f"{inv.investigation_id}-summary.txt")
        st.text_area("Summary preview", summary, height=160)
