import numpy as np
import pandas as pd

SEASON = {"D": 7, "W": 52, "M": 12}
PROPOSED = "LightGBM + ACI (proposed)"

def seasonal_naive(y, h, m):
    return np.array([y[-m + i % m] for i in range(h)]) if len(y) >= m else np.full(h, y[-1])

def moving_average(y, h, m, w=4):
    return np.full(h, y[-w:].mean())

def _levels(y, a):
    lv = np.empty(len(y)); lv[0] = y[0]
    for i in range(1, len(y)):
        lv[i] = a * y[i] + (1 - a) * lv[i - 1]
    return lv

def exp_smoothing(y, h, m):
    a = min(np.linspace(.05, .95, 19), key=lambda a: np.mean((y[1:] - _levels(y, a)[:-1]) ** 2))
    return np.full(h, _levels(y, a)[-1])

def tsb(y, h, m, a=.1, b=.1):   # Teunter-Syntetos-Babai, for intermittent demand
    p, z = float(y[0] > 0), (y[y > 0].mean() if (y > 0).any() else 0.0)
    for v in y:
        p += b * ((v > 0) - p)
        if v > 0:
            z += a * (v - z)
    return np.full(h, p * z)

POINT = {"Seasonal naive": seasonal_naive, "Moving average": moving_average,
         "Exponential smoothing": exp_smoothing, "TSB (intermittent)": tsb}

def lgbm_quantiles(s, h, obs, qs=(.1, .5, .9)):
    """Direct multi-step quantile model: every feature is lagged by at least h,
    so it is known at the forecast origin. Censored targets are not trained on."""
    import lightgbm as lgb
    idx = pd.date_range(s.index[-1], periods=h + 1, freq=s.index.freq)[1:]
    ext = pd.concat([s, pd.Series(np.nan, index=idx)])
    X = pd.DataFrame({f"lag{k}": ext.shift(k) for k in range(h, h + 7)})
    X["roll"] = ext.shift(h).rolling(7, min_periods=1).mean()
    X["month"], X["dow"] = ext.index.month, ext.index.dayofweek
    train = X.iloc[:len(s)].dropna()
    train = train[obs.reindex(train.index).fillna(False).to_numpy()]
    if len(train) < 30:
        raise ValueError("Not enough history for LightGBM (about 30 usable rows needed).")
    out = []
    for q in qs:
        m = lgb.LGBMRegressor(objective="quantile", alpha=q, n_estimators=100, learning_rate=.05,
                              num_leaves=8, min_child_samples=5, verbose=-1)
        out.append(m.fit(train, s.loc[train.index]).predict(X.iloc[len(s):]))
    return np.sort(np.vstack(out), axis=0)   # sorted so quantiles never cross

def aci(hist, blocks, alpha=.2, gamma=.05):
    """Adaptive conformal inference: widen after misses, narrow after hits.
    Truths of a block are revealed only after that block was forecast."""
    hist, a_t, out = list(hist), alpha, []
    for med, y in blocks:
        r = np.quantile(hist, min(max(1 - a_t, 0), 1)) if hist else 0.0
        out.append((med - r, med + r))
        for m, v in zip(med, y):
            if not np.isnan(v):
                a_t += gamma * (alpha - float(abs(v - m) > r))
                hist.append(abs(v - m))
    return out, hist, a_t

def _pin(y, q, t):
    e = y - q
    return float(np.mean(np.maximum(t * e, (t - 1) * e)))

def _row(name, lo, med, hi, y):
    k = ~np.isnan(y); lo, med, hi, y = lo[k], med[k], hi[k], y[k]
    e = y - med
    return {"Method": name, "MAE": np.mean(abs(e)), "RMSE": np.sqrt(np.mean(e ** 2)),
            "WAPE": np.sum(abs(e)) / max(np.sum(abs(y)), 1e-9),
            "Pinball": np.mean([_pin(y, lo, .1), _pin(y, med, .5), _pin(y, hi, .9)]),
            "Coverage (target 0.80)": float(np.mean((y >= lo) & (y <= hi))),
            "Interval width": float(np.mean(hi - lo)), "Test points": int(k.sum())}

def _filled(frame):
    y = frame["demand"]
    return y, y.interpolate(limit_direction="both"), y.notna()   # estimates only for fitting

def backtest(frame, h, freq):
    """Chronological 60% train / 20% validation / 20% test, rolling origins of h steps.
    Censored (unknown-demand) periods are never scored."""
    y, s, obs = _filled(frame)
    n, m = len(s), SEASON[freq]
    if n < max(40, 4 * h):
        raise ValueError("Not enough history for this horizon.")
    a, b = int(n * .6), int(n * .8)
    names = list(POINT) + ["LightGBM quantile", PROPOSED]
    fc = {nm: {"val": [], "test": []} for nm in names}
    ok = True
    for part, (lo, hi) in {"val": (a, b), "test": (b, n)}.items():
        for o in range(lo, hi, h):
            L = min(h, hi - o); truth = y.iloc[o:o + L].to_numpy()
            for nm, f in POINT.items():
                fc[nm][part].append((f(s.iloc[:o].to_numpy(), L, m), truth))
            if ok:
                try:
                    q = lgbm_quantiles(s.iloc[:o], L, obs.iloc[:o])
                    fc["LightGBM quantile"][part].append((q, truth)); fc[PROPOSED][part].append((q[1], truth))
                except ValueError:
                    ok = False
    rows, half = [], {}
    cat = lambda part, nm, j=None: np.concatenate([(p if j is None else p[j]) for p, _ in fc[nm][part]])
    truth_t = np.concatenate([t for _, t in fc["Seasonal naive"]["test"]])
    for nm in POINT:
        res = np.abs(np.concatenate([t - p for p, t in fc[nm]["val"]])); res = res[~np.isnan(res)]
        half[nm] = float(np.quantile(res, .8)) if len(res) else 0.0
        P = cat("test", nm)
        rows.append(_row(nm, P - half[nm], P, P + half[nm], truth_t))
    if ok:
        rows.append(_row("LightGBM quantile", cat("test", "LightGBM quantile", 0),
                         cat("test", "LightGBM quantile", 1), cat("test", "LightGBM quantile", 2), truth_t))
        vres = np.concatenate([np.abs(t - p) for p, t in fc[PROPOSED]["val"]])
        out, hist, a_t = aci(vres[~np.isnan(vres)], [(p, t) for p, t in fc[PROPOSED]["test"]])
        rows.append(_row(PROPOSED, np.concatenate([o[0] for o in out]), cat("test", PROPOSED),
                         np.concatenate([o[1] for o in out]), truth_t))
        half[PROPOSED] = float(np.quantile(hist, min(max(1 - a_t, 0), 1)))
    return pd.DataFrame(rows).round(3), half

def forecast(frame, h, freq, method, half):
    y, s, obs = _filled(frame)
    idx = pd.date_range(s.index[-1], periods=h + 1, freq=s.index.freq)[1:]
    if method.startswith("LightGBM"):
        q = lgbm_quantiles(s, h, obs)
        med, lo, hi = q[1], (q[0] if method == "LightGBM quantile" else q[1] - half), \
                      (q[2] if method == "LightGBM quantile" else q[1] + half)
    else:
        med = POINT[method](s.to_numpy(), h, SEASON[freq]); lo, hi = med - half, med + half
    return pd.DataFrame({"lower": np.clip(lo, 0, None), "median": np.clip(med, 0, None),
                         "upper": np.clip(hi, 0, None)}, index=idx)
