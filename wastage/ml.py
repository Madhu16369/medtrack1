"""Module 6 models. Training data is SIMULATED (see simulate()): no real batch-level
expiry outcomes exist yet, so every result here must be reported as simulated."""
import numpy as np
import pandas as pd

FEATURES = ["remaining", "days_to_expiry", "forecast_need", "demand_std", "others_qty",
            "cover", "criticality", "hist_waste"]
PRIOR = 0.3          # wastage rate assumed when a medicine has no earlier expired batches
CRIT = {"Critical": 3, "Essential": 2, "Routine": 1}
DATA_CARD = ("Documented event-generation process: each batch gets a received quantity, a shelf life, "
    "and a stock queue of earlier-expiring batches ahead of it (FEFO). Daily demand is Poisson with weekly "
    "seasonality, and in every batch demand shifts to a new random level at a random later day. "
    "Demand drains the queue first, then the batch. The label is what is really left at expiry. "
    "Snapshots at 90, 60 and 30 days before expiry only see information up to that day, so the label "
    "depends on future random demand and is not a formula of the features.")

def simulate(seed=7, n_batches=1500, n_meds=40):
    rng = np.random.default_rng(seed)
    rate0 = rng.lognormal(1.5, .7, n_meds)
    crit = rng.integers(1, 4, n_meds)
    expiry = pd.to_datetime("2022-01-01") + pd.to_timedelta(np.sort(rng.integers(0, 1460, n_batches)), "D")
    rows = []
    for i in range(n_batches):
        m, shelf = int(rng.integers(n_meds)), int(rng.integers(150, 400))
        base = rate0[m] * rng.lognormal(0, .25)
        shock = int(rng.integers(int(.2 * shelf), int(.8 * shelf)))
        factor = rng.lognormal(0, .9)
        t = np.arange(shelf)
        demand = rng.poisson(base * (1 + .2 * np.sin(2 * np.pi * t / 7)) * np.where(t >= shock, factor, 1.0)).astype(float)
        cumd = np.cumsum(demand)
        qty = max(10, int(base * shelf * rng.uniform(.15, .95)))
        ahead = int(base * shelf * rng.uniform(0, .5))
        used = np.clip(cumd - ahead, 0, qty)
        unused = int(qty - used[-1])
        for k in (90, 60, 30):
            d = shelf - k
            rem = qty - used[d - 1]
            if rem <= 0:
                continue                      # nothing left to be at risk
            past = demand[max(0, d - 28):d]
            oth = max(ahead - cumd[d - 1], 0)
            need = past.mean() * k
            rows.append(dict(batch=i, medicine=m, expiry=expiry[i], snap=k, remaining=rem,
                days_to_expiry=k, forecast_need=need, demand_std=past.std(), others_qty=oth,
                cover=min((oth + rem) / max(need, 1e-6), 50), criticality=int(crit[m]),
                W=int(unused > 0), Q=unused))
    df = pd.DataFrame(rows)
    b = df.drop_duplicates("batch")[["medicine", "expiry", "W"]]
    def hist(r):   # only batches that had already expired before this snapshot
        p = b[(b.medicine == r.medicine) & (b.expiry < r.expiry - pd.Timedelta(days=int(r.snap)))]
        return (p.W.sum() + PRIOR * 2) / (len(p) + 2)
    df["hist_waste"] = df.apply(hist, axis=1)
    return df

def split(df):
    """Chronological by expiry date and grouped by batch: snapshots never cross partitions."""
    order = df.drop_duplicates("batch").sort_values("expiry")["batch"].to_numpy()
    n = len(order)
    tr, va = order[:int(n * .6)], order[int(n * .6):int(n * .8)]
    g = df["batch"]
    return g.isin(tr).to_numpy(), g.isin(va).to_numpy(), ~(g.isin(tr) | g.isin(va)).to_numpy()

def _ece(y, p, bins=10):
    idx = np.minimum((p * bins).astype(int), bins - 1)
    return float(sum((idx == b).mean() * abs(y[idx == b].mean() - p[idx == b].mean())
                     for b in range(bins) if (idx == b).any()))

