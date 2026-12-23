import sys
sys.path.insert(0, ".")
from app.core.scenarios import list_scenarios, load_scenario
from app.adapters.local import build_local_adapters
from app.agents.workflow import run_investigation

ids = sys.argv[1:] or [s["scenario_id"] for s in list_scenarios()]
for sid in ids:
    meta, b = load_scenario(sid)
    r = run_investigation(meta["signal"], build_local_adapters(b), scenario_id=sid)
    print("=" * 100)
    print(sid, r.status, r.metadata.engine, "class:", r.classification.incident_class, "| ev:", len(r.evidence), "| tl:", len(r.timeline), "| errors:", r.errors)
    for h in r.hypotheses:
        print(f"  #{h.rank} {h.hypothesis_id} {h.mechanism_id}@{h.component} score={h.score} {h.confidence.value} sup={len(h.supporting_ids)} con={len(h.contradicting_ids)}")
    if r.challenge: print("  challenge:", r.challenge.narrative, [f.check for f in r.challenge.findings])
    print("  OUTCOME:", r.report.outcome, r.report.confidence.value, "|", r.report.headline)
