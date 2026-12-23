"""Held-out scenarios (data/holdout/). Written AFTER the engine was tuned on data/scenarios and NOT used for tuning.
Run: python scripts/generate_holdout.py   (labels: tests/e2e/holdout_labels.json)"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scripts.generate_scenarios as g  # noqa: E402
from scripts.generate_scenarios import Scenario, res  # noqa: E402

g.OUT = Path(__file__).resolve().parent.parent / "data" / "holdout"


def sig(i, title, svc, at, metric=None, val=None, base=None, desc=""):
    return {"signal_id": f"SIG-H{i}", "title": title, "description": desc, "service": svc, "observed_at": at, "metric": metric, "observed_value": val, "baseline_value": base}


def h1() -> Scenario:
    s = Scenario("h1_sql_transform", "Revenue dashboard stale", "dbt run failing", sig(1, "daily_revenue dashboard stale; dbt run failing", "dbt-runner", "2026-04-02T06:30:00Z"), 11)
    S, E = "2026-04-02T03:00:00Z", "2026-04-02T07:00:00Z"
    s.resources = [res("dbt-runner", "pipeline", ["bq-analytics"]), res("bq-analytics", "bigquery", []), res("revenue-dashboard", "service", ["dbt-runner"])]
    s.repo.append({"timestamp": "2026-04-02T05:20:00Z", "repo": "dbt-runner", "sha": "5d2f8a1c77", "author": "analyst-lee", "service": "dbt-runner", "message": "Rename net_amt to net_amount in revenue model", "files_changed": ["models/revenue/daily_revenue.sql"]})
    s.burst("2026-04-02T06:00:00Z", "2026-04-02T06:28:00Z", 300, "dbt-runner", "ERROR", ["Query failed: Unrecognized name: net_amt at [14:7] in model daily_revenue", "dbt run finished with 1 error: model daily_revenue SQL compilation error"])
    s.background(S, E, ["dbt-runner", "bq-analytics"], 20)
    s.series("dbt-runner", "models_failed", S, E, 0.0, 0.02, shift=("2026-04-02T06:00:00Z", None, 1))
    s.series("bq-analytics", "slot_util", S, E, 55, 3)
    return s


def h2() -> Scenario:
    s = Scenario("h2_connection_pool", "Billing API slow", "connection slots", sig(2, "billing-api requests timing out under load", "billing-api", "2026-04-04T11:20:00Z", "latency_p95_ms", 6000, 250), 22)
    S, E = "2026-04-04T08:00:00Z", "2026-04-04T12:00:00Z"
    s.resources = [res("billing-api", "service", ["billing-db"]), res("billing-db", "cloud_sql", [])]
    s.burst("2026-04-04T11:05:00Z", "2026-04-04T11:40:00Z", 25, "billing-db", "ERROR", ["FATAL: remaining connection slots are reserved for non-replication superuser connections", "too many connections for role billing_app"])
    s.burst("2026-04-04T11:06:00Z", "2026-04-04T11:40:00Z", 30, "billing-api", "ERROR", ["cannot acquire connection from pool: pool exhausted after 30000ms"])
    s.background(S, E, ["billing-api", "billing-db"], 20)
    s.series("billing-db", "active_connections", S, E, 80, 4, ramp=("2026-04-04T10:30:00Z", "2026-04-04T11:05:00Z", 80, 200))
    s.series("billing-api", "latency_p95_ms", S, E, 250, 20, shift=("2026-04-04T11:06:00Z", None, 6000))
    s.series("billing-db", "cpu_util", S, E, 35, 3)
    return s


def h3() -> Scenario:
    s = Scenario("h3_external_outage", "Emails not sending", "smtp relay down", sig(3, "notify-service email delivery failing", "notify-service", "2026-04-06T09:15:00Z", "delivery_failures", 100, 0), 33)
    S, E = "2026-04-06T07:00:00Z", "2026-04-06T10:00:00Z"
    s.resources = [res("notify-service", "service", ["smtp-relay-ext", "notify-queue"]), res("smtp-relay-ext", "external_api", []), res("notify-queue", "pubsub", [])]
    s.burst("2026-04-06T09:02:00Z", "2026-04-06T09:20:00Z", 20, "notify-service", "ERROR", ["502 Bad Gateway from smtp-relay-ext while sending message", "circuit breaker open for smtp-relay-ext; failing fast"])
    s.log("2026-04-06T09:01:00Z", "smtp-relay-ext", "ERROR", "upstream unavailable: regional incident reported on provider status page", source="vendor-status-feed")
    s.background(S, E, ["notify-service", "notify-queue"], 20)
    s.series("notify-service", "delivery_failures", S, E, 0.2, 0.1, shift=("2026-04-06T09:02:00Z", None, 100))
    s.series("notify-service", "cpu_util", S, E, 25, 2)
    return s


def h4() -> Scenario:
    s = Scenario("h4_data_quality", "Feature store stale", "row count drop", sig(4, "feature-pipeline output row count dropped 90%", "feature-pipeline", "2026-04-08T05:40:00Z", "feature_rows", 4800, 48000), 44)
    S, E = "2026-04-08T02:00:00Z", "2026-04-08T06:30:00Z"
    s.resources = [res("feature-pipeline", "pipeline", ["events-ingest"]), res("events-ingest", "pubsub", [])]
    s.burst("2026-04-08T05:15:00Z", "2026-04-08T05:35:00Z", 120, "feature-pipeline", "WARNING", ["row count dropped: 4800 vs 48000 expected for partition 2026-04-08", "null rate 0.62 for column user_age exceeds threshold 0.05"])
    s.background(S, E, ["feature-pipeline", "events-ingest"], 20)
    s.series("feature-pipeline", "feature_rows", S, E, 48000, 900, shift=("2026-04-08T05:10:00Z", None, 4800))
    s.series("feature-pipeline", "cpu_util", S, E, 40, 3)
    return s


def h5() -> Scenario:
    s = Scenario("h5_novel_tls", "Mesh handshakes failing", "certificate problem the catalog does not cover", sig(5, "payments-mesh calls failing with handshake errors", "payments-gw", "2026-04-10T13:05:00Z"), 55)
    S, E = "2026-04-10T11:00:00Z", "2026-04-10T13:30:00Z"
    s.resources = [res("payments-gw", "service", ["ledger-svc"]), res("ledger-svc", "service", [])]
    s.burst("2026-04-10T13:00:00Z", "2026-04-10T13:20:00Z", 20, "payments-gw", "ERROR", ["x509: certificate has expired or is not yet valid calling ledger-svc", "handshake failure establishing mutual session"])
    s.background(S, E, ["payments-gw", "ledger-svc"], 20)
    s.series("payments-gw", "error_rate", S, E, 0.4, 0.1, shift=("2026-04-10T13:00:00Z", None, 35))
    return s


def h6() -> Scenario:
    s = Scenario("h6_auth_rephrased", "Export job denied", "IAM change with different phrasing", sig(6, "exports-worker cannot list objects", "exports-worker", "2026-04-12T04:20:00Z", "job_failures", 4, 0), 66)
    S, E = "2026-04-12T01:00:00Z", "2026-04-12T05:00:00Z"
    sa = "sa-exports@datalake-prod.iam.gserviceaccount.com"
    s.resources = [res("exports-worker", "job", ["datalake-bucket", "sa-exports"]), res("datalake-bucket", "gcs", []), res("sa-exports", "service_account", [])]
    s.config.append({"timestamp": "2026-04-12T04:05:00Z", "resource": "sa-exports", "change_type": "iam_binding_removed", "actor": "platform-bot", "description": f"Binding removed for {sa}: roles/storage.objectViewer on project datalake-prod."})
    s.burst("2026-04-12T04:07:00Z", "2026-04-12T04:19:00Z", 120, "exports-worker", "ERROR", ["Request failed with status 403 (AccessDenied): caller is not authorized to perform storage.objects.list on datalake-bucket"])
    s.background(S, E, ["exports-worker", "datalake-bucket"], 20)
    s.series("exports-worker", "job_failures", S, E, 0.05, 0.03, shift=("2026-04-12T04:07:00Z", None, 4))
    return s


def h7() -> Scenario:
    s = Scenario("h7_deploy_memory", "Cart crash loops", "memory leak after release", sig(7, "cart-service pods crash looping; checkout errors", "cart-service", "2026-04-14T16:40:00Z", "restarts", 25, 0), 77)
    S, E = "2026-04-14T13:00:00Z", "2026-04-14T17:00:00Z"
    s.resources = [res("cart-service", "service", ["session-store"]), res("session-store", "memorystore", [])]
    s.deployments.append({"timestamp": "2026-04-14T15:50:00Z", "service": "cart-service", "version": "9.3.0", "previous_version": "9.2.4", "status": "success", "author": "ci", "description": "Enable item recommendations cache."})
    s.repo.append({"timestamp": "2026-04-14T15:20:00Z", "repo": "cart-service", "sha": "ab12cd34ef", "author": "dev-noor", "service": "cart-service", "message": "Cache recommendations in process memory", "files_changed": ["src/recs.go"]})
    s.burst("2026-04-14T16:20:00Z", "2026-04-14T16:40:00Z", 45, "cart-service", "ERROR", ["container OOMKilled: memory limit 512Mi exceeded", "CrashLoopBackOff: back-off restarting failed container"])
    s.background(S, E, ["cart-service", "session-store"], 20)
    s.series("cart-service", "restarts", S, E, 0.0, 0.02, shift=("2026-04-14T16:20:00Z", None, 25))
    s.series("session-store", "memory_util", S, E, 48, 2)
    return s


if __name__ == "__main__":
    g.OUT.mkdir(parents=True, exist_ok=True)
    for fn in (h1, h2, h3, h4, h5, h6, h7):
        sc = fn(); sc.save(); print("wrote", sc.sid)
