"""JSON and HTML exports. All dynamic text is HTML-escaped (evidence is untrusted and may contain markup)."""
from __future__ import annotations

import html
import json
from typing import Any

from app.core.timeutil import iso
from app.schemas.models import AuditEntry, InvestigationResult

e = html.escape


def build_json_report(r: InvestigationResult, audit: list[AuditEntry] | None = None) -> dict[str, Any]:
    data = json.loads(r.model_dump_json())
    data["audit_history"] = [json.loads(a.model_dump_json()) for a in (audit or [])]
    data["advisory_only"] = True
    data["evidence_ids"] = [ev.evidence_id for ev in r.evidence]
    return data


def _ul(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>" if items else "<p class='muted'>None</p>"


def _stmts(items: list[Any]) -> str:
    return "<ul>" + "".join(f"<li>{e(s.text)} <code>{e(', '.join(s.evidence_ids))}</code></li>" for s in items) + "</ul>" if items else "<p class='muted'>None</p>"


def build_html_report(r: InvestigationResult, audit: list[AuditEntry] | None = None) -> str:
    rep, m = r.report, r.metadata
    mock = "MOCK (deterministic, no real model was called)" if m.llm_is_mock else f"{m.llm_provider} / {m.llm_model}"
    origins = ", ".join(m.data_origins) or "none"
    parts = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>NEXUS AI report {e(r.investigation_id)}</title>
<style>body{{font:15px/1.5 system-ui,Segoe UI,sans-serif;margin:2rem auto;max-width:980px;color:#14202b;padding:0 1rem}}
h1{{margin-bottom:0}}h2{{border-bottom:2px solid #dde5ec;padding-bottom:.2rem;margin-top:2rem}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #cfd8e0;padding:.35rem .5rem;text-align:left;vertical-align:top;font-size:13px}}th{{background:#eef3f7}}
code{{background:#eef3f7;padding:0 .25rem;border-radius:3px;font-size:12px}}.banner{{background:#fff4d6;border:1px solid #e6c35c;padding:.6rem .9rem;border-radius:6px}}
.muted{{color:#6b7c8a}}.ins{{background:#fde8e8;border:1px solid #e19a9a;padding:.6rem .9rem;border-radius:6px}}.pill{{padding:.05rem .5rem;border-radius:99px;background:#e3edf6}}</style></head><body>
<h1>NEXUS AI &mdash; Human Approval Package</h1><p class="muted">Investigation {e(r.investigation_id)} &middot; {e(iso(r.created_at) or '')} &middot; scenario: {e(r.scenario_id or 'ad-hoc')}</p>
<p class="banner"><b>ADVISORY ONLY.</b> NEXUS AI cannot execute remediation. Approval changes a local record and nothing else.</p>
<p class="muted">LLM: {e(mock)} &middot; data origins: {e(origins)} &middot; engine: {e(m.engine)} &middot; model calls: {m.llm_calls} (fallbacks: {m.llm_fallbacks}) &middot; tool calls (trace steps): {m.tool_calls}</p>
<h2>Signal</h2><p><b>{e(r.signal.title)}</b><br>Service <code>{e(r.signal.service)}</code> at {e(iso(r.signal.observed_at) or '')}. Class: <span class="pill">{e(r.classification.incident_class)}</span> severity {e(r.classification.severity.value)}</p>"""]
    if rep:
        cls = "ins" if rep.outcome != "DIAGNOSIS" else ""
        parts.append(f"<h2>Root cause report</h2><div class='{cls}'><b>{e(rep.headline)}</b></div><p>Confidence category: <span class='pill'>{e(rep.confidence.value)}</span></p><p>{e(rep.causal_explanation)}</p>")
        parts.append("<h3>Confirmed facts (directly observed)</h3>" + _stmts(rep.confirmed_facts))
        parts.append("<h3>Strongly supported</h3>" + _stmts(rep.strongly_supported) + "<h3>Possible</h3>" + _stmts(rep.possible))
        parts.append("<h3>Unknowns</h3>" + _ul(rep.unknowns) + "<h3>Evidence gaps</h3>" + _ul(rep.evidence_gaps))
        parts.append(f"<p class='muted'>{e(rep.score_note)}</p>")
    parts.append("<h2>Hypothesis tournament</h2><table><tr><th>Rank</th><th>ID</th><th>Hypothesis</th><th>Score</th><th>Confidence</th><th>Supporting</th><th>Contradicting</th><th>Breakdown</th></tr>")
    for h in r.hypotheses:
        bd = ", ".join(f"{k}: {v}" for k, v in h.score_breakdown.items())
        parts.append(f"<tr><td>{h.rank}</td><td>{e(h.hypothesis_id)}</td><td>{e(h.statement)}<br><span class='muted'>{e(h.status)}</span></td><td>{h.score}</td><td>{e(h.confidence.value)}</td>"
                     f"<td><code>{e(', '.join(h.supporting_ids[:8]))}{'...' if len(h.supporting_ids) > 8 else ''}</code></td><td><code>{e(', '.join(h.contradicting_ids))}</code></td><td>{e(bd)}</td></tr>")
    parts.append("</table>")
    if r.challenge:
        c = r.challenge
        parts.append(f"<h2>Adversarial challenger</h2><p>{e(c.narrative)}</p><ul>" + "".join(
            f"<li><b>{e(f.check)}</b> ({e(f.hypothesis_id)}, penalty {f.penalty}): {e(f.description)} <code>{e(', '.join(f.evidence_ids))}</code></li>" for f in c.findings) + "</ul>")
    parts.append("<h2>Timeline</h2><table><tr><th>Time (UTC)</th><th>Entity</th><th>Phase</th><th>Severity</th><th>Event</th><th>Evidence</th></tr>")
    for t in r.timeline:
        parts.append(f"<tr><td>{e(iso(t.timestamp) or '')}</td><td>{e(t.entity)}</td><td>{e(t.phase)}</td><td>{e(t.severity.value)}</td><td>{e(t.summary)}</td><td><code>{e(t.evidence_id)}</code></td></tr>")
    parts.append("</table><h2>Remediation passports</h2>")
    for p in r.remediation:
        parts.append(f"<h3>{e(p.passport_id)}: {e(p.action)}</h3><table>"
                     f"<tr><th>Root cause addressed</th><td>{e(p.root_cause)}</td></tr><tr><th>Why</th><td>{e(p.rationale)}</td></tr>"
                     f"<tr><th>Evidence</th><td><code>{e(', '.join(p.supporting_evidence_ids[:10]))}</code></td></tr><tr><th>Expected impact</th><td>{e(p.expected_impact)}</td></tr>"
                     f"<tr><th>Side effects</th><td>{_ul(p.potential_side_effects)}</td></tr><tr><th>Risk</th><td>{e(p.risk_level)}</td></tr>"
                     f"<tr><th>Required permissions</th><td>{_ul(p.required_permissions)}</td></tr><tr><th>Preconditions</th><td>{_ul(p.preconditions)}</td></tr>"
                     f"<tr><th>Validation</th><td>{_ul(p.validation_steps)}</td></tr><tr><th>Rollback</th><td>{_ul(p.rollback_plan)}</td></tr>"
                     f"<tr><th>Approval</th><td>{e(p.approval_status)} (human decision required; recorded label only)</td></tr></table>")
    parts.append("<h2>Investigation trace</h2><table><tr><th>#</th><th>Stage</th><th>Tool</th><th>Objective</th><th>Observation</th><th>Decision</th><th>Errors</th></tr>")
    for s in r.trace:
        parts.append(f"<tr><td>{s.step_id}</td><td>{e(s.stage)}</td><td>{e(s.tool)}</td><td>{e(s.objective)}</td><td>{e(s.observation[:300])}</td><td>{e(s.decision)}</td><td>{e('; '.join(s.errors)[:200])}</td></tr>")
    parts.append("</table><h2>Sources queried</h2><table><tr><th>Source</th><th>Adapter</th><th>Status</th><th>Records</th><th>Origin</th><th>Message</th></tr>")
    for q in r.source_results:
        parts.append(f"<tr><td>{e(q.source_type)}</td><td>{e(q.adapter)}</td><td>{e(q.status.value)}</td><td>{q.evidence_count}</td><td>{e(q.origin.value)}</td><td>{e(q.message)}</td></tr>")
    parts.append("</table><h2>Audit history</h2>" + (_ul([f"{iso(a.timestamp)} {a.actor}: {a.action} {a.detail}" for a in (audit or [])])))
    parts.append(f"<h2>Evidence appendix ({len(r.evidence)} records, secrets/PII redacted)</h2><table><tr><th>ID</th><th>Time</th><th>Source</th><th>Entity</th><th>Type</th><th>Reliability</th><th>Content</th></tr>")
    for ev in r.evidence[:400]:
        flag = " [QUARANTINED]" if ev.injection_flagged else ""
        parts.append(f"<tr><td><code>{e(ev.evidence_id)}</code></td><td>{e(iso(ev.timestamp) or 'n/a')}</td><td>{e(ev.source_type)}</td><td>{e(ev.entity)}</td><td>{e(ev.event_type)}{flag}</td><td>{ev.reliability}</td><td>{e(ev.content[:300])}</td></tr>")
    parts.append("</table></body></html>")
    return "".join(parts)
