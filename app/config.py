"""Central configuration. Reads environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCENARIO_DIR = ROOT / "data" / "scenarios"
REPORT_DIR = ROOT / "reports"


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    llm_model: str
    llm_timeout_s: float
    anthropic_api_key: str = field(repr=False)
    db_path: str
    data_mode: str
    gcp_project: str

    @property
    def real_llm_configured(self) -> bool:
        return self.llm_provider == "claude" and bool(self.anthropic_api_key) and bool(self.llm_model)


def get_settings() -> Settings:
    _load_dotenv()
    return Settings(
        llm_provider=os.getenv("NEXUS_LLM_PROVIDER", "mock").strip().lower() or "mock",
        llm_model=os.getenv("NEXUS_LLM_MODEL", "").strip(),
        llm_timeout_s=float(os.getenv("NEXUS_LLM_TIMEOUT_S", "30") or 30),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(),
        db_path=os.getenv("NEXUS_DB_PATH", str(ROOT / "nexus.db")),
        data_mode=os.getenv("NEXUS_DATA_MODE", "local").strip().lower() or "local",
        gcp_project=os.getenv("GCP_PROJECT_ID", "").strip(),
    )
