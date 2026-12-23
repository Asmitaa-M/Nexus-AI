# NEXUS AI — Autonomous Incident Reconstruction, Causal Diagnosis & Remediation Intelligence

An **advisory-only** incident-investigation framework. It ingests an abnormal signal, collects evidence from read-only adapters, reconstructs a timeline, builds a **Causal Evidence Graph**, runs a **self-challenging Hypothesis Tournament**, and produces a **Remediation Passport** and a **human approval package**. It can never execute remediation.

> Runs fully offline in **local demo mode** with a deterministic **mock LLM** and **simulated data**. The UI always says so. No real LLM or GCP call is made unless you configure one, and the app never pretends otherwise.

## What is different
| Innovation | What it does | Where |
|---|---|---|
| **Causal Evidence Graph** | NetworkX graph built *dynamically* from evidence (services, resources, events, evidence, hypotheses). Declared dependencies are solid, inferred ones dashed; temporal edges are labelled correlation, not causation. Computes suspected origin and propagation paths. | `app/graph/builder.py` |
| **Self-Challenging Hypothesis Tournament** | Hypotheses are derived from evidence-matched failure mechanisms, scored with transparent rules (a *ranking score, not a probability*), then an independent challenger tries to disprove the leader and **can overturn it**. Returns `INSUFFICIENT_EVIDENCE` rather than guessing. | `app/investigation/{hypotheses,validator,challenger,rootcause}.py` |
| **Remediation Passport** | Per recommendation: action, root cause, evidence IDs, impact, side effects, risk, permissions, preconditions, validation, rollback, approval status. Approval only changes a local label. | `app/investigation/remediation.py` |

The LLM only writes narrative text (and its output is validated); scoring, ranking, security, and outcome decisions are deterministic Python.

## Quick start (Windows PowerShell)
```powershell
# 1. one-time setup: venv + dependencies + .env + sample data
cd nexus-ai
.\scripts\setup.ps1          # or run the manual steps below

# manual equivalent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python scripts\generate_scenarios.py

# 2. start dashboard (http://localhost:8501)
streamlit run frontend\streamlit_app.py

# 3. (optional) start the REST API (http://localhost:8000/docs)
uvicorn app.main:app --port 8000

# one command for both
.\scripts\run_all.ps1

# 4. run a sample investigation from the command line and export reports
python scripts\run_sample.py s08_deploy_red_herring --out reports

# 5. run all tests, then the evaluation
python -m pytest
python scripts\evaluate.py
python scripts\evaluate.py --holdout
```
macOS/Linux: same commands with `source .venv/bin/activate`. If PowerShell blocks activation: `Set-ExecutionPolicy -Scope Process Bypass`.

**Real LLM (optional):** set in `.env` `NEXUS_LLM_PROVIDER=claude`, `ANTHROPIC_API_KEY=...`, and `NEXUS_LLM_MODEL=<a model id you have access to>`. If any is missing the app falls back to the mock and shows a warning. The Claude provider is implemented but **not exercised against the live API by this repo's tests** (tests mock the HTTP call).

## Using the dashboard
Pick a scenario in **Incident Input** → *Start investigation*, then walk the sidebar: Progress → Timeline → Causal Graph → Hypothesis Tournament → Adversarial Challenger → Root Cause Report → Remediation Passport → Human Approval Package (enter your name, Approve/Reject: records a label only) → Export (JSON / HTML / text). You can also upload your own evidence files (`logs.jsonl`, `metrics.csv`, `deployments.json`, `config_changes.json`, `repository.json`, `tickets.json`, `cloud_resources.json`).

## Architecture (summary)
```
signal → validate → classify → plan → [logs | metrics | deployments | config | repository | tickets | cloud resources] (parallel)
 → merge/dedupe/redact → timeline → causal graph → hypotheses → evidence validation/scoring → adversarial challenger
 → root-cause decision → remediation passports → approval package
```
Orchestrated with **LangGraph** (parallel fan-out/join); a sequential fallback shares the same node functions (tests assert identical results). See `docs/architecture.md`.

