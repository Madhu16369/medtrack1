import json
import pandas as pd
from database.models import GoodsReceipt, PurchaseOrder, Supplier, SupplierOutcome
from authentication.permissions import audit, require
from supplier_reliability import engine as E

MEASURES = ["On-time delivery", "Shelf-life compliance", "Delivery accepted", "No quality failure",
            "Quantity accuracy", "Return accepted by supplier"]
DERIVED = MEASURES[:5]       # computed from inspected deliveries; the last one is entered by hand

def add_history(s, user_id, supplier_id, measure, successes, failures, note=""):
    require(s, user_id, "manage_stock")
    successes, failures = int(successes), int(failures)
    if measure not in MEASURES or successes < 0 or failures < 0 or successes + failures == 0:
        raise ValueError("Choose a measure and enter counts of zero or more (not both zero).")
    s.add(SupplierOutcome(supplier_id=supplier_id, measure=measure, successes=successes, failures=failures,
                          note=note.strip() or None, recorded_by=user_id))
    audit(s, user_id, f"supplier history: {measure} +{successes} good, +{failures} bad"); s.commit()

def counts(s, supplier_id):
    """measure -> [successes, failures, from_deliveries, from_history]"""
    out = {m: [0, 0, 0, 0] for m in MEASURES}
    for r in s.query(GoodsReceipt).filter_by(supplier_id=supplier_id, status="decided"):
        ev, po = json.loads(r.evidence), s.get(PurchaseOrder, r.po_id)
        day = r.created_at.date()
        good = {"On-time delivery": day <= po.expected_date,
                "Shelf-life compliance": (r.expiry_date - day).days >= r.min_days,
                "Delivery accepted": r.decision != "Reject or return",
                "No quality failure": not ev["quality"],
                "Quantity accuracy": r.delivered_qty <= ev["qfull"]}   # over-delivery only; partial shipments are legitimate
        for m, ok in good.items():
            out[m][0 if ok else 1] += 1; out[m][2] += 1
    for o in s.query(SupplierOutcome).filter_by(supplier_id=supplier_id):
        out[o.measure][0] += o.successes; out[o.measure][1] += o.failures; out[o.measure][3] += o.successes + o.failures
    return out

def summary(s, supplier_id, prior_mean=0.8, strength=4.0):
    a0, b0 = E.prior(prior_mean, strength)
    rows = []
    for m, (su, fa, nd, nh) in counts(s, supplier_id).items():
        n = su + fa
        p = E.posterior(a0, b0, su, fa)
        rows.append({"Measure": m, "Good outcomes": su, "Bad outcomes": fa, "Observations": n,
            "Raw rate": round(su / n, 3) if n else None, "Posterior mean": round(p["mean"], 3),
            "95% credible interval": f"{p['lo']:.2f} to {p['hi']:.2f}", "Evidence": E.evidence(n),
            "From deliveries / history": f"{nd} / {nh}", "_a": p["alpha"], "_b": p["beta"]})
    return rows

def summary_line(s, supplier_id):
    """One line for the goods-receipt screen. Information only: it never changes a decision."""
    rows = {r["Measure"]: r for r in summary(s, supplier_id)}
    return "; ".join(f"{m}: {rows[m]['Posterior mean']} (95% {rows[m]['95% credible interval']}, {rows[m]['Evidence'].lower()} evidence, n={rows[m]['Observations']})"
                     for m in ("On-time delivery", "Shelf-life compliance", "No quality failure"))

def compare(s, a_id, b_id, measure, prior_mean=0.8, strength=4.0):
    pick = lambda i: next(r for r in summary(s, i, prior_mean, strength) if r["Measure"] == measure)
    a, b = pick(a_id), pick(b_id)
    return a, b, E.prob_better(a["_a"], a["_b"], b["_a"], b["_b"])
