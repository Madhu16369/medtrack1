"""Scenario-based (newsvendor-style) replenishment. Pure numpy; no database."""
import numpy as np
import pandas as pd

Z = {"Critical": 2.33, "Essential": 1.645, "Routine": 1.28}      # service-level factor
SHORT = {"Critical": 10.0, "Essential": 5.0, "Routine": 2.0}     # shortage cost, x unit cost
PROPOSED = "Shelf-life-aware (proposed)"
DEFAULTS = dict(unit_cost=10.0, order_cost=50.0, review_days=14, shelf_days=365, scenarios=400,
                hold_rate=0.25 / 365, expiry_mult=1.0, emergency_mult=2.0, leftover_mult=0.15, seed=0)

def draws(mu, sigma, n, seed):
    """Common random numbers: every policy is scored on the same demand scenarios."""
    return np.clip(np.random.default_rng(seed).normal(mu, np.maximum(sigma, 1e-9), (n, len(mu))), 0, None)

def simulate(batches, d, lead, Q, shelf):
    """FEFO consumption of (qty, arrival_day, expiry_day) batches. Each unit of demand is served
    once, from the earliest-expiring batch that has arrived and not expired."""
    bl = sorted(list(batches) + ([(Q, lead, lead + shelf)] if Q > 0 else []), key=lambda b: b[2])
    n, H = d.shape
    inv = np.zeros((n, len(bl)))
    expired, short_e, short_r, held, sdays = (np.zeros(n) for _ in range(5))
    for t in range(H):
        for j, (q, a, e) in enumerate(bl):
            if a == t:
                inv[:, j] += q
            if e <= t:
                expired += inv[:, j]; inv[:, j] = 0
        r = d[:, t].copy()
        for j in range(len(bl)):
            take = np.minimum(inv[:, j], r); inv[:, j] -= take; r -= take
        (short_e if t < lead else short_r).__iadd__(r)
        held += inv.sum(axis=1)
        sdays += r > 1e-9
    short = short_e + short_r
    return dict(expired=expired.mean(), short_e=short_e.mean(), short_r=short_r.mean(),
                held=held.mean(), left=inv.sum(axis=1).mean(), shortage=short.mean(),
                no_short=float((short < 1e-9).mean()), short_days=sdays.mean())

def costs(r, Q, crit, p):
    u = p["unit_cost"]
    return {"Ordering": p["order_cost"] * (Q > 0), "Holding": r["held"] * p["hold_rate"] * u,
            "Expiry": r["expired"] * u * p["expiry_mult"], "Emergency": r["short_e"] * u * p["emergency_mult"],
            "Shortage": r["short_r"] * u * SHORT[crit], "Surplus after horizon": r["left"] * u * p["leftover_mult"]}

def recommend(batches, pos, mu, sigma, lead, crit, p):
    """batches: on-hand (qty, 0, expiry_day). pos: open orders (qty, arrival_day, expiry_day)."""
    p = {**DEFAULTS, **p}
    H, R, z = len(mu), p["review_days"], Z[crit]
    oh, oo = sum(b[0] for b in batches), sum(b[0] for b in pos)
    ip = oh + oo                                    # IP = OH + OO - BO (no backorders are tracked)
    arr = list(batches) + [b for b in pos if b[1] < H]
    d = draws(mu, sigma, p["scenarios"], p["seed"])
    dbar, sd = float(mu.mean()), float(sigma.mean())
    S_fc = float(mu.sum() + z * np.sqrt((sigma ** 2).sum()))
    rop = dbar * lead + z * sd * np.sqrt(lead)
    Q = {"Min-max (fixed)": max(0, dbar * (lead + R + 14) - ip) if ip <= dbar * lead else 0,
         "Reorder point": max(0, rop + dbar * R - ip) if ip <= rop else 0,
         "Forecast-based": max(0, S_fc - ip)}
    cand = np.unique(np.round(np.linspace(0, max(2 * dbar * H, 10), 41)).astype(int))
    tot = lambda q: sum(costs(simulate(arr, d, lead, q, p["shelf_days"]), q, crit, p).values())
    Q[PROPOSED] = int(min(cand, key=tot))
    rows = []
    for name, q in Q.items():
        q = int(np.ceil(q)); r = simulate(arr, d, lead, q, p["shelf_days"]); c = costs(r, q, crit, p)
        rows.append({"Policy": name, "Order qty": q, "Expected total cost": round(sum(c.values()), 1),
            **{k: round(v, 1) for k, v in c.items()}, "Expected shortage units": round(r["shortage"], 1),
            "Expected expired units": round(r["expired"], 1), "Scenarios without shortage": round(r["no_short"], 3)})
    r0 = simulate(arr, d, lead, 0, p["shelf_days"])
    return pd.DataFrame(rows), dict(on_hand=oh, on_order=oo, ip=ip, expiring=round(r0["expired"], 1),
        usable=round(max(oh - r0["expired"], 0), 1), demand=round(float(mu.sum()), 1),
        demand_hi=round(float(mu.sum() + 1.28 * np.sqrt((sigma ** 2).sum())), 1),
        demand_lo=round(float(max(mu.sum() - 1.28 * np.sqrt((sigma ** 2).sum()), 0)), 1), horizon=H)