def _cls(name, y, p, thr, prob):
    from sklearn.metrics import (average_precision_score, brier_score_loss, f1_score,
                                 precision_score, recall_score, roc_auc_score)
    yh = p >= thr
    return {"Method": name, "Threshold": round(float(thr), 2),
        "Precision": precision_score(y, yh, zero_division=0), "Recall": recall_score(y, yh, zero_division=0),
        "F1": f1_score(y, yh, zero_division=0), "ROC-AUC": roc_auc_score(y, p),
        "PR-AUC": average_precision_score(y, p),
        "Brier": brier_score_loss(y, p) if prob else np.nan, "Calib. error": _ece(y, p) if prob else np.nan}

def train_all(df, seed=0):
    import lightgbm as lgb
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.isotonic import IsotonicRegression
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score, mean_absolute_error, mean_squared_error
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    tr, va, te = split(df)
    X, y, q = df[FEATURES], df["W"].to_numpy(), df["Q"].to_numpy()
    models = {"Logistic regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000)),
        "Random forest": RandomForestClassifier(300, min_samples_leaf=5, n_jobs=-1, random_state=seed),
        "LightGBM": lgb.LGBMClassifier(n_estimators=200, learning_rate=.05, num_leaves=15,
                                       min_child_samples=20, random_state=seed, verbose=-1)}
    probs = {"Days-to-expiry rule": (1 - df["days_to_expiry"] / 90).to_numpy()}
    for nm, m in models.items():
        probs[nm] = m.fit(X[tr], y[tr]).predict_proba(X)[:, 1]
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(probs["LightGBM"][va], y[va])
    CAL = "LightGBM (isotonic calibrated)"
    probs[CAL] = iso.predict(probs["LightGBM"])
    cls, thr = [], {}
    for nm, p in probs.items():     # decision threshold is chosen on validation only
        thr[nm] = max(np.linspace(.05, .95, 19), key=lambda t: f1_score(y[va], p[va] >= t, zero_division=0))
        cls.append(_cls(nm, y[te], p[te], thr[nm], nm != "Days-to-expiry rule"))
    kw = dict(n_estimators=200, learning_rate=.05, num_leaves=15, min_child_samples=10, random_state=seed, verbose=-1)
    pos = tr & (y == 1)
    cond = lgb.LGBMRegressor(**kw).fit(X[pos], q[pos])
    direct = lgb.LGBMRegressor(**kw).fit(X[tr], q[tr])
    preds = {"Naive: all remaining stock expires": df["remaining"].to_numpy(),
             "LightGBM regressor (direct)": direct.predict(X).clip(0),
             "Two-part: P(waste) x E[qty | waste]": probs[CAL] * cond.predict(X).clip(0)}
    reg = [{"Method": nm, "MAE": mean_absolute_error(q[te], p[te]),
            "RMSE": float(np.sqrt(mean_squared_error(q[te], p[te])))} for nm, p in preds.items()]
    info = {"batches train/val/test": [int(df.loc[m, "batch"].nunique()) for m in (tr, va, te)],
            "snapshots": int(len(df)), "waste rate (test)": round(float(y[te].mean()), 3)}
    bundle = {"clf": models["LightGBM"], "iso": iso, "cond": cond}
    return {"classification": pd.DataFrame(cls).round(3), "regression": pd.DataFrame(reg).round(2),
            "info": info}, bundle

def predict(bundle, X):
    p = bundle["iso"].predict(bundle["clf"].predict_proba(X[FEATURES])[:, 1])
    return p, p * bundle["cond"].predict(X[FEATURES]).clip(0)

def risk(p):
    return "Low" if p < .25 else "Medium" if p < .5 else "High"

def recommend(level, days):
    if level == "Low":
        return "Continue monitoring"
    if level == "Medium":
        return "Prioritize eligible FEFO issue"
    if days > 60:
        return "Review procurement; consider supplier return where permitted"
    if days > 14:
        return "Consider redistribution to another department; prioritize FEFO issue"
    return "Prioritize FEFO issue now; plan for disposal if it will not clear"
