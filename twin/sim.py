"""Digital twin: SimPy discrete-event model of two departments sharing one supplier.
ALL RESULTS ARE SIMULATED. They are not measurements of any real hospital."""
import math
import numpy as np
import simpy
from scipy import stats

SCENARIO = dict(days=365, mean_a=6, mean_b=3, cv=0.5, season=0.2, shift=0.5, shift_day=180,
                lead=5, delay_p=0.2, delay_days=7, shelf=90, short_p=0.25,
                transfer_cost=0.5, unit_cost=10.0, hold=0.02, penalty=15.0, emergency_mult=2.0,
                critical=False, init_stock=150, review=7, fefo_compliance=0.5)
BASE = dict(kind="fc", fefo=0, redist=0, shelf=0, accept=0)
POLICIES = {"Fixed Min-Max": dict(BASE, kind="minmax"), "Reorder Point": dict(BASE, kind="rop"),
            "Forecast-Based": BASE, "Forecast + FEFO": dict(BASE, fefo=1),
            "Forecast + Redistribution": dict(BASE, redist=1),
            "Integrated MedTrack": dict(BASE, fefo=1, redist=1, shelf=1, accept=1)}
ABLATION = {"Integrated (all modules)": POLICIES["Integrated MedTrack"],
            **{f"Integrated without {n}": dict(POLICIES["Integrated MedTrack"], **{k: 0})
               for k, n in [("fefo", "FEFO"), ("redist", "redistribution"),
                            ("shelf", "shelf-life ordering cap"), ("accept", "short-dated rejection")]}}

def scenario_draws(sc, seed):
    """Everything random is drawn here, so every policy sees identical demand and supplier conditions."""
    rng, T = np.random.default_rng(seed), sc["days"]
    t = np.arange(T)
    demand = []
    for i, m in enumerate((sc["mean_a"], sc["mean_b"])):
        mean = m * (1 + sc["season"] * np.sin(2 * np.pi * t / 90)) * np.where(
            t >= sc["shift_day"], 1 + sc["shift"] * (1 if i == 0 else -1), 1)
        demand.append(rng.poisson(mean * rng.gamma(1 / sc["cv"] ** 2, sc["cv"] ** 2, T)))
    N = 400
    return dict(demand=demand, pick=rng.random((2, T)),
                lead=rng.integers(max(1, sc["lead"] - 2), sc["lead"] + 3, (2, N)),
                late=(rng.random((2, N)) < sc["delay_p"]) * rng.integers(2, sc["delay_days"] + 1, (2, N)),
                short=rng.random((2, N)) < sc["short_p"])

