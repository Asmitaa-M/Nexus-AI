# Security model

NEXUS AI is **advisory-only and read-only by design**, enforced in code and proven by tests (`tests/security/`).

| Requirement | Mechanism | Test |
|---|---|---|
| No write-capable client methods | `ReadOnlyAdapter.__init_subclass__` raises `ReadOnlyViolation` for names like `create/update/delete/write/set/apply/deploy/restart/exec/rollback…`; adapters expose only `collect/describe/is_configured` | `test_write_capable_adapter_methods_are_rejected…`, `test_every_adapter_exposes_only_read_methods` |
| Read-only tool surface | every workflow tool is registered in `TOOL_REGISTRY` (read-only flag, name checked) | `test_tool_registry_is_entirely_read_only` |
| No shell / arbitrary code | AST scan of `app/` forbids `subprocess`, `eval`, `exec`, `compile()`, `os.system`, `socket`, `pickle`…; evidence that looks like code is inert | `test_no_shell_exec_eval…`, `test_evidence_that_looks_like_code_is_inert` |
| Network only for the LLM | only `llm.py` imports `httpx` (POST to the model API) | `test_only_the_llm_client_uses_the_network…` |
| No remediation execution | no function/route can execute remediation; approval = SQLite label + audit row; trip-wires on `subprocess`, `os.system`, `httpx.*` during approval | `test_approval_does_not_execute_anything`, `test_api_has_no_execution_endpoints`, `test_no_function_in_the_code_base_can_execute_remediation` |
| Secrets/PII never reach model, DB, reports | regex redaction at **ingestion** (keys, tokens, JWT, bearer, passwords, connection-string passwords, private keys, emails, phones, SSN, cards); service-account addresses kept as identifiers; API key hidden from `repr` | `test_secrets_are_redacted`, `test_planted_secrets_never_reach_prompts_reports_traces_or_database` |
| Prompt injection in logs/tickets/commits/configs | evidence is **data**: injection-like text sets `injection_flagged`, halves reliability, excludes the record from hypothesis support and classification, and is neutralised + angle-bracket-escaped before any prompt; the system prompt declares evidence untrusted | `test_prompt_injection_in_*`, `test_untrusted_text_cannot_break_out_of_prompt_delimiters` |
| LLM cannot invent evidence | model output must be JSON, ≤ 2000 chars, cite only known IDs; otherwise deterministic fallback (counted and shown) | `test_llm_output_citing_unknown_evidence…` |
| Unsupported conclusions rejected | `validate_report` strips unknown IDs and downgrades claims without evidence; single-record hypotheses are capped | `test_validate_report_removes_unknown_ids…` |
| Output safety | HTML export escapes all dynamic text; scenario IDs are validated (no path traversal); SQL is parameterised | `test_html_escapes_markup_inside_evidence`, `test_sql_injection_in_approval_fields_is_harmless` |

## GCP least privilege
Use a dedicated service account with only `roles/logging.viewer`, `roles/monitoring.viewer`, `roles/cloudasset.viewer`. Never grant editor/owner. The GCP adapter is not verified against a real project in this repo.

## Known gaps (be honest in review)
Redaction and injection detection are pattern-based and will miss novel formats/phrasings. The approval UI has no authentication (the approver name is self-declared). Quarantining flagged evidence can hide a *genuine* record that happens to contain instruction-like words; such records are listed in the report's Unknowns so a human can review them.
