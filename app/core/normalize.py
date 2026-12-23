"""Normalize raw source records into the common Evidence format (with redaction + injection screening)."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from app.core.timeutil import iso, parse_timestamp
from app.schemas.models import CollectionStatus, DataOrigin, Evidence, Severity
from app.security.redaction import detect_injection, redact_obj, redact_text

DEFAULT_RELIABILITY = {
    "config": 0.9,
    "deployment": 0.9,
    "cloud_resource": 0.85,
    "metric": 0.85,
    "log": 0.75,
    "repository": 0.7,
    "ticket": 0.5,
}
_PREFIX = {"log": "LOG", "metric": "MET", "deployment": "DEP", "config": "CFG",
           "repository": "REP", "ticket": "TKT", "cloud_resource": "RES"}
MAX_CONTENT_CHARS = 2000

_LEVELS = {
    "DEBUG": Severity.INFO, "INFO": Severity.INFO, "NOTICE": Severity.INFO, "WARN": Severity.LOW,
    "WARNING": Severity.LOW, "ERROR": Severity.HIGH, "CRITICAL": Severity.CRITICAL,
    "FATAL": Severity.CRITICAL, "ALERT": Severity.CRITICAL, "EMERGENCY": Severity.CRITICAL,
}


def parse_severity(value: Any, default: Severity = Severity.INFO) -> Severity:
    if isinstance(value, Severity):
        return value
    if isinstance(value, str):
        v = value.strip().upper()
        if v in _LEVELS:
            return _LEVELS[v]
        try:
            return Severity(v.lower())
        except ValueError:
            return default
    return default


def make_evidence_id(source_type: str, source_name: str, ts: str | None, entity: str, event_type: str, content: str) -> str:
    key = "|".join([source_type, source_name, ts or "", entity, event_type, content])
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:8].upper()
    return f"EV-{_PREFIX.get(source_type, 'GEN')}-{digest}"


def normalize_record(
    *,
    source_type: str,
    source_name: str,
    timestamp: Any,
    entity: Any,
    event_type: str,
    content: Any,
    severity: Any = None,
    metadata: dict[str, Any] | None = None,
    reliability: float | None = None,
    origin: DataOrigin = DataOrigin.LOCAL_SIMULATED,
    status: CollectionStatus = CollectionStatus.OK,
) -> Evidence:
    ts = parse_timestamp(timestamp)
    meta = dict(metadata or {})
    if ts is None:
        meta["timestamp_problem"] = "missing_or_unparseable"
        if timestamp not in (None, ""):
            meta["raw_timestamp"] = str(timestamp)[:64]
    text = content if isinstance(content, str) else json.dumps(content, default=str, sort_keys=True)
    text = (text or "")[:MAX_CONTENT_CHARS]
    red_text, n1 = redact_text(text)
    red_meta, n2 = redact_obj(meta)
    ent, n3 = redact_text(str(entity).strip() if entity else "unknown")
    flagged = bool(detect_injection(red_text) or detect_injection(json.dumps(red_meta, default=str)))
    rel = DEFAULT_RELIABILITY.get(source_type, 0.6) if reliability is None else max(0.0, min(1.0, float(reliability)))
    if flagged:  # untrusted content that tries to instruct the AI is a less reliable witness
        rel = round(rel * 0.5, 3)
        red_meta["injection_flagged"] = True
    sev = parse_severity(severity, Severity.INFO)
    return Evidence(
        evidence_id=make_evidence_id(source_type, source_name, iso(ts), ent, event_type, red_text),
        source_type=source_type,
        source_name=source_name,
        timestamp=ts,
        entity=ent,
        event_type=event_type,
        severity=sev,
        content=red_text,
        metadata=red_meta,
        reliability=rel,
        collection_status=status,
        origin=origin,
        redaction_count=n1 + n2 + n3,
        injection_flagged=flagged,
    )


def dedupe(evidence: list[Evidence]) -> tuple[list[Evidence], int]:
    """Drop exact duplicates (same deterministic evidence_id). Returns (unique, dropped_count)."""
    seen: dict[str, Evidence] = {}
    dropped = 0
    for ev in evidence:
        if ev.evidence_id in seen:
            dropped += 1
            seen[ev.evidence_id].metadata["duplicate_count"] = seen[ev.evidence_id].metadata.get("duplicate_count", 1) + 1
        else:
            seen[ev.evidence_id] = ev
    return list(seen.values()), dropped
