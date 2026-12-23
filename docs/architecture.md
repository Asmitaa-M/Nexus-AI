# Architecture

## Workflow (LangGraph; sequential fallback uses the same node functions)
| Stage (trace `stage`) | Component | Deterministic? | Notes |
|---|---|---|---|
| signal_validation | SignalDetector (`classifier.validate_signal`) | yes | Pydantic validation; clean `ValueError` on bad input |
| classification | IncidentClassifier | yes | weighted keyword/evidence model; returns `unknown` below a threshold; refined by evidence and finally by the diagnosis |
| planning | InvestigationPlanner | yes | records plan; collection is broad because class is not trusted yet |
| evidence_collection | EvidenceCollector ×7 (parallel) | yes | one node per source; every adapter reports `ok/empty/unavailable/not_configured/error`; unqueried sources are never faked |
| evidence_merge | merge/dedupe/redact | yes | deterministic evidence IDs `EV-<SRC>-<sha1[:8]>`; exact duplicates merged |
| timeline | TimelineReconstructor | yes | UTC normalisation, sort, collapse repeats, phases (change/onset/propagation/recovery), undated evidence reported |
| causal_graph | DependencyGraphBuilder (NetworkX) | yes | built from evidence only; edges carry evidence IDs and an `inferred` flag |
| hypothesis_generation | HypothesisGenerator | yes | evidence-matched mechanisms from `mechanisms.py` (general taxonomy, not incident answers) |
| evidence_validation | EvidenceValidator | yes | contradictions, gaps, transparent score |
| challenger | HypothesisChallenger | yes (+LLM narrative) | independent checks from raw evidence + graph; may overturn the leader |
| root_cause | RootCauseAnalyzer | yes (+LLM narrative) | `DIAGNOSIS` or `INSUFFICIENT_EVIDENCE`; report validator drops unsupported claims |
| remediation | RemediationAdvisor | yes | passports from per-mechanism templates |
| approval_package | ApprovalPackageGenerator | yes | evidence references validated against the evidence set |

Why LangGraph: parallel fan-out/join of the seven collectors is native; installs cleanly on Windows. The sequential engine exists as a fallback and as a cross-check (`test_langgraph_and_sequential_engines_agree`).

## Scoring (ranking score 0–100, not a probability)
relevance 30 (share of observed symptom groups the mechanism explains) · temporal precedence 20 (proximity-weighted; changes must precede first symptom and be dependency-related) · dependency consistency 20 · corroboration 15 (distinct reliable source types) · signal coverage 10 · source reliability 5 · − contradictions (≤30) · − missing expected evidence (≤10) · − challenger penalties (≤40). A hypothesis with one supporting record is capped at 30.
Confidence categories: `STRONGLY_SUPPORTED` (score ≥ 65, margin ≥ 10, ≥ 2 reliable source types, small penalties) / `POSSIBLE` / `WEAK`. Outcome is `INSUFFICIENT_EVIDENCE` when the best score < 35, support is one record or one source type, or the top two (different cause) are within 5 points.

## Challenger checks
temporal order (change after first symptom) · stale change (> 90 min) · origin consistency (graph's earliest symptomatic upstream component) · scope mismatch (symptoms the hypothesis cannot explain) · propagation not observed · single-source support · low reliability · rival explains the earliest symptom. Each contender is challenged once when it reaches the lead, so the final leader has always faced a challenge.

## Data model
`Evidence(evidence_id, source_type, source_name, timestamp, entity, event_type, severity, content, metadata, reliability, collection_status, origin, redaction_count, injection_flagged)`; full contracts in `app/schemas/models.py`.

## Persistence
SQLite (`NEXUS_DB_PATH`) holds NEXUS AI's own records only: `investigations`, `approvals` (label per passport), `audit`. It never connects to investigated systems.

## Interfaces
FastAPI `/api/*` (no execution endpoints; only `POST` for running investigations and recording approvals) and a Streamlit dashboard sharing `app/core/service.py`.
