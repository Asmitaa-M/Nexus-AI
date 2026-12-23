"""Local (simulated / uploaded) read-only adapters. They parse an EvidenceBundle; they never write."""
from __future__ import annotations

import statistics
from datetime import datetime
from typing import Any

from app.adapters.base import EvidenceAdapter
from app.adapters.bundle import EvidenceBundle
from app.core.normalize import dedupe, normalize_record, parse_severity
from app.core.timeutil import iso, parse_timestamp
from app.schemas.models import CollectionStatus, DataOrigin, Evidence, Severity, Signal, SourceQueryResult


class _BundleAdapter(EvidenceAdapter):
    bundle_key = ""

    def __init__(self, bundle: EvidenceBundle):
        self._bundle = bundle
        self.origin = DataOrigin(bundle.origin)

    def _records(self) -> tuple[list[dict[str, Any]], str | None, CollectionStatus]:
        err = self._bundle.errors.get(self.bundle_key)
        if self.bundle_key not in self._bundle.records:
            if err:
                return [], err, CollectionStatus.ERROR
            return [], "no data file provided for this source", CollectionStatus.UNAVAILABLE
        return self._bundle.records[self.bundle_key], err, CollectionStatus.OK

    def _build(self, signal: Signal) -> list[Evidence]:  # pragma: no cover - overridden
        raise NotImplementedError

    def collect(self, signal: Signal) -> tuple[list[Evidence], SourceQueryResult]:
        recs, err, status = self._records()
        if status != CollectionStatus.OK:
            return [], SourceQueryResult(source_type=self.source_type, adapter=self.name, status=status,
                                         message=err or "", origin=self.origin)
        try:
            evidence, dropped = dedupe(self._build(signal))
        except Exception as exc:  # a broken source must not crash the investigation
            return [], SourceQueryResult(source_type=self.source_type, adapter=self.name,
                                         status=CollectionStatus.ERROR, message=f"adapter failure: {exc}",
                                         origin=self.origin)
        msg = err or ""
        if dropped:
            msg = (msg + f" {dropped} duplicate record(s) merged.").strip()
        st = CollectionStatus.OK if evidence else CollectionStatus.EMPTY
        return evidence, SourceQueryResult(source_type=self.source_type, adapter=self.name, status=st,
                                           evidence_count=len(evidence), message=msg, origin=self.origin)


class LogAdapter(_BundleAdapter):
    source_type, name, bundle_key = "log", "local-log-adapter", "logs"

    def _build(self, signal: Signal) -> list[Evidence]:
        out = []
        for r in self._bundle.records["logs"]:
            level = r.get("level") or r.get("severity") or "INFO"
            msg = r.get("message") or r.get("textPayload") or r.get("msg") or ""
            extra = {k: v for k, v in r.items() if k not in {"timestamp", "ts", "service", "level", "severity", "message", "msg", "textPayload"}}
            sev = parse_severity(level)
            out.append(normalize_record(
                source_type="log", source_name=str(r.get("source", "app-logs")),
                timestamp=r.get("timestamp") or r.get("ts"), entity=r.get("service") or r.get("entity"),
                event_type={Severity.INFO: "info_log", Severity.LOW: "warn_log"}.get(sev, "error_log"),
                content=msg, severity=sev, metadata=extra, origin=self.origin))
        return out


class DeploymentAdapter(_BundleAdapter):
    source_type, name, bundle_key = "deployment", "local-deployment-adapter", "deployments"

    def _build(self, signal: Signal) -> list[Evidence]:
        out = []
        for r in self._bundle.records["deployments"]:
            desc = f"Deployment of {r.get('service')} version {r.get('version')} status={r.get('status', 'unknown')}. {r.get('description', '')}".strip()
            out.append(normalize_record(
                source_type="deployment", source_name=str(r.get("pipeline", "deploy-history")),
                timestamp=r.get("timestamp"), entity=r.get("service"), event_type="deployment", content=desc,
                severity="info", metadata={k: r.get(k) for k in ("version", "status", "author", "previous_version") if k in r},
                origin=self.origin))
        return out


