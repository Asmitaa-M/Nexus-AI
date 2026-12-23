"""Service layer shared by the FastAPI app and the Streamlit dashboard."""
from __future__ import annotations

from typing import Any

from app.adapters.base import EvidenceAdapter
from app.adapters.bundle import EvidenceBundle, bundle_from_texts
from app.adapters.gcp import GcpLoggingReadOnlyAdapter
from app.adapters.local import build_local_adapters
from app.agents.workflow import run_investigation
from app.config import Settings, get_settings
from app.core.llm import LLMClient, build_provider
from app.core.scenarios import list_scenarios, load_scenario
from app.database.db import Database
from app.reporting.export import build_html_report, build_json_report
from app.schemas.models import InvestigationResult


class NexusService:
    def __init__(self, settings: Settings | None = None, llm_factory: Any = None, adapters_factory: Any = None):
        self.settings = settings or get_settings()
        self.db = Database(self.settings.db_path)
        self._llm_factory = llm_factory
        self._adapters_factory = adapters_factory  # test hook: lets tests inject failing adapters

    # ------------------------------------------------------------------ status
    def system_status(self) -> dict[str, Any]:
        provider, notes = build_provider(self.settings)
        return {"llm_provider": provider.name, "llm_model": provider.model, "llm_is_mock": provider.is_mock, "notes": notes,
                "data_mode": self.settings.data_mode, "gcp_configured": bool(self.settings.gcp_project),
                "mode_banner": ("MOCK LLM + SIMULATED DATA" if provider.is_mock and self.settings.data_mode == "local" else
                                f"LLM={provider.name}; data={self.settings.data_mode}"),
                "advisory_only": True}

    def _llm(self) -> LLMClient:
        if self._llm_factory:
            return self._llm_factory()
        provider, notes = build_provider(self.settings)
        return LLMClient(provider, self.settings.llm_timeout_s, notes)

    def _adapters(self, bundle: EvidenceBundle | None) -> list[EvidenceAdapter]:
        if self._adapters_factory:
            return self._adapters_factory(bundle)
        if bundle is not None:
            return build_local_adapters(bundle)
        if self.settings.data_mode == "gcp":
            return [GcpLoggingReadOnlyAdapter(self.settings.gcp_project)]
        raise ValueError("No evidence supplied: pick a scenario or upload evidence files.")

    # ------------------------------------------------------------------ investigations
    def scenarios(self) -> list[dict[str, Any]]:
        return list_scenarios()

    def investigate_scenario(self, scenario_id: str, engine: str = "auto") -> InvestigationResult:
        meta, bundle = load_scenario(scenario_id)
        return self._run(meta["signal"], bundle, scenario_id, engine)

    def investigate_upload(self, signal: dict[str, Any], files: dict[str, str] | None, engine: str = "auto") -> InvestigationResult:
        bundle = bundle_from_texts(files, origin="uploaded", label="upload") if files else None
        return self._run(signal, bundle, None, engine)

    def _run(self, signal: dict[str, Any], bundle: EvidenceBundle | None, scenario_id: str | None, engine: str) -> InvestigationResult:
        result = run_investigation(signal, self._adapters(bundle), self._llm(), scenario_id=scenario_id, engine=engine)
        self.db.save_investigation(result)
        return self.db.get_investigation(result.investigation_id) or result

    def get(self, inv_id: str) -> InvestigationResult | None:
        return self.db.get_investigation(inv_id)

    def list(self) -> list[dict[str, Any]]:
        return self.db.list_investigations()

    # ------------------------------------------------------------------ approvals / exports
    def decide(self, inv_id: str, passport_id: str, status: str, actor: str, note: str = "") -> InvestigationResult:
        """Records a human decision. This is a database label update ONLY; nothing is executed."""
        self.db.set_approval(inv_id, passport_id, status, actor, note)
        res = self.db.get_investigation(inv_id)
        assert res is not None
        return res

    def audit(self, inv_id: str):
        return self.db.get_audit(inv_id)

    def export_json(self, inv_id: str) -> dict[str, Any]:
        r = self._must(inv_id)
        return build_json_report(r, self.db.get_audit(inv_id))

    def export_html(self, inv_id: str) -> str:
        r = self._must(inv_id)
        return build_html_report(r, self.db.get_audit(inv_id))

    def _must(self, inv_id: str) -> InvestigationResult:
        r = self.db.get_investigation(inv_id)
        if r is None:
            raise KeyError(inv_id)
        return r
