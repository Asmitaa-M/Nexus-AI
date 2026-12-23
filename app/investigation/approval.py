"""ApprovalPackageGenerator. Approval is a LABEL change only; no code path here or elsewhere executes remediation."""
from __future__ import annotations

from app.schemas.models import ApprovalPackage, Evidence, RemediationPassport, RootCauseReport


def build_approval_package(investigation_id: str, report: RootCauseReport, passports: list[RemediationPassport],
                           evidence: list[Evidence]) -> ApprovalPackage:
    valid = {e.evidence_id for e in evidence}
    refs = {i for s in report.confirmed_facts + report.strongly_supported + report.possible for i in s.evidence_ids}
    for p in passports:
        refs.update(p.supporting_evidence_ids)
    return ApprovalPackage(
        investigation_id=investigation_id, diagnosis_summary=f"{report.headline} {report.causal_explanation}",
        outcome=report.outcome, evidence_references=sorted(r for r in refs if r in valid), remediation=passports)
