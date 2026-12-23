"""Shared test helpers."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.adapters.bundle import EvidenceBundle
from app.adapters.local import build_local_adapters
from app.agents.workflow import run_investigation
from app.core.llm import LLMClient, MockProvider
from app.core.normalize import normalize_record
from app.schemas.models import Evidence

SIGNAL = {"signal_id": "SIG-T", "title": "svc-a error rate spike", "service": "svc-a", "observed_at": "2026-01-10T10:10:00Z"}


def make_bundle(**records: list[dict[str, Any]]) -> EvidenceBundle:
    return EvidenceBundle(records=records, origin="local_simulated", label="test")


def run_bundle(bundle: EvidenceBundle, signal: dict[str, Any] | None = None, llm: LLMClient | None = None, engine: str = "sequential"):
    return run_investigation(signal or SIGNAL, build_local_adapters(bundle), llm or LLMClient(MockProvider()), engine=engine)


def ev(source_type="log", entity="svc-a", ts="2026-01-10T10:00:00Z", event_type="error_log", content="boom", severity="error", **kw) -> Evidence:
    return normalize_record(source_type=source_type, source_name="test", timestamp=ts, entity=entity, event_type=event_type, content=content, severity=severity, **kw)


def dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)
