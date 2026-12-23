import time

import pytest

from app.adapters.base import EvidenceAdapter
from app.adapters.local import build_local_adapters
from app.agents.workflow import run_investigation
from app.core.llm import LLMClient, LLMProvider, MockProvider
from app.schemas.models import CollectionStatus
from tests.helpers import SIGNAL, make_bundle, run_bundle


def row(t, msg, svc="svc-a", level="ERROR"):
    return {"timestamp": t, "service": svc, "level": level, "message": msg}


def test_empty_evidence_completes_with_insufficient_evidence():
    r = run_bundle(make_bundle())
    assert r.status == "completed" and r.report.outcome == "INSUFFICIENT_EVIDENCE" and r.hypotheses == []
    assert r.remediation and r.remediation[0].risk_level == "low"


def test_missing_fields_do_not_crash():
    r = run_bundle(make_bundle(logs=[{}, {"message": "only message"}, {"timestamp": "2026-01-10T10:00:00Z"}], metrics=[{}], deployments=[{}], config=[{}], tickets=[{}], repository=[{}], cloud_resources=[{}]))
    assert r.status == "completed" and r.report is not None


def test_malformed_json_upload_reports_errors_and_still_completes(service):
    r = service.investigate_upload({"title": "t", "service": "svc-a", "observed_at": "2026-01-10T10:10:00Z"},
                                   {"logs.jsonl": '{"timestamp": "2026-01-10T10:00:00Z", "service": "svc-a", "level": "ERROR", "message": "403 permission denied"}\n{broken', "deployments.json": "[[[not json"})
    st = {q.source_type: q.status for q in r.source_results}
    assert r.status == "completed" and st["deployment"] == CollectionStatus.ERROR and st["log"] == CollectionStatus.OK
    assert any("parse error" in q.message for q in r.source_results if q.source_type == "deployment")


def test_duplicate_and_out_of_order_events():
    logs = [row("2026-01-10T10:05:00Z", "429 too many requests"), row("2026-01-10T10:01:00Z", "429 too many requests"), row("2026-01-10T10:05:00Z", "429 too many requests")]
    r = run_bundle(make_bundle(logs=logs))
    assert len([e for e in r.evidence if e.event_type == "error_log"]) == 2
    assert [t.timestamp for t in r.timeline] == sorted(t.timestamp for t in r.timeline)


def test_invalid_timestamps_are_excluded_from_timeline_and_reported():
    r = run_bundle(make_bundle(logs=[row("garbage", "boom 1"), row(None, "boom 2"), row("2026-01-10T10:00:00Z", "boom 3")]))
    assert len([t for t in r.timeline]) == 1
    assert any("no usable timestamp" in u for u in r.report.unknowns)


def test_contradictory_evidence_is_surfaced_not_hidden():
    logs = [row("2026-01-10T10:00:00Z", "write failed: no space left on device ENOSPC"), row("2026-01-10T10:01:00Z", "disk is full, write failed ENOSPC")]
    metrics = [{"timestamp": f"2026-01-10T08:{m:02d}:00Z", "entity": "svc-a", "metric": "disk_util", "value": "30"} for m in range(0, 60)]
    r = run_bundle(make_bundle(logs=logs, metrics=metrics))
    top = next(h for h in r.hypotheses if h.mechanism_id == "resource_exhaustion")
    assert top.contradicting_ids  # the flat disk metric argues against the disk-full story


class Boom(EvidenceAdapter):
    source_type, name = "log", "boom-adapter"

    def collect(self, signal):
        raise RuntimeError("adapter exploded")


def test_unavailable_adapter_is_reported_and_investigation_continues():
    adapters = [a for a in build_local_adapters(make_bundle(deployments=[])) if a.source_type != "log"] + [Boom()]
    r = run_investigation(SIGNAL, adapters, LLMClient(MockProvider()))
    q = next(x for x in r.source_results if x.adapter == "boom-adapter")
    assert q.status == CollectionStatus.ERROR and "adapter exploded" in q.message and r.status == "completed"


def test_source_without_adapter_is_not_pretended_queried():
    r = run_investigation(SIGNAL, [], LLMClient(MockProvider()))
    assert all(q.status == CollectionStatus.NOT_CONFIGURED and "NOT queried" in q.message for q in r.source_results) and r.report.outcome == "INSUFFICIENT_EVIDENCE"


class Slow(LLMProvider):
    name, model, is_mock = "slow", "slow-1", False

    def complete(self, system, user, timeout_s):
        raise TimeoutError("timeout")


class Garbage(LLMProvider):
    name, model, is_mock = "garbage", "g-1", False
    reply = "this is not json"

    def complete(self, system, user, timeout_s):
        return self.reply


@pytest.mark.parametrize("provider", [Slow(), Garbage()])
def test_llm_timeout_or_invalid_output_falls_back_to_deterministic_text(provider, scenario_results):
    meta_bundle = make_bundle(logs=[row("2026-01-10T10:00:00Z", "429 Too Many Requests; Retry-After"), row("2026-01-10T10:01:00Z", "429 Too Many Requests again")])
    llm = LLMClient(provider)
    r = run_bundle(meta_bundle, llm=llm)
    assert r.status == "completed" and llm.fallbacks == llm.calls == 2 and r.metadata.llm_fallbacks == 2
    assert r.report.causal_explanation and any("deterministic text used" in n for n in r.metadata.notes)


@pytest.mark.parametrize("reply", ['{"text": "x", "cited_evidence_ids": ["EV-LOG-DEADBEEF"]}', '{"text": "see EV-LOG-DEADBEEF for proof", "cited_evidence_ids": []}', '{"nope": 1}', '{"text": "", "cited_evidence_ids": []}'])
def test_llm_output_citing_unknown_evidence_or_wrong_shape_is_rejected(reply):
    class P(Garbage):
        pass
    P.reply = reply
    llm = LLMClient(P())
    assert llm.narrate({"task": "t", "key_evidence_ids": []}, "SAFE FALLBACK", {"EV-LOG-AAAAAAAA"}) == "SAFE FALLBACK" and llm.fallbacks == 1


def test_unknown_incident_class_still_investigated_and_may_abstain():
    sig = {"title": "vibes are off", "service": "mystery-svc", "observed_at": "2026-01-10T10:10:00Z"}
    r = run_bundle(make_bundle(logs=[row("2026-01-10T10:00:00Z", "something odd happened", "mystery-svc")]), signal=sig)
    assert r.classification.is_unknown and r.report.outcome == "INSUFFICIENT_EVIDENCE" and r.report.incident_class == "unknown"


def test_very_large_evidence_input_is_handled_in_reasonable_time():
    logs = [row(f"2026-01-10T{10 + i // 3600 % 2:02d}:{(i // 60) % 60:02d}:{i % 60:02d}Z", f"request {i} completed" if i % 50 else f"timeout {i} calling db", level="INFO" if i % 50 else "ERROR") for i in range(20_000)]
    t = time.time()
    r = run_bundle(make_bundle(logs=logs))
    assert r.status == "completed" and len(r.evidence) > 1000 and time.time() - t < 60


def test_extremely_long_message_is_truncated():
    r = run_bundle(make_bundle(logs=[row("2026-01-10T10:00:00Z", "x" * 500_000)]))
    assert all(len(e.content) <= 2000 for e in r.evidence)


def test_invalid_signal_raises_clean_error(service):
    with pytest.raises(ValueError, match="Invalid signal"):
        service.investigate_upload({"title": "", "service": "x", "observed_at": "bad"}, {"logs.jsonl": "{}"})
