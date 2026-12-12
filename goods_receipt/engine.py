"""Queue-aware acceptance economics. Reuses the Module 7 FEFO scenario simulator."""
import numpy as np
import pandas as pd
from replenishment import engine as R

def economics(existing, pos, days_left, qfull, mu, sigma, crit, min_days, flexible, params):
    """existing: usable on-hand (qty, 0, expiry_day); pos: other open orders. Returns (table, q_star, detail)."""
    p = {**R.DEFAULTS, **params, "scenarios": 300}
    d = R.draws(mu, sigma, p["scenarios"], p["seed"])
    def score(q):
        r = R.simulate(existing + pos + ([(q, 0, days_left)] if q > 0 else []), d, 0, 0, p["shelf_days"])
        return r, sum(R.costs(r, 0, crit, p).values())
    allowed = sorted(set(np.round(np.linspace(0, qfull, 21)).astype(int).tolist())) if flexible else [qfull]
    scores = {q: score(q) for q in set(allowed) | {0, qfull}}
    q_star = min(allowed, key=lambda q: (round(scores[q][1], 2), -q))
    fixed = qfull if days_left >= min_days else 0
    rows = [{"Strategy": n, "Accepted qty": q, "Rejected or returned qty": None,
             "Expected expired units": round(scores[q][0]["expired"], 1),
             "Expected shortage units": round(scores[q][0]["shortage"], 1),
             "Expected shortage days": round(scores[q][0]["short_days"], 1),
             "Inventory cost": round(scores[q][1], 1)}
            for n, q in [("Full acceptance", qfull), ("Fixed remaining-shelf-life rule", fixed),
                         ("Queue-aware acceptance (proposed)", q_star)]]
    r0, rf = scores[0][0], scores[qfull][0]
    return pd.DataFrame(rows), q_star, dict(
        d_expired=round(rf["expired"] - r0["expired"], 1), d_shortage=round(rf["shortage"] - r0["shortage"], 1),
        demand=round(float(mu.sum()), 1), horizon=len(mu))
