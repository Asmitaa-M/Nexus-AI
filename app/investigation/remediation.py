"""RemediationAdvisor: builds Remediation Passports. RECOMMENDATIONS ONLY. Nothing here can execute anything."""
from __future__ import annotations

from dataclasses import dataclass

from app.schemas.models import Confidence, Hypothesis, RemediationPassport, RootCauseReport

READ_ONLY_PERMS = ["roles/logging.viewer", "roles/monitoring.viewer", "roles/cloudasset.viewer"]


@dataclass(frozen=True)
class Template:
    action: str
    impact: str
    side_effects: tuple[str, ...]
    risk: str
    permissions: tuple[str, ...]
    preconditions: tuple[str, ...]
    validation: tuple[str, ...]
    rollback: tuple[str, ...]


T = Template
TEMPLATES: dict[str, Template] = {
    "schema_mismatch": T(
        "Review the recent schema/contract change on {c}; decide whether to restore the previous schema, add a compatible alias/mapping, or update the consumers.",
        "Restores consumer compatibility so failed loads can be retried.",
        ("Reverting may break producers that already adopted the new schema", "Backfill of rejected records may be required"),
        "medium", ("Schema/config owner rights on the producer (exercised by a human, not NEXUS AI)",),
        ("Producer and consumer owners agree on the target schema", "A sample of rejected records is preserved for replay"),
        ("Run the contract/schema validation against a staging sample", "Confirm consumer error rate returns to baseline", "Replay one failed batch in a non-production environment"),
        ("Keep the previous schema version/definition available", "Re-apply the new schema if the revert causes producer errors")),
    "sql_transformation_error": T(
        "Review the most recent SQL/transformation change affecting {c}; test the failing query against a copy of the data.",
        "Removes the failing transformation step.", ("A revert may drop recently added logic",), "low",
        ("Read access to query history and repository",), ("Failing query text is captured",),
        ("Dry-run the corrected query", "Compare row counts to the previous successful run"), ("Restore the previous query/view version from version control",)),
    "bad_deployment": T(
        "Review the recent deployment to {c}; consider a controlled rollback to the previous release or a hotfix after code review.",
        "Removes the suspected defect and restores error rates.",
        ("Rolling back removes features shipped in the release", "Data written by the new version may need compatibility checks"),
        "medium", ("Deployer rights on {c} (exercised by a human, not NEXUS AI)",),
        ("Previous release artifact is available and was healthy", "Database migrations in the release are backward compatible"),
        ("Canary the rollback to a small traffic share", "Confirm error rate and latency return to baseline", "Check logs for the exception signature"),
        ("Redeploy the current version if the rollback worsens health", "Keep the canary split until metrics are stable")),
    "config_change": T(
        "Review the recent configuration change on {c}; compare to the prior value and assess restoring it.",
        "Returns the resource to its last known-good configuration.", ("Reverting may undo an intentional change (cost, security, capacity)",), "medium",
        ("Configuration/admin rights on {c} (exercised by a human)",), ("The change author confirms intent",),
        ("Diff current versus previous configuration", "Watch the affected metrics for recovery"), ("Re-apply the changed value from the change record",)),
    "auth_permission": T(
        "Review the recent IAM/credential change affecting {c}; verify whether the identity should retain the denied permission and restore the minimum required role if so.",
        "Restores access for the affected workload.", ("Over-broad restoration could violate least privilege", "Access previously revoked on purpose could be re-opened"), "high",
        ("IAM admin rights (exercised by a human, not NEXUS AI)",), ("Security owner approves the exact role and scope", "Reason for the original change is understood"),
        ("Use the policy troubleshooter/simulator to confirm the identity can perform the denied operation", "Confirm denied-access errors stop"), ("Remove the added binding and restore the previous policy version",)),
    "rate_limit": T(
        "Investigate request volume and retry behaviour towards the throttled dependency from {c}; consider backoff/jitter, request batching or requesting a higher quota.",
        "Reduces throttling and failed calls.", ("Backoff increases latency for some requests", "Quota increases may add cost"), "low",
        ("Quota admin rights if a quota request is made",), ("Throttling responses and caller request rates are confirmed",),
        ("Monitor 429 rate and dependency latency after the change", "Load-test in staging"), ("Restore previous retry/backoff settings",)),
    "external_dependency_outage": T(
        "Check the provider status page and contact the vendor; evaluate enabling degraded-mode, caching or failover for {c}.",
        "Limits customer impact while the dependency recovers.", ("Degraded mode may serve stale data",), "low",
        ("None for investigation",), ("Vendor status is verified",), ("Confirm dependency success rate recovers",), ("Disable the degraded mode when the dependency is healthy",)),
    "network_connectivity": T(
        "Review the recent network/firewall/routing change relevant to {c}; verify the intended path is allowed and consider restoring the previous rule.",
        "Restores connectivity to the dependency.", ("Re-opening a rule can widen network exposure", "Rule changes can affect other workloads"), "high",
        ("Network admin rights (exercised by a human, not NEXUS AI)",), ("Network owner reviews the rule and its original purpose",),
        ("Use connectivity tests to verify the path", "Confirm timeouts stop"), ("Revert to the rule set captured before the change",)),
    "connection_pool_exhaustion": T(
        "Inspect connection usage on {c}; review pool sizes, leaked connections and recent traffic or deployment changes.",
        "Frees connection capacity.", ("Raising limits increases database memory use",), "medium",
        ("Database admin rights if limits are changed",), ("Current connection count and limit are captured",),
        ("Watch connection-count metrics", "Confirm acquire errors stop"), ("Restore previous pool/limit settings",)),
    "resource_exhaustion": T(
        "Investigate saturation on {c} (disk, memory or CPU); consider freeing space, adjusting retention or resizing after review.",
        "Restores headroom so writes/processing resume.", ("Deleting data or reducing retention loses history", "Resizing may add cost"), "medium",
        ("Compute/storage admin rights (exercised by a human)",), ("Data to be removed is confirmed expendable", "A backup exists if data will be deleted"),
        ("Confirm utilisation drops below alert thresholds", "Confirm failed writes recover"), ("Restore previous retention/size settings",)),
    "dependency_degradation": T(
        "Investigate the degraded dependency {c} (slow queries, replica lag, failover or saturation) and its recent load and changes.",
        "Identifies whether the dependency is a cause or a bystander.", ("Query tuning or failover tests can add load",), "low",
        ("Read access to database/dependency metrics and query insights",), ("Dependency metrics and slow-query logs are captured",),
        ("Compare dependency latency/saturation with the incident window", "Confirm whether the signalling service recovers when the dependency does"),
        ("Not applicable for read-only investigation; revert any tuning change from version control",)),
    "data_quality_anomaly": T(
        "Investigate the upstream data source feeding {c}; quarantine suspect batches and validate row counts/null rates.",
        "Prevents bad data reaching consumers.", ("Quarantining delays downstream freshness",), "low",
        ("Read access to the source data",), ("Source owner is informed",), ("Compare row count and null rate to the baseline",), ("Release quarantined batches once validated",)),
}