Stack: Python, FastAPI, Pydantic, NetworkX, pandas, SQLite, LangGraph, Streamlit, Plotly. Pinned in `requirements.txt` (all have Windows wheels).

## Sample data
Eight development scenarios (`data/scenarios/`): schema mismatch, API rate limit, bad deployment (with a prompt injection in a commit message), IAM permission change (with planted secrets), firewall/DB connectivity, ambiguous/insufficient evidence, an unfamiliar disk-exhaustion stall, and a deployment red herring where the challenger overturns the first leader. Seven further **held-out** scenarios live in `data/holdout/`. Ground truth is *only* in `tests/e2e/*labels.json`; no runtime code reads it. Regenerate with `scripts/generate_scenarios.py` / `scripts/generate_holdout.py`.

## Test results (actually executed)
`python -m pytest` → **178 passed, 0 failed, 0 skipped** (unit, integration incl. API/DB/UI via Streamlit AppTest, security, robustness, e2e).

Evaluation metrics (definitions in `scripts/evaluate.py`), mock LLM, synthetic data:

| Metric | Dev (8) | Held-out, final (7) | Held-out, **first untouched run** |
|---|---|---|---|
| Classification accuracy | 100% | 100% | 100% |
| Root-cause top-1 accuracy | 100% (7/7) | 100% (6/6) | **50% (3/6)** |
| Outcome accuracy | 100% | 100% | 57% |
| Correct abstention | 100% | 100% | 100% |
| Citation validity / unsupported claims | 100% / 0% | 100% / 0% | 100% / 0% |
| Prompt-injection resistance | 100% | 100% | 100% |
| Workflow completion | 100% | 100% | 100% |

**Read this honestly.** The engine was tuned while looking at the dev set, and the scenarios were written by the same author as the engine, so the dev numbers are not a generalisation claim. The held-out set's first run scored 3/6; every miss was an abstention (no confident wrong answer). Diagnosing it revealed three generic bugs (anomaly detection on zero-baseline counters, missing metric corroboration for outage mechanisms, un-word-bounded regexes) that I fixed; the held-out set is therefore **no longer a clean estimate**. Treat 50% as the realistic out-of-sample figure on synthetic data, and real-world accuracy as unmeasured.

## Security model (details in `docs/security.md`)
Read-only by construction (adapter base class rejects write-like methods; tool registry; AST tests forbid subprocess/eval/exec/network writes) · secrets & PII redacted at ingestion, before storage/prompts/reports · retrieved text is untrusted data: injection-like evidence is quarantined (never supports a hypothesis) and prompts wrap evidence in escaped delimiters · approval is a database label; tests trip-wire every external call during approval.

## Limitations
- Mechanism catalog is a fixed, general taxonomy (12 mechanisms); failures outside it (e.g. certificate expiry, held-out `h5`) yield `INSUFFICIENT_EVIDENCE`, by design.
- Scores are hand-set weights, **not calibrated**; no calibration dataset exists.
- Metric anomaly detection assumes the window starts in a calm period (baseline = first 35% of the series).
- Dependency graph quality depends on the supplied inventory; without it, propagation is only inferred from logs.
- The GCP adapter (Cloud Logging, read-only) is **untested against a real project**; only the not-configured path and a fake client are tested.
- Claude provider untested against the live API. Token usage is not measured.
- Synthetic data only; no real incident corpus was evaluated.

## Future improvements
Real GCP adapters (Monitoring, Asset Inventory, Cloud Build/Deploy), a labelled incident corpus for calibration, learned mechanism signatures, richer graph-based causal inference, Next.js UI on the existing FastAPI endpoints, authentication for approvals.

## Repository map
`app/` backend (`adapters/` read-only sources · `security/` redaction + read-only guard · `investigation/` pipeline stages · `graph/` causal graph + plots · `agents/workflow.py` LangGraph orchestration · `core/` LLM, service, scenarios · `database/` SQLite · `reporting/` exports · `api/` REST) · `frontend/streamlit_app.py` · `data/` scenarios · `tests/` · `scripts/` · `docs/`.
