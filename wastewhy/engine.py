"""WasteWhy: counterfactual wastage attribution. Pure functions, no database.
This is a counterfactual PERFORMANCE decomposition (Shapley over interventions),
not SHAP feature importance, and it does not prove real-world causation."""
import itertools, math, random

FACTORS = {"fefo": "Better FEFO compliance", "transfer": "Earlier redistribution",
           "order": "Smaller procurement", "acceptance": "Rejecting short-dated stock"}
DEFAULTS = {"buffer_days": 7, "transfer_days": 30, "short_days": 90, "window": 28}

def story(received, recv_day, expiry_day, wasted, events, **p):
    """events: (kind, day, qty); kind = this (home issue from this batch), later (home issue
    from a later-expiring batch while this one was in stock), other (issue in another department)."""
    p = {**DEFAULTS, **p}
    lo = expiry_day - p["window"]
    rate = lambda kinds: sum(q for k, d, q in events if k in kinds and lo <= d <= expiry_day) / p["window"]
    fefo = sum(q for k, d, q in events if k == "later" and recv_day <= d <= expiry_day)
    caps = {"fefo": fefo,
            "transfer": rate({"other"}) * p["transfer_days"],
            "order": max(0, wasted - rate({"this", "later"}) * p["buffer_days"]),
            "acceptance": wasted if expiry_day - recv_day < p["short_days"] else 0}
    return {"received": received, "wasted": wasted, "caps": {k: min(wasted, round(v)) for k, v in caps.items()}}

def value(w, caps, S):
    """Units of wastage avoided when the interventions in S are applied together."""
    return min(w, sum(caps[f] for f in S))

def shapley(w, caps):
    n, names = len(caps), list(caps)
    phi = {}
    for i in names:
        rest = [f for f in names if f != i]
        phi[i] = sum(math.factorial(len(S)) * math.factorial(n - len(S) - 1) / math.factorial(n)
                     * (value(w, caps, S + (i,)) - value(w, caps, S))
                     for r in range(n) for S in itertools.combinations(rest, r))
    return phi

def classify(w, caps):
    share = value(w, caps, list(caps)) / w if w else 0
    return "avoidable" if share >= 0.8 else "partially avoidable" if share >= 0.2 else "unavoidable"

def analyse(st):
    w, caps = st["wasted"], st["caps"]
    phi = shapley(w, caps)
    avoided = value(w, caps, list(caps))
    return {**st, "phi": phi, "avoidable": avoided, "unavoidable": w - avoided,
            "alone": {f: value(w, caps, [f]) for f in caps}, "class": classify(w, caps)}

def explain(a):
    if not a["wasted"]:
        return "No wastage for this batch."
    top = sorted(a["phi"].items(), key=lambda x: -x[1])
    txt = [f"{a['wasted']} units were wasted: {a['class']} ({a['avoidable']} avoidable, {a['unavoidable']} not)."]
    txt += [f"{FACTORS[f]}: contribution {v:.1f} units (alone it would avoid {a['alone'][f]})." for f, v in top if v > 0]
    return " ".join(txt) + " Estimates come from replaying ledger events under stated assumptions; they are not proof of cause."

def planted(rng, truth=None):
    """One synthetic batch whose causes are planted. Returns (inputs for story(), planted caps)."""
    life, home, other = rng.randint(60, 150), rng.uniform(4, 12), rng.uniform(0, 5)
    fefo_units = rng.choice([0, 0, rng.randint(15, 60)])
    recv_day, expiry = 0, life
    ev, used = [], 0
    for d in range(life):
        q = rng.randint(0, int(2 * home)); used += q
        ev.append(("this", d, q))
        if other and rng.random() < .8:
            ev.append(("other", d, rng.randint(0, int(2 * other))))
    for _ in range(3 if fefo_units else 0):
        ev.append(("later", rng.randint(0, life - 1), fefo_units // 3))
    extra = rng.randint(0, 120)
    received = used + extra
    wasted = received - used
    short = rng.random() < .3
    if short:
        expiry = recv_day + rng.randint(40, 89)
        ev = [e for e in ev if e[1] <= expiry]
    inp = dict(received=received, recv_day=recv_day, expiry_day=expiry, wasted=wasted, events=ev)
    truth = {"fefo": fefo_units if fefo_units else 0, "transfer": 0.8 * (int(2 * other) / 2) * DEFAULTS["transfer_days"],
             "order": max(0, wasted - (int(2 * home) / 2) * DEFAULTS["buffer_days"]),
             "acceptance": wasted if expiry - recv_day < DEFAULTS["short_days"] else 0}
    return inp, {k: min(wasted, round(v)) for k, v in truth.items()}

def validate(n=200, seed=1):
    """Compares recovered attribution with attribution computed from the PLANTED causes (generator
    parameters, not the noisy events). Error is the mean absolute difference in units / wasted units."""
    rng, errs, hits = random.Random(seed), [], 0
    for _ in range(n):
        inp, truth = planted(rng)
        if inp["wasted"] == 0:
            continue
        est, w = analyse(story(**inp)), inp["wasted"]
        ref = shapley(w, truth)
        errs.append(sum(abs(est["phi"][f] - ref[f]) for f in truth) / w)
        hits += max(est["phi"], key=est["phi"].get) == max(ref, key=ref.get)
    return {"scenarios": len(errs), "mean_abs_share_error": round(sum(errs) / len(errs), 4),
            "top_factor_agreement": round(hits / len(errs), 3)}
