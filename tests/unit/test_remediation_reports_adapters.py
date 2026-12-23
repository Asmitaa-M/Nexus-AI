import json

from app.adapters.bundle import bundle_from_texts
from app.adapters.gcp import GcpLoggingReadOnlyAdapter
from app.adapters.local import LogAdapter, MetricAdapter, build_local_adapters, detect_anomaly
from app.investigation.remediation import TEMPLATES
from app.investigation.mechanisms import MECHANISMS
from app.reporting.export import build_html_report, build_json_report
from app.schemas.models import CollectionStatus, Signal
from tests.helpers import SIGNAL, dt, make_bundle, run_bundle

SIGNAL_OBJ = Signal(**SIGNAL)


def test_every_mechanism_has_a_complete_remediation_template():
    for m in MECHANISMS:
        t = TEMPLATES[m.id]
        assert t.validation and t.rollback and t.preconditions and t.side_effects and t.risk in ("low", "medium", "high")


def test_passport_has_all_required_fields_and_is_pending_and_advisory(scenario_results):
    r, _ = scenario_results["s03_bad_deployment"]
    p = r.remediation[0]
    for field in ["action", "root_cause", "rationale", "supporting_evidence_ids", "expected_impact", "potential_side_effects", "risk_level",
                  "required_permissions", "preconditions", "validation_steps", "rollback_plan"]:
        assert getattr(p, field)
    assert p.approval_status == "pending" and p.approval_required and p.advisory_only


def test_insufficient_evidence_only_recommends_read_only_data_collection(scenario_results):
    r, _ = scenario_results["s06_ambiguous_latency"]
    assert len(r.remediation) == 1 and r.remediation[0].risk_level == "low" and "Collect the missing evidence" in r.remediation[0].action


def test_malformed_json_source_reports_error_status_not_crash():
    b = bundle_from_texts({"deployments.json": "{not json", "logs.jsonl": '{"timestamp":"2026-01-10T10:00:00Z","service":"a","level":"ERROR","message":"x"}\nGARBAGE\n'}, origin="uploaded")
    assert "deployments" in b.errors and "partial" in b.errors["logs"]
    res = {a.source_type: a.collect(SIGNAL_OBJ)[1] for a in build_local_adapters(b)}
    assert res["deployment"].status == CollectionStatus.ERROR and res["log"].status == CollectionStatus.OK
    assert res["metric"].status == CollectionStatus.UNAVAILABLE  # not provided: reported honestly, not faked


def test_log_adapter_merges_duplicates():
    row = {"timestamp": "2026-01-10T10:00:00Z", "service": "a", "level": "ERROR", "message": "same"}
    ev_, res = LogAdapter(make_bundle(logs=[row, row, row])).collect(SIGNAL_OBJ)
    assert len(ev_) == 1 and "duplicate" in res.message


def test_metric_anomaly_detection_and_recovery():
    from datetime import timedelta
    t0 = dt("2026-01-10T08:00:00Z")
    pts = [(t0 + timedelta(minutes=i), 10.0 + (i % 3) * 0.1) for i in range(60)]
    pts += [(t0 + timedelta(minutes=60 + i), 90.0) for i in range(10)]
    pts += [(t0 + timedelta(minutes=70 + i), 10.0) for i in range(10)]
    res = detect_anomaly(pts, None)
    assert res and res["onset"] == t0 + timedelta(minutes=60) and res["direction"] == "up" and res["recovered"]
    assert detect_anomaly(pts[:60], None) is None


def test_metric_adapter_skips_unusable_rows_and_flat_series_is_normal():
    rows = [{"timestamp": f"2026-01-10T08:{m:02d}:00Z", "entity": "a", "metric": "cpu", "value": "30"} for m in range(30)]
    rows += [{"timestamp": "bad", "entity": "a", "metric": "cpu", "value": "1"}, {"timestamp": "2026-01-10T09:00:00Z", "entity": "a", "metric": "cpu", "value": "NaN"}]
    ev_, res = MetricAdapter(make_bundle(metrics=rows)).collect(SIGNAL_OBJ)
    assert [e.event_type for e in ev_] == ["metric_normal"] and res.status == CollectionStatus.OK


def test_gcp_adapter_not_configured_never_fabricates():
    ev_, res = GcpLoggingReadOnlyAdapter("").collect(SIGNAL_OBJ)
    assert ev_ == [] and res.status == CollectionStatus.NOT_CONFIGURED and "NOT queried" in res.message


def test_gcp_adapter_reads_only_through_list_entries_with_fake_client():
    class Entry:
        timestamp, payload, severity = "2026-01-10T10:00:00Z", "boom", "ERROR"
        resource = type("R", (), {"labels": {"service_name": "svc-a"}})()

    class FakeClient:
        calls = []
        def list_entries(self, **kw):
            self.calls.append(kw); return [Entry()]

    c = FakeClient()
    ev_, res = GcpLoggingReadOnlyAdapter("proj", client=c).collect(SIGNAL_OBJ)
    assert len(ev_) == 1 and res.origin.value == "gcp_readonly" and len(c.calls) == 1


def test_reports_contain_real_evidence_ids_and_escape_html(scenario_results):
    r, _ = scenario_results["s03_bad_deployment"]
    j = build_json_report(r)
    valid = set(j["evidence_ids"])
    assert j["advisory_only"] is True and set(j["approval_package"]["evidence_references"]) <= valid
    html_ = build_html_report(r)
    assert "<script" not in html_.lower() and "ADVISORY ONLY" in html_ and "MOCK" in html_
    json.dumps(j)  # serialisable


def test_html_escapes_markup_inside_evidence():
    row = {"timestamp": "2026-01-10T10:00:00Z", "service": "svc-a", "level": "ERROR", "message": "<script>alert(1)</script> timed out connecting to db"}
    r = run_bundle(make_bundle(logs=[row]))
    assert "<script>alert" not in build_html_report(r) and "&lt;script&gt;" in build_html_report(r)
