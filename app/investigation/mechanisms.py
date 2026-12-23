"""General-purpose catalog of failure mechanisms.

This is domain knowledge ("what does a schema mismatch / permission change / rate limit typically look like"),
NOT a mapping from sample incidents to answers. A mechanism only becomes a hypothesis when retrieved evidence
matches it, and is then scored against evidence, timing, and the dependency graph.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Mechanism:
    id: str
    category: str  # incident class
    title: str
    symptom_patterns: tuple[tuple[str, float], ...]
    change_patterns: tuple[str, ...] = ()
    requires_change: bool = False
    change_event_types: tuple[str, ...] = ("config_change", "deployment", "commit")
    contradict_metrics: tuple[str, ...] = ()  # metric names which, if NORMAL, argue against this mechanism
    contradict_log_patterns: tuple[str, ...] = ()
    # (description, source_type, regex or None) expected corroboration; absent items become evidence gaps
    expected: tuple[tuple[str, str, str | None], ...] = ()
    anomaly_metric_patterns: tuple[str, ...] = ()  # metric anomalies that count as symptoms of this mechanism


MECHANISMS: tuple[Mechanism, ...] = (
    Mechanism(
        "schema_mismatch", "schema_contract_violation", "a schema or data-contract change broke consumers of the data",
        ((r"schema", 1.5), (r"(column|field)[^.]{0,40}(not found|missing|does not exist|unknown)", 2.0),
         (r"type mismatch|incompatible type|cannot (cast|convert)|invalid (type|value) for", 1.5), (r"contract (violation|check)|validation failed", 1.5)),
        change_patterns=(r"schema|\bcolumns?\b|\bfields?\b|\brename|\bcontract|migration|alter table|\bddl\b|export format",),
        expected=(("a schema/contract change record near onset", "config", r"schema|column|field|rename|contract|format"),
                  ("an error naming the missing or mismatched field", "log", r"field|column|schema")),
    ),
    Mechanism(
        "sql_transformation_error", "sql_transformation_failure", "a SQL or transformation defect caused query failures",
        ((r"syntax error|invalid query|unrecognized name|division by zero|query failed|resources exceeded|ambiguous column", 2.0), (r"\bsql\b|bigquery|dbt model", 0.8)),
        change_patterns=(r"\bsql\b|\bdbt\b|\bviews?\b|transformation|\bquer(y|ies)\b",),
        expected=(("a change to SQL/transformation code", "repository", r"sql|dbt|query|view|transform"),),
    ),
    Mechanism(
        "bad_deployment", "application_defect", "a recent deployment introduced a defect",
        ((r"exception|traceback|nullpointer|null pointer|npe\b|panic|unhandled|segfault|stack ?trace|attributeerror|keyerror|crashloop|regression", 2.0),
         (r"error rate|5xx|\b500\b", 0.8)),
        change_patterns=(r".",), change_event_types=("deployment",), requires_change=True,
        expected=(("an error log originating from the deployed component after the deployment", "log", r"exception|error|panic|traceback"),
                  ("a code change record (commit) for the deployed component", "repository", None)),
    ),
    Mechanism(
        "config_change", "infrastructure_config_change", "a configuration or infrastructure change altered behaviour",
        ((r"misconfig|invalid config|unknown (setting|flag|option)|disabled|limit exceeded|quota|retention|capacity", 1.2),),
        change_patterns=(r".",), change_event_types=("config_change",), requires_change=True,
        expected=(("an error or metric symptom on a component affected by the changed resource", "log", None),),
    ),
    Mechanism(
        "auth_permission", "auth_failure", "an identity or permission change denied access",
        ((r"permission[_ ]denied|\b403\b|forbidden|unauthori[sz]ed|\b401\b|access denied|does not have|invalid (credentials|grant)|token (expired|invalid)", 2.5),),
        change_patterns=(r"\biam\b|\broles?\b|permission|service account|\bpolic(y|ies)\b|\bbinding|credential|key rotat|\bsecrets?\b",),
        expected=(("an IAM/credential change record near onset", "config", r"\biam\b|\broles?\b|permission|service account|\bpolic(y|ies)\b|\bbinding|credential"),
                  ("a denied-access error naming the identity or resource", "log", r"denied|forbidden|unauthori")),
    ),
    Mechanism(
        "rate_limit", "api_dependency_failure", "a rate limit or quota on an API dependency throttled requests",
        ((r"\b429\b|rate.?limit|too many requests|quota (exceeded|exhausted)|retry-after|throttl", 2.5),),
        change_patterns=(r"traffic|campaign|\bretr(y|ies)|backoff|\brate\b|\bquota",),
        contradict_log_patterns=(),
        expected=(("a request-volume increase or retry behaviour change", "metric", r"request|rps|traffic|qps"),
                  ("responses from the dependency indicating throttling", "log", r"429|rate|throttl|retry-after")),
        anomaly_metric_patterns=(r"request|rps|qps|traffic",),
    ),
    Mechanism(
        "external_dependency_outage", "api_dependency_failure", "an upstream or external dependency became unavailable",
        ((r"\b50[234]\b|bad gateway|service unavailable|gateway time-?out|upstream (error|unavailable|timeout)|dependency (failed|unavailable)|circuit breaker open", 2.0),),
        expected=(("a status report or errors from the dependency itself", "log", r"50[234]|unavailable|upstream"),),
        anomaly_metric_patterns=(r"fail|error|5xx",),
    ),
    Mechanism(
        "network_connectivity", "network_connectivity", "a network path to a dependency was interrupted",
        ((r"timed? ?out|connection (refused|reset|timed)|unreachable|no route|name resolution|dns|i/o timeout|econn|etimedout|deadline exceeded", 2.2),),
        change_patterns=(r"firewall|\bvpc\b|\broutes?\b|\bsubnet|\bnetwork|\bdns\b|\bnat\b|peering|\bports?\b|ingress|egress",),
        contradict_log_patterns=(r"connected successfully|connection established|health check (passed|ok)",),
        expected=(("a network/firewall/routing change record near onset", "config", r"firewall|\bvpc\b|\broutes?\b|\bsubnet|\bnetwork|\bdns\b|\bports?\b|ingress|egress"),
                  ("connection timeout errors from the dependent component", "log", r"time|refused|unreachable")),
        anomaly_metric_patterns=(r"fail|error|5xx",),
    ),
    Mechanism(
        "connection_pool_exhaustion", "gcp_service_degradation", "a database or service ran out of connections",
        ((r"too many connections|pool (exhausted|is full)|max_connections|remaining connection slots|connection pool|cannot acquire connection", 2.5),),
        contradict_metrics=("connections", "db_connections", "pool_utilization", "active_connections"),
        expected=(("a connection-count metric approaching the limit", "metric", r"connection|pool"),),
        anomaly_metric_patterns=(r"connection|pool",),
    ),
    Mechanism(
        "resource_exhaustion", "gcp_service_degradation", "a compute, memory or storage resource was exhausted",
        ((r"out of memory|oom|no space left|disk (is )?full|cpu throttl|memory pressure|resource exhausted|evicted|ENOSPC|write failed", 2.3),),
        change_patterns=(r"retention|rotation|capacity|\bdisk|\bmemory|\blimits?\b|autoscal|instance type|machine type",),
        contradict_metrics=("cpu_util", "cpu", "memory_util", "memory", "disk_util", "disk_used_pct", "disk"),
        expected=(("a utilisation metric showing saturation", "metric", r"cpu|mem|disk"),),
        anomaly_metric_patterns=(r"cpu|mem|disk",),
    ),
    Mechanism(
        "data_quality_anomaly", "data_quality_anomaly", "upstream data volume or quality changed abnormally",
        ((r"null (rate|values?)|duplicate|row count|freshness|late data|stale|zero rows|empty (file|batch)|unexpected distribution|volume (drop|spike)", 2.0),),
        expected=(("a row-count or freshness metric anomaly", "metric", r"row|freshness|volume|lag"),),
        anomaly_metric_patterns=(r"row|freshness|null|volume",),
    ),
    Mechanism(
        "dependency_degradation", "gcp_service_degradation", "a dependency (database, cache, queue) degraded before or during the incident",
        ((r"slow quer(y|ies)|replica lag|degraded|high (latency|load)|failover|lock wait|deadlock|saturat", 1.8),),
        expected=(("a latency or saturation metric anomaly on the dependency", "metric", r"latency|lag|cpu|util|connection"),),
        anomaly_metric_patterns=(r"latency|lag",),
    ),
)

MECHANISM_BY_ID = {m.id: m for m in MECHANISMS}
