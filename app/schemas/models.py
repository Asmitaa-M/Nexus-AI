"""Pydantic data contracts shared by every NEXUS AI component."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class Severity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


SEVERITY_ORDER = {s: i for i, s in enumerate(Severity)}


class CollectionStatus(str, Enum):
    OK = "ok"
    EMPTY = "empty"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"
    ERROR = "error"


class DataOrigin(str, Enum):
    LOCAL_SIMULATED = "local_simulated"
    UPLOADED = "uploaded"
    GCP_READONLY = "gcp_readonly"


class Confidence(str, Enum):
    CONFIRMED_FACT = "confirmed_fact"
    STRONGLY_SUPPORTED = "strongly_supported"
    POSSIBLE = "possible"
    WEAK = "weak"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


# --------------------------------------------------------------------------- evidence
class Evidence(BaseModel):
    evidence_id: str
    source_type: str  # log | metric | deployment | config | repository | ticket | cloud_resource
    source_name: str
    timestamp: datetime | None = None
    entity: str = "unknown"
    event_type: str = "event"
    severity: Severity = Severity.INFO
    content: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    reliability: float = Field(0.7, ge=0.0, le=1.0)
    collection_status: CollectionStatus = CollectionStatus.OK
    origin: DataOrigin = DataOrigin.LOCAL_SIMULATED
    redaction_count: int = 0
    injection_flagged: bool = False


class SourceQueryResult(BaseModel):
    """What happened when one adapter was queried (never pretend an unqueried source returned data)."""

    source_type: str
    adapter: str
    status: CollectionStatus
    evidence_count: int = 0
    message: str = ""
    origin: DataOrigin = DataOrigin.LOCAL_SIMULATED


# --------------------------------------------------------------------------- signal / classification
class Signal(BaseModel):
    signal_id: str = "SIG-ADHOC"
    title: str
    description: str = ""
    service: str
    observed_at: datetime
    metric: str | None = None
    observed_value: float | None = None
    baseline_value: float | None = None

    @field_validator("title", "service")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("must not be empty")
        return v


class Classification(BaseModel):
    incident_class: str
    candidate_classes: list[tuple[str, float]] = Field(default_factory=list)
    severity: Severity = Severity.MEDIUM
    rationale: str = ""
    is_unknown: bool = False


# --------------------------------------------------------------------------- timeline & graph
class TimelineEvent(BaseModel):
    event_id: str
    timestamp: datetime
    entity: str
    kind: str
    severity: Severity
    summary: str
    evidence_id: str
    phase: str = "unknown"  # pre-incident | change | onset | propagation | recovery


class GraphNode(BaseModel):
    id: str
    type: str  # signal|service|resource|event|evidence|hypothesis
    label: str
    attrs: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    source: str
    target: str
    relation: str  # depends_on | temporal_precedes | supports | contradicts | observed_in | affects | explains
    inferred: bool = False
    evidence_ids: list[str] = Field(default_factory=list)
    note: str = ""


class GraphSnapshot(BaseModel):
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    suspected_origin: str | None = None
    affected_components: list[str] = Field(default_factory=list)
    propagation_paths: list[list[str]] = Field(default_factory=list)


# --------------------------------------------------------------------------- hypotheses
class Hypothesis(BaseModel):
    hypothesis_id: str
    mechanism_id: str
    category: str
    component: str
    statement: str
    supporting_ids: list[str] = Field(default_factory=list)
    contradicting_ids: list[str] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    score: float = 0.0
    confidence: Confidence = Confidence.WEAK
    rank: int = 0
    status: str = "candidate"  # candidate | leading | rejected | alternative
    challenger_notes: list[str] = Field(default_factory=list)


class ChallengeFinding(BaseModel):
    finding_id: str
    hypothesis_id: str
    check: str
    description: str
    evidence_ids: list[str] = Field(default_factory=list)
    penalty: float = 0.0


class ChallengeResult(BaseModel):
    leading_before: str | None
    leading_after: str | None
    leading_rejected: bool = False
    findings: list[ChallengeFinding] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    alternatives: list[str] = Field(default_factory=list)
    narrative: str = ""


# --------------------------------------------------------------------------- report / remediation
class Statement(BaseModel):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class RootCauseReport(BaseModel):
    outcome: str  # DIAGNOSIS | INSUFFICIENT_EVIDENCE
    incident_class: str
    headline: str
    top_hypothesis_id: str | None = None
    confidence: Confidence = Confidence.INSUFFICIENT_EVIDENCE
    causal_explanation: str = ""
    confirmed_facts: list[Statement] = Field(default_factory=list)
    strongly_supported: list[Statement] = Field(default_factory=list)
    possible: list[Statement] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    score_note: str = "Scores are transparent ranking scores, NOT calibrated probabilities."


class RemediationPassport(BaseModel):
    passport_id: str
    action: str
    addresses_hypothesis: str
    root_cause: str
    rationale: str
    supporting_evidence_ids: list[str]
    expected_impact: str
    potential_side_effects: list[str]
    risk_level: str  # low | medium | high
    required_permissions: list[str]
    preconditions: list[str]
    validation_steps: list[str]
    rollback_plan: list[str]
    approval_required: bool = True
    approval_status: str = "pending"  # pending | approved | rejected  (a label only; nothing executes)
    advisory_only: bool = True


class TraceStep(BaseModel):
    step_id: int = 0
    timestamp: datetime
    stage: str
    tool: str
    objective: str
    observation: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    hypothesis_changes: list[str] = Field(default_factory=list)
    decision: str = ""
    errors: list[str] = Field(default_factory=list)


class AuditEntry(BaseModel):
    timestamp: datetime
    investigation_id: str
    actor: str
    action: str
    detail: str = ""


class ApprovalPackage(BaseModel):
    investigation_id: str
    diagnosis_summary: str
    outcome: str
    evidence_references: list[str]
    remediation: list[RemediationPassport]
    approval_status: str = "pending"
    advisory_only: bool = True
    notice: str = (
        "ADVISORY ONLY. NEXUS AI cannot execute remediation. Approval changes a local record and nothing else."
    )


class RunMetadata(BaseModel):
    llm_provider: str
    llm_model: str | None = None
    llm_is_mock: bool = True
    llm_calls: int = 0
    llm_fallbacks: int = 0
    tool_calls: int = 0
    data_origins: list[str] = Field(default_factory=list)
    engine: str = "sequential"
    notes: list[str] = Field(default_factory=list)


class InvestigationResult(BaseModel):
    investigation_id: str
    created_at: datetime
    scenario_id: str | None = None
    status: str = "completed"  # completed | failed
    signal: Signal
    classification: Classification
    plan: list[str] = Field(default_factory=list)
    source_results: list[SourceQueryResult] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    timeline: list[TimelineEvent] = Field(default_factory=list)
    graph: GraphSnapshot = Field(default_factory=GraphSnapshot)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    challenge: ChallengeResult | None = None
    report: RootCauseReport | None = None
    remediation: list[RemediationPassport] = Field(default_factory=list)
    approval_package: ApprovalPackage | None = None
    trace: list[TraceStep] = Field(default_factory=list)
    metadata: RunMetadata
    errors: list[str] = Field(default_factory=list)