class ConfigAdapter(_BundleAdapter):
    source_type, name, bundle_key = "config", "local-config-adapter", "config"

    def _build(self, signal: Signal) -> list[Evidence]:
        out = []
        for r in self._bundle.records["config"]:
            desc = f"{r.get('change_type', 'change')} on {r.get('resource')}: {r.get('description', '')}".strip()
            meta = {k: r.get(k) for k in ("actor", "before", "after", "change_type") if k in r}
            out.append(normalize_record(
                source_type="config", source_name=str(r.get("source", "config-audit-log")), timestamp=r.get("timestamp"),
                entity=r.get("resource"), event_type="config_change", content=desc, severity="info",
                metadata=meta, origin=self.origin))
        return out


class RepositoryAdapter(_BundleAdapter):
    source_type, name, bundle_key = "repository", "local-repository-adapter", "repository"

    def _build(self, signal: Signal) -> list[Evidence]:
        out = []
        for r in self._bundle.records["repository"]:
            files = r.get("files_changed") or []
            content = f"Commit {str(r.get('sha', ''))[:8]} by {r.get('author', '?')}: {r.get('message', '')} Files: {', '.join(map(str, files))}"
            out.append(normalize_record(
                source_type="repository", source_name=str(r.get("repo", "repository")), timestamp=r.get("timestamp"),
                entity=r.get("service") or r.get("repo"), event_type="commit", content=content, severity="info",
                metadata={"sha": r.get("sha"), "files_changed": files}, origin=self.origin))
        return out


class TicketAdapter(_BundleAdapter):
    source_type, name, bundle_key = "ticket", "local-ticket-adapter", "tickets"

    def _build(self, signal: Signal) -> list[Evidence]:
        out = []
        for r in self._bundle.records["tickets"]:
            content = f"[{r.get('id', 'TICKET')}] {r.get('title', '')}. {r.get('description', '')}"
            out.append(normalize_record(
                source_type="ticket", source_name=str(r.get("tracker", "ticket-tracker")), timestamp=r.get("timestamp"),
                entity=r.get("service"), event_type="ticket", content=content, severity=r.get("severity", "info"),
                metadata={"ticket_id": r.get("id"), "status": r.get("status")}, origin=self.origin))
        return out


class CloudResourceAdapter(_BundleAdapter):
    source_type, name, bundle_key = "cloud_resource", "local-cloud-resource-adapter", "cloud_resources"

    def _build(self, signal: Signal) -> list[Evidence]:
        out = []
        for r in self._bundle.records["cloud_resources"]:
            deps = [str(d) for d in (r.get("depends_on") or [])]
            state = r.get("state", "unknown")
            content = f"Resource {r.get('name')} ({r.get('kind', 'resource')}) state={state}. Depends on: {', '.join(deps) or 'nothing recorded'}."
            if r.get("note"):
                content += f" {r['note']}"
            out.append(normalize_record(
                source_type="cloud_resource", source_name="resource-inventory", timestamp=r.get("timestamp") or r.get("state_since"),
                entity=r.get("name"), event_type="resource_inventory", content=content,
                severity="info" if state in ("healthy", "running", "ready", "active") else "medium",
                metadata={"kind": r.get("kind"), "depends_on": deps, "state": state}, origin=self.origin))
        return out


