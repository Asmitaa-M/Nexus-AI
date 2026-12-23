"""Run one sample scenario from the command line and export the approval package.
Usage:  python scripts/run_sample.py [scenario_id] [--out reports]      (default scenario: s08_deploy_red_herring)"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.service import NexusService  # noqa: E402


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else ROOT / "reports"
    sid = next((a for a in args if a.startswith(("s0", "h"))), "s08_deploy_red_herring")
    svc = NexusService()
    st = svc.system_status()
    print(f"[mode] {st['mode_banner']}")
    for n in st["notes"]:
        print(f"[note] {n}")
    r = svc.investigate_scenario(sid)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{r.investigation_id}.json").write_text(json.dumps(svc.export_json(r.investigation_id), indent=2, default=str), encoding="utf-8")
    (out / f"{r.investigation_id}.html").write_text(svc.export_html(r.investigation_id), encoding="utf-8")
    print(f"Investigation {r.investigation_id} ({sid}): {r.report.outcome} / {r.report.confidence.value}")
    print(r.report.headline)
    for h in r.hypotheses[:4]:
        print(f"  #{h.rank} {h.hypothesis_id} {h.mechanism_id}@{h.component} score={h.score} [{h.status}]")
    if r.challenge:
        print("Challenger:", r.challenge.narrative)
    print(f"Wrote {out / (r.investigation_id + '.json')} and .html   (approval status: {r.approval_package.approval_status}; advisory only)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
