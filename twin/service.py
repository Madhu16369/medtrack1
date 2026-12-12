import json
from database.models import TwinExperiment
from authentication.permissions import audit, require
from twin import sim

def run(s, user_id, scenario, kind="comparison", reps=20, seed0=1):
    require(s, user_id, "manage_stock")
    reps = max(2, min(int(reps), 60))
    res = sim.experiment(scenario, sim.POLICIES if kind == "comparison" else sim.ABLATION,
                         range(int(seed0), int(seed0) + reps))
    s.add(TwinExperiment(user_id=user_id, kind=kind, data_source="SIMULATED",
          config=json.dumps({**res["scenario"], "seeds": res["seeds"]}),
          results=json.dumps(res, default=float)))
    audit(s, user_id, f"ran digital-twin {kind} with {reps} replications")
    s.commit()
    return res

def history(s):
    return s.query(TwinExperiment).order_by(TwinExperiment.id.desc()).limit(20).all()
