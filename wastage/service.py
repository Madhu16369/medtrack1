import io, json
from datetime import date
import joblib
import pandas as pd
from sqlalchemy import func
from database.models import (Batch, DemandRecord, Department, Medicine, StockBalance, WastageModelRun)
from authentication.permissions import audit, require
from wastage import ml

def train(s, user_id, seed=7):
    require(s, user_id, "manage_stock")
    result, bundle = ml.train_all(ml.simulate(int(seed)))
    buf = io.BytesIO(); joblib.dump(bundle, buf)
    import lightgbm
    s.add(WastageModelRun(user_id=user_id, data_source=f"SIMULATED seed={int(seed)}",
        model_version=f"m6-v1 | lightgbm {lightgbm.__version__}", blob=buf.getvalue(),
        metrics=json.dumps({"classification": result["classification"].to_dict("records"),
            "regression": result["regression"].to_dict("records"), "info": result["info"]})))
    audit(s, user_id, f"trained wastage models on simulated seed={int(seed)}")
    s.commit()
    return result

def latest(s):
    run = s.query(WastageModelRun).order_by(WastageModelRun.id.desc()).first()
    return (run, joblib.load(io.BytesIO(run.blob))) if run else (None, None)

def _demand(s, med, dept):
    vals = []
    for r in (s.query(DemandRecord).filter_by(medicine_id=med, department_id=dept)
              .order_by(DemandRecord.day.desc()).limit(28)):
        v = r.requested if r.requested is not None else (None if r.stockout else r.issued)
        if v is not None:
            vals.append(v)
    return (float(pd.Series(vals).mean()), float(pd.Series(vals).std(ddof=0))) if vals else None

def assess(s, dept_ids, bundle):
    """Risk for current real batches. Output is PREDICTED, from a model trained on simulated outcomes."""
    today = date.today()
    q = (s.query(StockBalance, Batch, Medicine, Department)
         .join(Batch, Batch.id == StockBalance.batch_id).join(Medicine, Medicine.id == Batch.medicine_id)
         .join(Department, Department.id == StockBalance.department_id)
         .filter(StockBalance.department_id.in_(dept_ids), StockBalance.quantity > 0,
                 Batch.expiry_date >= today).order_by(Batch.expiry_date))
    feats, meta = [], []
    for bal, b, m, d in q:
        days = (b.expiry_date - today).days
        ahead = (s.query(func.coalesce(func.sum(StockBalance.quantity), 0)).join(Batch)
                 .filter(Batch.medicine_id == m.id, StockBalance.department_id == d.id,
                         Batch.expiry_date < b.expiry_date, Batch.expiry_date >= today).scalar())
        dem = _demand(s, m.id, d.id)
        rate, std = dem or (0.0, 0.0)
        need = rate * days
        feats.append(dict(remaining=bal.quantity, days_to_expiry=days, forecast_need=need, demand_std=std,
            others_qty=ahead, cover=min((ahead + bal.quantity) / max(need, 1e-6), 50),
            criticality=ml.CRIT.get(m.criticality, 2), hist_waste=ml.PRIOR))
        meta.append((f"{m.generic_name} {m.strength}", b.batch_no, d.name, bal.quantity, days,
                     "" if dem else "No demand history imported, so demand is assumed to be zero."))
    if not feats:
        return []
    p, qty = ml.predict(bundle, pd.DataFrame(feats))
    out = [{"Medicine": a, "Batch": b, "Department": c, "Remaining": r, "Days to expiry": d,
            "P(waste) [predicted]": round(float(pp), 3), "Expected expiring qty [predicted]": round(float(qq), 1),
            "Risk": ml.risk(pp), "Recommendation": ml.recommend(ml.risk(pp), d), "Notes": n}
           for (a, b, c, r, d, n), pp, qq in zip(meta, p, qty)]
    return sorted(out, key=lambda r: -r["P(waste) [predicted]"])
