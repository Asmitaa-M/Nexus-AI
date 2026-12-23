"""Common adapter interface. Adapters only READ and always report what happened."""
from __future__ import annotations

from abc import abstractmethod
from typing import Any

from app.schemas.models import DataOrigin, Evidence, Signal, SourceQueryResult
from app.security.readonly import ReadOnlyAdapter


class EvidenceAdapter(ReadOnlyAdapter):
    """One adapter == one evidence source type."""

    source_type: str = "generic"
    name: str = "adapter"
    origin: DataOrigin = DataOrigin.LOCAL_SIMULATED

    @abstractmethod
    def collect(self, signal: Signal) -> tuple[list[Evidence], SourceQueryResult]:  # pragma: no cover - interface
        """Return normalized evidence and an honest query result."""

    def describe(self) -> dict[str, Any]:
        return {"source_type": self.source_type, "adapter": self.name, "origin": self.origin.value, "read_only": True}