def simulate(sc, pol, seed):
    sc = {**SCENARIO, **sc}
    X, T, env = scenario_draws(sc, seed), sc["days"], simpy.Environment()
    prior, fc = [sc["mean_a"], sc["mean_b"]], [sc["mean_a"], sc["mean_b"]]
    stock = [[[sc["shelf"] * 0.7, sc["init_stock"]]] for _ in range(2)]
    inbound, orders = [0, 0], [0, 0]
    m = dict.fromkeys(["demand", "served", "short", "expired", "emergency", "holding", "transfer_units",
                       "rejected", "stockout_days", "inventory"], 0.0)
    onhand = lambda i: sum(q for _, q in stock[i])
    L, R = sc["lead"] + 2, sc["review"]

    def deliver(i, qty, life, wait):
        yield env.timeout(wait)
        inbound[i] -= qty
        if pol["accept"]:   # queue-aware: accept only what forecast demand can use before expiry
            keep = max(0, min(qty, math.floor(fc[i] * life * 0.9 - onhand(i))))
            m["rejected"] += qty - keep
            qty = keep
        if qty:
            stock[i].append([env.now + life, qty])

    def order(i, t):
        f, pos = (fc[i] if pol["kind"] == "fc" else prior[i]), onhand(i) + inbound[i]
        q = 0
        if pol["kind"] == "minmax" and t % R == 0 and pos < prior[i] * (L + 3):
            q = prior[i] * (L + R + 14) - pos
        elif pol["kind"] == "rop" and pos <= prior[i] * (L + 2):
            q = prior[i] * 10
        elif pol["kind"] == "fc" and t % R == 0:
            q = f * (L + R) + 1.65 * sc["cv"] * f * math.sqrt(L + R) - pos
        if pol["shelf"] and q > 0:
            q = min(q, max(0, f * 0.8 * sc["shelf"] - onhand(i)))
        q = math.ceil(q)
        if q > 0 and orders[i] < 399:
            k, orders[i] = orders[i], orders[i] + 1
            life = sc["shelf"] * (0.4 if X["short"][i][k] else 0.9)
            wait = int(X["lead"][i][k] + X["late"][i][k])
            inbound[i] += q
            env.process(deliver(i, q, life, wait))

    def move(a, b, t):
        surplus, need = onhand(a) - fc[a] * 12, fc[b] * L - onhand(b)
        q = math.floor(min(surplus, need))
        if q <= 0:
            return
        m["transfer_units"] += q
        for batch in sorted(stock[a]):
            take = min(batch[1], q)
            if take and batch[0] > t + 7:
                batch[1] -= take; q -= take
                stock[b].append([batch[0], take])
        stock[a] = [x for x in stock[a] if x[1] > 0]

    def clock():
        for t in range(T):
            for i in (0, 1):
                m["expired"] += sum(q for e, q in stock[i] if e <= t)
                stock[i] = [x for x in stock[i] if x[0] > t]
                d = int(X["demand"][i][t])
                oldest = pol["fefo"] or X["pick"][i][t] < sc["fefo_compliance"]
                got = 0
                for b in sorted(stock[i], reverse=not oldest):
                    take = min(b[1], d - got); b[1] -= take; got += take
                stock[i] = [x for x in stock[i] if x[1] > 0]
                m["demand"] += d; m["served"] += got; m["short"] += d - got
                m["stockout_days"] += d > got
                if sc["critical"]:
                    m["emergency"] += d - got
                fc[i] = 0.9 * fc[i] + 0.1 * d
                order(i, t)
            if pol["redist"] and t % R == 0:
                move(0, 1, t); move(1, 0, t)
            m["inventory"] += onhand(0) + onhand(1)
            yield env.timeout(1)
    env.process(clock())
    env.run()
    uc, short = sc["unit_cost"], m["short"]
    holding, expiry = m["inventory"] * sc["hold"], m["expired"] * uc
    emerg = m["emergency"] * uc * sc["emergency_mult"]
    lost = 0 if sc["critical"] else short * sc["penalty"]
    transfer = m["transfer_units"] * sc["transfer_cost"]
    return {"total_cost": holding + expiry + emerg + lost + transfer, "expired_qty": m["expired"],
            "expiry_cost": expiry, "critical_stockout_days": m["stockout_days"] if sc["critical"] else 0,
            "stockout_days": m["stockout_days"], "fill_rate": m["served"] / max(1, m["demand"]),
            "emergency_units": m["emergency"], "transfer_cost": transfer,
            "avg_inventory": m["inventory"] / T, "service_level": 1 - m["stockout_days"] / (2 * T),
            "demand": m["demand"]}

def ci(x):
    x = np.asarray(x, float); n = len(x)
    sd = x.std(ddof=1) if n > 1 else 0.0
    h = stats.t.ppf(0.975, n - 1) * sd / math.sqrt(n) if n > 1 else 0.0
    return {"mean": x.mean(), "sd": sd, "lo": x.mean() - h, "hi": x.mean() + h, "n": n}

def experiment(sc, policies, seeds):
    runs = {n: [simulate(sc, p, s) for s in seeds] for n, p in policies.items()}
    first = next(iter(runs))
    out = {"seeds": list(seeds), "scenario": {**SCENARIO, **sc}, "policies": policies, "summary": {}, "paired_vs_first": {}}
    for n, rs in runs.items():
        out["summary"][n] = {k: ci([r[k] for r in rs]) for k in rs[0]}
        out["paired_vs_first"][n] = ci([a["total_cost"] - b["total_cost"] for a, b in zip(rs, runs[first])])
    return out