# ------------------------------------------------------------------------------------------ metrics
def detect_anomaly(points: list[tuple[datetime, float]], pre_cutoff: datetime | None) -> dict[str, Any] | None:
    """Robust (median/MAD) anomaly detection: >=3 consecutive points far outside the baseline band."""
    pts = sorted(points)
    if len(pts) < 8:
        return None
    # Baseline = earliest 35% of the series (assumes the window starts in a calm period; documented limitation).
    base = [v for _, v in pts[: max(5, int(len(pts) * 0.35))]]
    med = statistics.median(base)
    mad = statistics.median([abs(v - med) for v in base]) * 1.4826
    # Noise floor scaled to the whole series so zero-baseline counters (failures, restarts) don't flag noise as an anomaly.
    qs = statistics.quantiles([v for _, v in pts], n=20)
    scale_floor = 0.15 * (qs[-1] - qs[0])
    band = max(4 * mad, 0.3 * abs(med), scale_floor, 1e-6)
    streak: list[tuple[datetime, float]] = []
    onset = None
    for t, v in pts:
        if abs(v - med) > band:
            streak.append((t, v))
            if len(streak) >= 3 and onset is None:
                onset = streak[0][0]
        else:
            if onset is None:
                streak = []
    if onset is None:
        return None
    after = [v for t, v in pts if t >= onset]
    direction = "up" if statistics.mean(after) > med else "down"
    peak = max(after) if direction == "up" else min(after)
    tail = [v for _, v in pts[-3:]]
    recovered = all(abs(v - med) <= band for v in tail)
    return {"baseline_median": round(med, 3), "peak": round(peak, 3), "onset": onset, "direction": direction,
            "recovered": recovered, "ratio": round(peak / med, 2) if med else None}


class MetricAdapter(_BundleAdapter):
    source_type, name, bundle_key = "metric", "local-metric-adapter", "metrics"

    def _build(self, signal: Signal) -> list[Evidence]:
        series: dict[tuple[str, str], list[tuple[datetime, float]]] = {}
        skipped = 0
        for r in self._bundle.records["metrics"]:
            ts = parse_timestamp(r.get("timestamp"))
            try:
                val = float(r.get("value"))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                val = None
            if ts is None or val is None or val != val:
                skipped += 1
                continue
            series.setdefault((str(r.get("entity", "unknown")), str(r.get("metric", "metric"))), []).append((ts, val))
        out = []
        pre_cutoff = signal.observed_at
        from datetime import timedelta
        pre_cutoff = pre_cutoff - timedelta(minutes=20)
        for (entity, metric), pts in series.items():
            res = detect_anomaly(pts, pre_cutoff)
            if res:
                content = (f"{entity} {metric} moved {res['direction']} from baseline median {res['baseline_median']} "
                           f"to {res['peak']} starting {iso(res['onset'])}"
                           + ("; later returned to baseline." if res["recovered"] else "; still abnormal at end of data."))
                out.append(normalize_record(
                    source_type="metric", source_name="metrics-store", timestamp=res["onset"], entity=entity,
                    event_type="metric_anomaly", content=content, severity="high",
                    metadata={"metric": metric, "baseline_median": res["baseline_median"], "peak": res["peak"],
                              "direction": res["direction"], "recovered": res["recovered"], "ratio": res["ratio"]},
                    origin=self.origin))
                if res["recovered"]:
                    last = sorted(pts)[-1][0]
                    out.append(normalize_record(
                        source_type="metric", source_name="metrics-store", timestamp=last, entity=entity,
                        event_type="metric_recovery", content=f"{entity} {metric} back within baseline at end of data.",
                        severity="info", metadata={"metric": metric}, origin=self.origin))
            else:
                vals = [v for _, v in pts]
                last = sorted(pts)[-1][0]
                out.append(normalize_record(
                    source_type="metric", source_name="metrics-store", timestamp=last, entity=entity,
                    event_type="metric_normal",
                    content=f"{entity} {metric} stayed within its normal range (median {round(statistics.median(vals), 3)}, max {round(max(vals), 3)}).",
                    severity="info", metadata={"metric": metric, "max": max(vals)}, origin=self.origin))
        if skipped:
            self._bundle.errors.setdefault("metrics", f"partial: {skipped} unusable metric row(s) skipped")
        return out


def build_local_adapters(bundle: EvidenceBundle) -> list[EvidenceAdapter]:
    return [LogAdapter(bundle), MetricAdapter(bundle), DeploymentAdapter(bundle), ConfigAdapter(bundle),
            RepositoryAdapter(bundle), TicketAdapter(bundle), CloudResourceAdapter(bundle)]
