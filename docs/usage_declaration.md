# Usage declaration (template)

Fill from the real environment with `python scripts\usage_declaration.py` (it reads the local database and installed package versions; it never invents values). Anything not measured stays "not measured".

| Item | Value |
|---|---|
| Model / provider | _mock (deterministic) unless `NEXUS_LLM_PROVIDER=claude`_ |
| Model version | _value of `NEXUS_LLM_MODEL` if a real model was used; otherwise `mock-deterministic-v1`_ |
| Framework versions | _printed by the script (FastAPI, Pydantic, NetworkX, pandas, Streamlit, Plotly, LangGraph, httpx, pytest)_ |
| External services | _none in demo mode; Anthropic API only if configured; GCP only if configured_ |
| Token usage | _not measured by this application_ |
| Number of model calls | _`metadata.llm_calls` summed over investigations (2 per investigation)_ |
| Number of tool calls | _`metadata.tool_calls` = trace steps (adapter queries + analysis stages)_ |
| Data sources | _local_simulated / uploaded / gcp_readonly (per-evidence `origin` field)_ |
| Mock vs real | _every report states "MOCK" or the real model; the UI shows a banner_ |

## Recorded for the demonstration environment (generated 2026-12-22 by `scripts/usage_declaration.py`)
Provider: mock (no real model called) · Framework versions: fastapi 0.168.3, pydantic 2.13.5, networkx 3.7, pandas 3.0.5, streamlit 1.68.0, plotly 7.2.0, langgraph 1.3.5, httpx 0.29.0, pytest 9.1.1 · Python 3.13.18 · Token usage: not measured · Data: local_simulated only · GCP: not configured, not queried.
