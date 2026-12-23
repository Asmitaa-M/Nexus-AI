# 3–5 minute demo script

**Setup (before presenting):** `streamlit run frontend\streamlit_app.py`; open the sidebar mode banner (shows MOCK + simulated data: say this out loud, it is a feature).

| Time | Do | Say |
|---|---|---|
| 0:00 | Overview page | "NEXUS AI investigates incidents end-to-end but is advisory only: it cannot change anything." |
| 0:30 | Incident Input → `s08_deploy_red_herring` → Start | "Orders API errors started minutes after a deployment. A naive tool blames the deploy." |
| 1:00 | Investigation Progress | "Seven read-only sources queried in parallel; each reports its status, nothing is faked." |
| 1:30 | Incident Timeline | "Every event links to a real evidence ID. Note the cache went down *before* it propagated." |
| 2:00 | Causal Evidence Graph | "Built dynamically from evidence. Solid = declared, dashed = inferred. Origin is `cache-service`; path to `orders-api` is highlighted." |
| 2:30 | Hypothesis Tournament | "Competing hypotheses with a transparent score breakdown, contradictions and gaps. This is a ranking score, not a probability." |
| 3:00 | Adversarial Challenger | "The deployment hypothesis led at first; the challenger used the graph to show the earliest symptom is upstream, and **overturned it**." |
| 3:30 | Root Cause Report → Remediation Passport | "Confirmed facts vs strongly-supported vs unknowns. Each recommendation has risk, validation and rollback." |
| 4:00 | Human Approval Package → enter name → Approve | "Approval only records a label and an audit row. There is no execution path, and tests trip-wire it." |
| 4:20 | Incident Input → `s06_ambiguous_latency` | "When evidence is thin it says `INSUFFICIENT_EVIDENCE` instead of inventing a cause." |
| 4:40 | Export → download HTML | "Everything is exportable for the review board." |

**Likely questions:** *Is the LLM deciding the root cause?* No: scoring/ranking/outcome are deterministic; the LLM only writes validated narrative. *How accurate?* See README: 3/6 on the first untouched held-out run, synthetic data only. *Real GCP?* Read-only adapter exists but is untested against a live project.
