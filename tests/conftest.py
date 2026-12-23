import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.adapters.local import build_local_adapters  # noqa: E402
from app.agents.workflow import run_investigation  # noqa: E402
from app.config import Settings  # noqa: E402
from app.core.llm import LLMClient, MockProvider  # noqa: E402
from app.core.scenarios import list_scenarios, load_scenario  # noqa: E402
from app.core.service import NexusService  # noqa: E402


@pytest.fixture()
def settings(tmp_path):
    return Settings("mock", "", 5.0, "", str(tmp_path / "t.db"), "local", "")


@pytest.fixture()
def service(settings):
    return NexusService(settings)


@pytest.fixture(scope="session")
def labels():
    return json.loads((ROOT / "tests" / "e2e" / "labels.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def scenario_results():
    """Run every sample scenario once (mock LLM) and share the results across tests."""
    out = {}
    for s in list_scenarios():
        meta, bundle = load_scenario(s["scenario_id"])
        llm = LLMClient(MockProvider())
        out[s["scenario_id"]] = (run_investigation(meta["signal"], build_local_adapters(bundle), llm, scenario_id=s["scenario_id"]), llm)
    return out
