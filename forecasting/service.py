import json
import numpy as np
import pandas as pd
from database.models import DemandRecord, ForecastRun
from authentication.permissions import audit, require
from forecasting import methods as M

FREQ = {"D": "D", "W": "W", "M": "MS"}

def simulate(seed=42, days=730):
    """Reproducible SIMULATED data. Demand is never recorded as requested during stockouts."""
    rng = np.random.default_rng(seed)
    d = pd.date_range("2024-01-01", periods=days)
    rate = np.clip(6 + 3 * np.sin(2 * np.pi * np.arange(days) / 365) + 2 * (d.dayofweek < 5), .5, None)
    demand = rng.poisson(rate).astype(float)
    out = np.zeros(days, bool)
    for st in range(90, days - 10, 120):
        out[st:st + 10] = True
    return pd.DataFrame({"day": d, "requested": np.where(out, np.nan, demand),
        "issued": np.where(out, np.floor(demand * .4), demand),
        "stock_level": np.where(out, 0., 50.), "stockout": out})

def import_frame(s, user_id, med, dept, df, source, simulated=False, seed=None):
    require(s, user_id, "manage_stock", dept)
    df = df.copy()
    df["day"] = pd.to_datetime(df["day"]).dt.date
    if not source.strip():
        raise ValueError("Enter a data source name.")
    if df["day"].duplicated().any():
        raise ValueError("The file has duplicate dates.")
    issued = pd.to_numeric(df["issued"], errors="coerce")
    if issued.isna().any() or (issued < 0).any():
        raise ValueError("Issued quantity must be a number, zero or more, on every row.")
    for c in ("requested", "stock_level", "stockout"):
        if c not in df:
            df[c] = np.nan
    stockout = df["stockout"].fillna(False).astype(bool) | (pd.to_numeric(df["stock_level"], errors="coerce") <= 0)
    s.query(DemandRecord).filter_by(medicine_id=med, department_id=dept, data_source=source).delete()
    s.add_all([DemandRecord(medicine_id=med, department_id=dept, day=r.day, issued=float(i),
        requested=None if pd.isna(r.requested) else float(r.requested),
        stock_level=None if pd.isna(r.stock_level) else float(r.stock_level),
        stockout=bool(so), data_source=source, is_simulated=simulated, simulation_seed=seed)
        for r, i, so in zip(df.itertuples(), issued, stockout)])
    audit(s, user_id, f"imported {len(df)} demand days from {source}")
    s.commit()

def series(s, med, dept, source, freq="D"):
    """Demand per period; NaN = unknown (censored), never zero."""
    rows = s.query(DemandRecord).filter_by(medicine_id=med, department_id=dept,
        data_source=source).order_by(DemandRecord.day).all()
    if not rows:
        return None
    d = pd.DataFrame([{"day": pd.Timestamp(r.day), "requested": r.requested, "issued": r.issued,
        "stockout": r.stockout} for r in rows]).set_index("day").asfreq("D")  # gaps become unknown
    d["stockout"] = d["stockout"].fillna(False).astype(bool)
    daily = d["requested"].where(d["requested"].notna(), d["issued"].where(~d["stockout"]))
    rs = FREQ[freq]
    return pd.DataFrame({
        "demand": daily.resample(rs).apply(lambda x: x.sum() if x.notna().all() else np.nan),
        "issued": d["issued"].resample(rs).sum(),
        "stockout_days": d["stockout"].resample(rs).sum()})

def run(s, user_id, med, dept, source, freq, h, method):
    require(s, user_id, "manage_stock", dept)
    frame = series(s, med, dept, source, freq)
    if frame is None:
        raise ValueError("No demand data has been imported for this selection.")
    table, half = M.backtest(frame, h, freq)
    if method not in half:
        raise ValueError(f"{method} cannot run: not enough history for this horizon.")
    fc = M.forecast(frame, h, freq, method, half[method])
    try:
        import lightgbm
        version = f"m5-v1 | {method} | lightgbm {lightgbm.__version__}"
    except ImportError:
        version = f"m5-v1 | {method}"
    s.add(ForecastRun(user_id=user_id, medicine_id=med, department_id=dept, freq=freq, horizon=h,
        data_source=source, model_version=version, metrics=table.to_json(orient="records"),
        forecast=fc.reset_index().astype({"index": str}).to_json(orient="records")))
    audit(s, user_id, f"forecast run: {method}, {h} {freq}")
    s.commit()
    return frame, table, fc
