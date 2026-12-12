"""Inter-department redistribution. Pure Python plus OR-Tools CP-SAT; no database."""
import math
from collections import defaultdict
import pandas as pd
from ortools.sat.python import cp_model

Z = {"Critical": 2.33, "Essential": 1.645, "Routine": 1.28}
W = {"Critical": 3, "Essential": 2, "Routine": 1}
DEFAULTS = dict(horizon=28, min_days=14, transfer_cost=1.0, max_units=0)
BIG = 10_000          # reward per unit of shortage covered; always outweighs transfer cost

def fefo(batches, rate, T):
    """Deterministic FEFO over T days at a constant daily rate -> (shortage, expired)."""
    bl = sorted(([q, e] for q, e in batches if q > 0), key=lambda b: b[1])
    short = expired = 0.0
    for t in range(T):
        for b in bl:
            if b[1] <= t:
                expired += b[0]; b[0] = 0
        need = rate
        for b in bl:
            take = min(b[0], need); b[0] -= take; need -= take
        short += need
    return short, expired

def build_state(stock):
    st = defaultdict(list)
    for r in stock:
        st[(r["dept"], r["med"])].append([r["qty"], r["days"], r["batch"]])
    return st

def analyse(state, rate, crit, p):
    """Per department and medicine: projected shortage D and transferable surplus S.
    Surplus keeps the projected demand plus a safety reserve at the source."""
    T, out = p["horizon"], {}
    for key, (r, sg) in rate.items():
        bl = state.get(key, [])
        short, exp = fefo([(q, e) for q, e, _ in bl], r, T)
        usable = sum(q for q, _, _ in bl)
        reserve = math.ceil(Z[crit[key[1]]] * sg * math.sqrt(T))
        out[key] = dict(rate=r, usable=usable, short=short, expired=exp, reserve=reserve,
                        D=max(0, math.ceil(short - 1e-6)), S=max(0, math.floor(usable - r * T - reserve)))
    return out

def _candidates(state, info, p):
    out = []
    for (i, mm), bl in state.items():
        if info.get((i, mm), {}).get("S", 0) <= 0:
            continue
        for q, e, b in bl:
            if e < p["min_days"]:
                continue                                  # too little shelf life to move
            for (j, m2), dj in info.items():
                if m2 == mm and j != i and dj["D"] > 0:
                    ub = min(q, dj["D"], info[(i, mm)]["S"], int(dj["rate"] * e))  # destination must use it before expiry
                    if ub > 0:
                        out.append((i, j, mm, b, q, e, ub))
    return out

def _line(c, qty):
    return {"src": c[0], "dst": c[1], "med": c[2], "batch": c[3], "qty": int(qty), "days": c[5]}

def optimise(state, info, crit, p):
    cands = _candidates(state, info, p)
    if not cands:
        return []
    m = cp_model.CpModel()
    x = [m.NewIntVar(0, c[6], f"x{k}") for k, c in enumerate(cands)]
    groups = defaultdict(list)
    for k, (i, j, mm, b, q, e, ub) in enumerate(cands):
        groups[("batch", i, b, q)].append(k); groups[("src", i, mm, info[(i, mm)]["S"])].append(k)
        groups[("dst", j, mm, info[(j, mm)]["D"])].append(k)
    for key, ks in groups.items():
        m.Add(sum(x[k] for k in ks) <= key[3])            # batch stock, reserve, destination need
    if p["max_units"] > 0:
        m.Add(sum(x) <= int(p["max_units"]))
    m.Maximize(sum(x[k] * (BIG * W[crit[c[2]]] - int(100 * p["transfer_cost"]) - c[5])
                   for k, c in enumerate(cands)))          # prefer earlier-expiring batches
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 10
    solver.parameters.num_workers = 1
    if solver.Solve(m) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return []
    return [_line(c, solver.Value(x[k])) for k, c in enumerate(cands) if solver.Value(x[k]) > 0]

def greedy(state, info, crit, p):
    cands = _candidates(state, info, p)
    left = {("b", c[0], c[3]): c[4] for c in cands}
    S = {k: v["S"] for k, v in info.items()}; D = {k: v["D"] for k, v in info.items()}
    budget, lines = (p["max_units"] or float("inf")), []
    for (j, mm), dj in sorted(info.items(), key=lambda kv: (-W[crit[kv[0][1]]], -kv[1]["D"])):
        for c in sorted((c for c in cands if c[1] == j and c[2] == mm),
                        key=lambda c: (-info[(c[0], mm)]["S"], c[5])):
            take = int(min(left[("b", c[0], c[3])], S[(c[0], mm)], D[(j, mm)], int(dj["rate"] * c[5]), budget))
            if take > 0:
                lines.append(_line(c, take))
                left[("b", c[0], c[3])] -= take; S[(c[0], mm)] -= take; D[(j, mm)] -= take; budget -= take
    return lines

def apply(state, lines):
    st = {k: [b[:] for b in v] for k, v in state.items()}
    for l in lines:
        for b in st[(l["src"], l["med"])]:
            if b[2] == l["batch"]:
                b[0] -= l["qty"]
        dst = st.setdefault((l["dst"], l["med"]), [])
        tgt = next((b for b in dst if b[2] == l["batch"]), None)
        if tgt:
            tgt[0] += l["qty"]
        else:
            dst.append([l["qty"], l["days"], l["batch"]])
    return st

def evaluate(name, state, rate, crit, lines, p, base=None):
    st, T = apply(state, lines), p["horizon"]
    short = exp = cs = cd = 0.0
    for key, (r, _) in rate.items():
        s_, e_ = fefo([(q, e) for q, e, _ in st.get(key, [])], r, T)
        short += s_; exp += e_
        if crit[key[1]] == "Critical":
            cs += s_; cd += r * T
    moved = sum(l["qty"] for l in lines)
    return {"Strategy": name, "Units moved": moved, "Transfer lines": len(lines),
            "Transfer cost": round(moved * p["transfer_cost"], 1), "Projected shortage": round(short, 1),
            "Shortage reduction %": round(100 * (base - short) / base, 1) if base else 0.0,
            "Projected expired units": round(exp, 1),
            "Critical demand covered %": round(100 * (1 - cs / cd), 1) if cd else 100.0}

def compare(state, rate, crit, params):
    p = {**DEFAULTS, **params}
    info = analyse(state, rate, crit, p)
    plans = {"No redistribution": [], "Greedy redistribution": greedy(state, info, crit, p),
             "OR-Tools optimization": optimise(state, info, crit, p)}
    base = evaluate("", state, rate, crit, [], p)["Projected shortage"]
    table = pd.DataFrame([evaluate(n, state, rate, crit, l, p, base) for n, l in plans.items()])
    return table, plans, info
