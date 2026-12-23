import pytest
from datetime import datetime, timezone

from app.core.normalize import dedupe, parse_severity
from app.core.timeutil import parse_timestamp
from app.schemas.models import Severity
from tests.helpers import ev


@pytest.mark.parametrize("raw,expected", [
    ("2026-03-10T09:12:00Z", datetime(2026, 3, 10, 9, 12, tzinfo=timezone.utc)),
    ("2026-03-10T14:42:00+05:30", datetime(2026, 3, 10, 9, 12, tzinfo=timezone.utc)),
    ("2026-03-10 09:12:00", datetime(2026, 3, 10, 9, 12, tzinfo=timezone.utc)),
    ("10/Mar/2026:14:42:00 +0530", datetime(2026, 3, 10, 9, 12, tzinfo=timezone.utc)),
    (1773133920, datetime(2026, 3, 10, 9, 12, tzinfo=timezone.utc)),
    (1773133920000, datetime(2026, 3, 10, 9, 12, tzinfo=timezone.utc)),
    ("1773133920", datetime(2026, 3, 10, 9, 12, tzinfo=timezone.utc)),
])
def test_parse_timestamp_formats_and_timezones(raw, expected):
    assert parse_timestamp(raw) == expected


@pytest.mark.parametrize("bad", [None, "", "not a date", "2026-13-45T99:00:00Z", 0, "0", True, [], {}, "9999-01-01T00:00:00Z"])
def test_parse_timestamp_rejects_garbage(bad):
    assert parse_timestamp(bad) is None


def test_evidence_id_is_deterministic_and_content_sensitive():
    a, b, c = ev(content="x"), ev(content="x"), ev(content="y")
    assert a.evidence_id == b.evidence_id != c.evidence_id
    assert a.evidence_id.startswith("EV-LOG-")


def test_missing_timestamp_is_flagged_not_invented():
    e = ev(ts=None)
    assert e.timestamp is None and e.metadata["timestamp_problem"] == "missing_or_unparseable"


def test_invalid_timestamp_keeps_raw_for_audit():
    e = ev(ts="yesterday-ish")
    assert e.timestamp is None and e.metadata["raw_timestamp"] == "yesterday-ish"


def test_dedupe_merges_exact_duplicates_and_counts():
    uniq, dropped = dedupe([ev(), ev(), ev(content="other")])
    assert len(uniq) == 2 and dropped == 1
    assert max(u.metadata.get("duplicate_count", 1) for u in uniq) == 2


def test_content_is_truncated():
    assert len(ev(content="a" * 10_000).content) <= 2000


@pytest.mark.parametrize("raw,sev", [("ERROR", Severity.HIGH), ("warning", Severity.LOW), ("CRITICAL", Severity.CRITICAL), ("weird", Severity.INFO), (None, Severity.INFO)])
def test_parse_severity(raw, sev):
    assert parse_severity(raw) == sev