def build_passports(report: RootCauseReport, hyps: list[Hypothesis]) -> list[RemediationPassport]:
    out: list[RemediationPassport] = []
    if report.outcome != "DIAGNOSIS" or not hyps:
        # Insufficient evidence: the only safe recommendation is to collect more information (read-only).
        ev_ids = sorted({i for s in report.possible + report.confirmed_facts for i in s.evidence_ids})[:10]
        out.append(RemediationPassport(
            passport_id="RP-1", action="Collect the missing evidence listed in the report before attempting any remediation.",
            addresses_hypothesis="none", root_cause="Not established (INSUFFICIENT_EVIDENCE)",
            rationale="No hypothesis is defensible yet; acting without a diagnosis risks making the incident worse.",
            supporting_evidence_ids=ev_ids, expected_impact="Enables a defensible diagnosis.",
            potential_side_effects=["None: read-only investigation."], risk_level="low", required_permissions=READ_ONLY_PERMS,
            preconditions=["Access to additional logs/metrics/change history"],
            validation_steps=["Re-run the investigation with the new evidence"], rollback_plan=["Not applicable (no change is made)."]))
        return out
    n = 0
    for h in hyps:
        if h.hypothesis_id != report.top_hypothesis_id and not (h.confidence == Confidence.POSSIBLE and h.rank == 2):
            continue
        t = TEMPLATES.get(h.mechanism_id)
        if t is None:
            continue
        n += 1
        primary = h.hypothesis_id == report.top_hypothesis_id
        out.append(RemediationPassport(
            passport_id=f"RP-{n}", action=t.action.format(c=h.component) + ("" if primary else " (Secondary: only if the leading hypothesis is disproved.)"),
            addresses_hypothesis=h.hypothesis_id, root_cause=h.statement,
            rationale=f"Addresses {h.hypothesis_id} (rank {h.rank}, ranking score {h.score}, confidence {h.confidence.value}).",
            supporting_evidence_ids=h.supporting_ids, expected_impact=t.impact, potential_side_effects=list(t.side_effects),
            risk_level=t.risk if primary else "medium" if t.risk == "low" else t.risk,
            required_permissions=[p.format(c=h.component) for p in t.permissions], preconditions=list(t.preconditions),
            validation_steps=list(t.validation), rollback_plan=list(t.rollback)))
    return out
