"""GCP read-only adapter.

HONESTY NOTE: this adapter has NOT been exercised against a real GCP project in this repository.
It exposes only ``collect`` (read). It uses Cloud Logging's ``list_entries`` when the optional
``google-cloud-logging`` package AND Application Default Credentials AND ``GCP_PROJECT_ID`` exist.
Otherwise it reports NOT_CONFIGURED / UNAVAILABLE and returns nothing: it never fabricates data.

Recommended IAM (least privilege): roles/logging.viewer, roles/monitoring.viewer, roles/cloudasset.viewer.
Do NOT grant editor/owner roles.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.adapters.base import EvidenceAdapter
from app.core.normalize import normalize_record
from app.schemas.models import CollectionStatus, DataOrigin, Evidence, Signal, SourceQueryResult


class GcpLoggingReadOnlyAdapter(EvidenceAdapter):
    source_type, name = "log", "gcp-cloud-logging-readonly"
    origin = DataOrigin.GCP_READONLY

    def __init__(self, project_id: str = "", client: Any = None):
        self._project = project_id
        self._client = client  # injectable for tests (a fake read-only client)

    def is_configured(self) -> bool:
        return bool(self._project)

    def collect(self, signal: Signal) -> tuple[list[Evidence], SourceQueryResult]:
        def res(status: CollectionStatus, msg: str, n: int = 0) -> SourceQueryResult:
            return SourceQueryResult(source_type=self.source_type, adapter=self.name, status=status,
                                     message=msg, evidence_count=n, origin=self.origin)

        if not self._project:
            return [], res(CollectionStatus.NOT_CONFIGURED, "GCP_PROJECT_ID not set; GCP was NOT queried.")
        client = self._client
        if client is None:
            try:
                from google.cloud import logging as gcl  # type: ignore

                client = gcl.Client(project=self._project)
            except Exception as exc:  # missing package or credentials
                return [], res(CollectionStatus.UNAVAILABLE, f"google-cloud-logging/credentials unavailable ({type(exc).__name__}); GCP was NOT queried.")
        start = (signal.observed_at - timedelta(hours=6)).isoformat()
        end = (signal.observed_at + timedelta(hours=1)).isoformat()
        flt = f'severity>=WARNING AND timestamp>="{start}" AND timestamp<="{end}"'
        out: list[Evidence] = []
        try:
            for i, entry in enumerate(client.list_entries(filter_=flt, page_size=200)):
                if i >= 500:
                    break
                payload = getattr(entry, "payload", "")
                res_labels = getattr(getattr(entry, "resource", None), "labels", {}) or {}
                out.append(normalize_record(
                    source_type="log", source_name="gcp-cloud-logging", timestamp=getattr(entry, "timestamp", None),
                    entity=res_labels.get("service_name") or res_labels.get("instance_id") or "gcp-resource",
                    event_type="error_log", content=str(payload), severity=getattr(entry, "severity", "ERROR"),
                    origin=DataOrigin.GCP_READONLY))
        except Exception as exc:
            return [], res(CollectionStatus.ERROR, f"GCP query failed: {type(exc).__name__}")
        return out, res(CollectionStatus.OK if out else CollectionStatus.EMPTY, "queried Cloud Logging (read-only)", len(out))
