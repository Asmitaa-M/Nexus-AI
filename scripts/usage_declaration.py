"""Fill docs/usage_declaration.md facts from the REAL environment and database. Nothing is invented:
unknown values (e.g. token counts) are written as 'not measured'.  Usage: python scripts/usage_declaration.py"""
from __future__ import annotations

import json
import sqlite3
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.config import get_settings  # noqa: E402


def ver(pkg: str) -> str:
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return "not installed"


def main() -> None:
    s = get_settings()
    calls = tools = fallbacks = n = 0
    origins: set[str] = set()
    providers: set[str] = set()
    models: set[str] = set()
    if Path(s.db_path).exists():
        con = sqlite3.connect(s.db_path)
        for (payload,) in con.execute("SELECT payload FROM investigations"):
            m = json.loads(payload)["metadata"]
            n += 1
            calls += m["llm_calls"]; tools += m["tool_calls"]; fallbacks += m["llm_fallbacks"]
            origins |= set(m["data_origins"]); providers.add(m["llm_provider"]); models.add(str(m["llm_model"]))
    rows = [("Model provider(s) used", ", ".join(sorted(providers)) or "no investigations recorded"),
            ("Model identifier(s)", ", ".join(sorted(models)) or "n/a"),
            ("Mock LLM?", "yes (deterministic mock, no real model called)" if providers <= {"mock"} else "includes a real provider; see provider row"),
            ("Investigations recorded", n), ("Model calls (total)", calls), ("Model calls that fell back to deterministic text", fallbacks),
            ("Tool calls (trace steps, total)", tools), ("Token usage", "not measured (the app does not record token counts)"),
            ("Data origins", ", ".join(sorted(origins)) or "n/a"), ("External services contacted", "Anthropic API only if provider=claude; GCP only if configured. Otherwise none."),
            ("Framework versions", ", ".join(f"{p} {ver(p)}" for p in ["fastapi", "pydantic", "networkx", "pandas", "streamlit", "plotly", "langgraph", "httpx", "pytest"])),
            ("Python", sys.version.split()[0])]
    print("| Item | Value |\n|---|---|")
    for k, v in rows:
        print(f"| {k} | {v} |")


if __name__ == "__main__":
    main()
