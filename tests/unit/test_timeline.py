from app.investigation.timeline import first_symptom_time, reconstruct_timeline
from tests.helpers import dt, ev


def test_events_sorted_even_when_input_out_of_order():
    evs = [ev(ts="2026-01-10T10:05:00Z", content="b"), ev(ts="2026-01-10T10:01:00Z", content="a"), ev(ts="2026-01-10T10:03:00+00:00", content="c")]
    tl, _ = reconstruct_timeline(evs)
    assert [t.timestamp for t in tl] == sorted(t.timestamp for t in tl) and len(tl) == 3
    assert [t.event_id for t in tl] == ["T001", "T002", "T003"]


def test_timezone_offsets_are_normalised():
    a = ev(ts="2026-01-10T15:30:00+05:30", content="a")
    b = ev(ts="2026-01-10T10:01:00Z", content="b")
    tl, _ = reconstruct_timeline([b, a])
    assert tl[0].evidence_id == a.evidence_id  # 10:00Z precedes 10:01Z


def test_undated_evidence_excluded_but_reported():
    undated = ev(ts=None, content="no time")
    tl, und = reconstruct_timeline([undated, ev()])
    assert und == [undated.evidence_id] and all(t.evidence_id != undated.evidence_id for t in tl)


def test_repeated_errors_collapse_with_count_and_link_to_first_evidence():
    evs = [ev(ts=f"2026-01-10T10:0{i}:00Z", content=f"timeout after {i}00 ms") for i in range(5)]
    tl, _ = reconstruct_timeline(evs)
    assert len(tl) == 1 and "x5" in tl[0].summary and tl[0].evidence_id == evs[0].evidence_id


def test_info_noise_not_in_timeline_and_every_event_links_to_evidence():
    evs = [ev(event_type="info_log", severity="info", content="ok"), ev(event_type="deployment", source_type="deployment", severity="info", content="deploy v2")]
    tl, _ = reconstruct_timeline(evs)
    ids = {e.evidence_id for e in evs}
    assert len(tl) == 1 and tl[0].phase in ("change", "pre-incident") and all(t.evidence_id in ids for t in tl)


def test_phases_change_onset_propagation_recovery():
    evs = [ev(event_type="deployment", source_type="deployment", ts="2026-01-10T09:55:00Z", content="deploy", severity="info"),
           ev(ts="2026-01-10T10:00:00Z", content="err one"), ev(ts="2026-01-10T10:07:00Z", entity="svc-b", content="another err"),
           ev(event_type="metric_recovery", source_type="metric", ts="2026-01-10T10:30:00Z", severity="info", content="back to baseline")]
    phases = {t.kind: t.phase for t in reconstruct_timeline(evs)[0]}
    assert phases["deployment"] == "change" and phases["metric_recovery"] == "recovery"
    assert first_symptom_time(evs) == dt("2026-01-10T10:00:00Z")
