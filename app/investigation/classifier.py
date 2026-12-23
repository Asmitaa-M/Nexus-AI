"""Signal validation (SignalDetector) and incident classification (IncidentClassifier).

Classification is a transparent keyword/evidence-weight model over the signal text and (optionally) the
collected evidence. It returns the top classes with scores; if nothing matches it returns "unknown".
"""
from __future__ import annotations

import re
from typing import Any

from pydantic import ValidationError

from app.schemas.models import Classification, Evidence, Severity, Signal

INCIDENT_CLASSES = [
    "data_pipeline_failure", "schema_contract_violation", "sql_transformation_failure", "gcp_service_degradation",
    "auth_failure", "network_connectivity", "infrastructure_config_change", "api_dependency_failure",
    "data_quality_anomaly", "application_defect", "unknown",
]

# class -> [(regex, weight)]
CLASS_SIGNALS: dict[str, list[tuple[str, float]]] = {
    "schema_contract_violation": [(r"schema", 2), (r"contract", 2), (r"column .*(not found|missing)|field .* not found|type mismatch|incompatible type", 2.5)],
    "data_pipeline_failure": [(r"pipeline|etl|dataflow|airflow|dag\b|batch job|ingest", 2), (r"stalled|lag|backlog|failed job", 1.5)],
    "sql_transformation_failure": [(r"\bsql\b|bigquery|dbt|transformation|query failed|syntax error", 2)],
    "auth_failure": [(r"permission[_ ]denied|\b40[13]\b|unauthori[sz]ed|forbidden|iam|credential|access denied|token expired", 2.5)],
    "network_connectivity": [(r"timed? ?out|connection (refused|reset|timed)|unreachable|dns|firewall|connectivity|vpc|no route", 2.5)],
    "api_dependency_failure": [(r"\b429\b|rate.?limit|too many requests|upstream|external (api|dependency)|\b50[234]\b|gateway|third.party", 2.5)],
    "infrastructure_config_change": [(r"config(uration)? change|terraform|iam policy|setiampolicy|quota|autoscal", 1.5)],
    "data_quality_anomaly": [(r"null (rate|values?)|duplicate|row count|data quality|anomal.*(volume|distribution)|freshness", 2)],
    "application_defect": [(r"exception|nullpointer|stack ?trace|regression|deployment|release|crash|panic|oom", 2)],
    "gcp_service_degradation": [(r"cloud sql|gke|bigquery slot|pub/?sub|gcs|cloud run|gcp|compute engine|disk|memory|cpu", 1.2)],
}


def validate_signal(raw: dict[str, Any] | Signal) -> Signal:
    """Return a validated Signal or raise ValueError with a readable message."""
    if isinstance(raw, Signal):
        return raw
    try:
        return Signal.model_validate(raw)
    except ValidationError as exc:
        msgs = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise ValueError(f"Invalid signal: {msgs}") from exc


def classify(signal: Signal, evidence: list[Evidence] | None = None) -> Classification:
    text = f"{signal.title} {signal.description} {signal.metric or ''}".lower()
    ev_text = " ".join(e.content.lower() for e in (evidence or []) if e.severity != Severity.INFO and not e.injection_flagged)
    scores: dict[str, float] = {}
    for cls, pats in CLASS_SIGNALS.items():
        s = 0.0
        for pat, w in pats:
            if re.search(pat, text):
                s += w
            hits = len(re.findall(pat, ev_text))
            s += min(hits, 5) * w * 0.15  # evidence counts, but with a cap so noisy logs can't dominate
        if s > 0:
            scores[cls] = round(s, 2)
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    sev = Severity.MEDIUM
    if signal.observed_value is not None and signal.baseline_value:
        ratio = signal.observed_value / max(signal.baseline_value, 1e-9)
        sev = Severity.CRITICAL if ratio >= 20 else Severity.HIGH if ratio >= 3 else Severity.MEDIUM
    if not ranked or ranked[0][1] < 1.5:
        return Classification(incident_class="unknown", candidate_classes=ranked[:3], severity=sev, is_unknown=True,
                              rationale="No incident class reached the minimum evidence weight; treating as a previously unseen pattern.")
    top = ranked[0][0]
    return Classification(incident_class=top, candidate_classes=ranked[:3], severity=sev,
                          rationale=f"Highest weighted match: {top} ({ranked[0][1]}); runner-ups {ranked[1:3]}.")
