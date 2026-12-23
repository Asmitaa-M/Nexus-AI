"""Scenario loading (local simulated data). Ground-truth labels are NOT stored here (see tests/e2e/labels.json)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.adapters.bundle import EvidenceBundle, load_bundle_from_dir
from app.config import SCENARIO_DIR


def list_scenarios(base: Path = SCENARIO_DIR) -> list[dict[str, Any]]:
    out = []
    for d in sorted(base.glob("*/scenario.json")):
        meta = json.loads(d.read_text(encoding="utf-8"))
        out.append({"scenario_id": meta["scenario_id"], "title": meta["title"], "description": meta["description"]})
    return out


def load_scenario(scenario_id: str, base: Path = SCENARIO_DIR) -> tuple[dict[str, Any], EvidenceBundle]:
    if not scenario_id.replace("_", "").isalnum():  # path traversal guard
        raise ValueError("invalid scenario id")
    d = base / scenario_id
    if not (d / "scenario.json").exists():
        raise FileNotFoundError(f"unknown scenario '{scenario_id}'")
    meta = json.loads((d / "scenario.json").read_text(encoding="utf-8"))
    return meta, load_bundle_from_dir(d)
