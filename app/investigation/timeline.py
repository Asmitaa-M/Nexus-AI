"""TimelineReconstructor: sort, merge, phase-label and link events to evidence. Pure deterministic code."""
from __future__ import annotations

import re
from datetime import datetime

from app.schemas.models import Evidence, Severity, SEVERITY_ORDER, TimelineEvent

CHANGE_TYPES = {"deployment", "config_change", "commit"}
SYMPTOM_TYPES = {"error_log", "metric_anomaly"}
_DIGITS = re.compile(r"\d+")


def norm_entity(name: str | None) -> str:
    return (name or "unknown").strip().lower()


def _signature(ev: Evidence) -> str:
    return f"{norm_entity(ev.entity)}|{ev.event_type}|{_DIGITS.sub('#', ev.content)[:120]}"


def first_symptom_time(evidence: list[Evidence]) -> datetime | None:
    ts = [e.timestamp for e in evidence if e.timestamp and e.event_type in SYMPTOM_TYPES
          and SEVERITY_ORDER[e.severity] >= SEVERITY_ORDER[Severity.HIGH] and not e.injection_flagged]
    return min(ts) if ts else None


def reconstruct_timeline(evidence: list[Evidence]) -> tuple[list[TimelineEvent], list[str]]:
    """Return (events, ids_of_evidence_without_usable_timestamp)."""
    undated = [e.evidence_id for e in evidence if e.timestamp is None]
    dated = sorted((e for e in evidence if e.timestamp is not None), key=lambda e: (e.timestamp, e.evidence_id))
    onset = first_symptom_time(dated)

    groups: dict[str, list[Evidence]] = {}
    events: list[TimelineEvent] = []
    for ev in dated:
        et = ev.event_type
        if et in {"info_log", "metric_normal"}:
            continue
        if et == "resource_inventory" and ev.severity == Severity.INFO:
            continue
        if et == "warn_log" and ev.severity == Severity.INFO:
            continue
        if et == "error_log":
            sig = _signature(ev)
            groups.setdefault(sig, []).append(ev)
            if len(groups[sig]) > 1:
                continue  # collapsed into the first occurrence
        events.append(_to_event(ev, onset))
    # add repeat counts to collapsed error events
    by_id = {e.evidence_id: e for e in events}
    for g in groups.values():
        if len(g) > 1:
            te = by_id[g[0].evidence_id]
            te.summary += f" (x{len(g)} between {g[0].timestamp:%H:%M:%S} and {g[-1].timestamp:%H:%M:%S}Z)"
    events.sort(key=lambda e: (e.timestamp, e.event_id))
    for i, e in enumerate(events, 1):
        e.event_id = f"T{i:03d}"
    return events, undated


def _to_event(ev: Evidence, onset: datetime | None) -> TimelineEvent:
    et = ev.event_type
    if et in CHANGE_TYPES:
        phase = "change"
    elif et in {"metric_recovery"}:
        phase = "recovery"
    elif onset and ev.timestamp and ev.timestamp < onset:
        phase = "pre-incident"
    elif onset and ev.timestamp == onset:
        phase = "onset"
    elif onset:
        phase = "propagation"
    else:
        phase = "unknown"
    summary = ev.content if len(ev.content) <= 220 else ev.content[:217] + "..."
    return TimelineEvent(event_id="T000", timestamp=ev.timestamp, entity=norm_entity(ev.entity), kind=et,
                         severity=ev.severity, summary=summary, evidence_id=ev.evidence_id, phase=phase)  # type: ignore[arg-type]
