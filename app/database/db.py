"""SQLite persistence for NEXUS AI's OWN records (investigations, approval labels, audit log).

This database is never the investigated system. Nothing here connects to production data.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from app.schemas.models import AuditEntry, InvestigationResult

APPROVAL_STATES = ("pending", "approved", "rejected")

SCHEMA = """
CREATE TABLE IF NOT EXISTS investigations (
  id TEXT PRIMARY KEY, created_at TEXT NOT NULL, scenario_id TEXT, status TEXT, outcome TEXT,
  incident_class TEXT, severity TEXT, title TEXT, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approvals (
  investigation_id TEXT NOT NULL, passport_id TEXT NOT NULL, status TEXT NOT NULL,
  decided_by TEXT, decided_at TEXT, note TEXT, PRIMARY KEY (investigation_id, passport_id));
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, investigation_id TEXT NOT NULL,
  actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------------ investigations
    def save_investigation(self, r: InvestigationResult) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO investigations VALUES (?,?,?,?,?,?,?,?,?)", (
                r.investigation_id, r.created_at.isoformat(), r.scenario_id, r.status, r.report.outcome if r.report else None,
                r.report.incident_class if r.report else r.classification.incident_class, r.classification.severity.value,
                r.signal.title, r.model_dump_json()))
            for p in r.remediation:
                c.execute("INSERT OR IGNORE INTO approvals (investigation_id, passport_id, status) VALUES (?,?,'pending')",
                          (r.investigation_id, p.passport_id))
        self.add_audit(r.investigation_id, "system", "investigation_completed", f"status={r.status}")

    def get_investigation(self, inv_id: str) -> InvestigationResult | None:
        with self._conn() as c:
            row = c.execute("SELECT payload FROM investigations WHERE id=?", (inv_id,)).fetchone()
            if not row:
                return None
            result = InvestigationResult.model_validate_json(row["payload"])
            statuses = {a["passport_id"]: a["status"] for a in c.execute("SELECT passport_id,status FROM approvals WHERE investigation_id=?", (inv_id,))}
        for p in result.remediation:
            p.approval_status = statuses.get(p.passport_id, "pending")
        if result.approval_package:
            for p in result.approval_package.remediation:
                p.approval_status = statuses.get(p.passport_id, "pending")
            result.approval_package.approval_status = overall_status(list(statuses.values()))
        return result

    def list_investigations(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("SELECT id,created_at,scenario_id,status,outcome,incident_class,severity,title FROM investigations "
                             "ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ approvals (LABEL ONLY: nothing is executed)
    def set_approval(self, inv_id: str, passport_id: str, status: str, actor: str, note: str = "") -> None:
        if status not in APPROVAL_STATES:
            raise ValueError(f"status must be one of {APPROVAL_STATES}")
        actor = (actor or "").strip()
        if not actor:
            raise ValueError("an approver name is required for the audit trail")
        with self._conn() as c:
            row = c.execute("SELECT 1 FROM approvals WHERE investigation_id=? AND passport_id=?", (inv_id, passport_id)).fetchone()
            if not row:
                raise KeyError(f"unknown passport {passport_id} for {inv_id}")
            c.execute("UPDATE approvals SET status=?, decided_by=?, decided_at=?, note=? WHERE investigation_id=? AND passport_id=?",
                      (status, actor, datetime.now(timezone.utc).isoformat(), note[:500], inv_id, passport_id))
        self.add_audit(inv_id, actor, f"approval_{status}", f"{passport_id}: {note[:200]} [record updated only; NO action executed]")

    def get_approvals(self, inv_id: str) -> list[dict[str, Any]]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM approvals WHERE investigation_id=? ORDER BY passport_id", (inv_id,))]

    # ------------------------------------------------------------------ audit
    def add_audit(self, inv_id: str, actor: str, action: str, detail: str = "") -> None:
        with self._conn() as c:
            c.execute("INSERT INTO audit (ts, investigation_id, actor, action, detail) VALUES (?,?,?,?,?)",
                      (datetime.now(timezone.utc).isoformat(), inv_id, actor, action, detail))

    def get_audit(self, inv_id: str) -> list[AuditEntry]:
        with self._conn() as c:
            rows = c.execute("SELECT ts,investigation_id,actor,action,detail FROM audit WHERE investigation_id=? ORDER BY id", (inv_id,)).fetchall()
        return [AuditEntry(timestamp=datetime.fromisoformat(r["ts"]), investigation_id=r["investigation_id"], actor=r["actor"],
                           action=r["action"], detail=r["detail"] or "") for r in rows]


def overall_status(statuses: list[str]) -> str:
    if not statuses:
        return "pending"
    if any(s == "rejected" for s in statuses):
        return "rejected"
    return "approved" if all(s == "approved" for s in statuses) else "pending"
