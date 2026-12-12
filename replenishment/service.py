import json
from datetime import date
import numpy as np
from database.models import (Batch, DemandRecord, ForecastRun, Medicine, PurchaseOrder, ReplenishmentRun,
                             StockBalance, Supplier)
from authentication.permissions import audit, require
from replenishment import engine as E

def add_supplier(s, user_id, name, lead_days):
    require(s, user_id, "manage_stock")
    if not name.strip() or int(lead_days) < 1:
        raise ValueError("Enter a supplier name and a lead time of at least 1 day.")
    if s.query(Supplier).filter_by(name=name.strip()).first():
        raise ValueError("That supplier already exists.")
    s.add(Supplier(name=name.strip(), lead_time_days=int(lead_days)))
    audit(s, user_id, f"added supplier {name.strip()}"); s.commit()

def create_po(s, user_id, med, dept, supplier_id, qty, expected):
    require(s, user_id, "manage_stock", dept)
    if int(qty) <= 0:
        raise ValueError("Quantity must be a positive number.")
    s.add(PurchaseOrder(medicine_id=med, department_id=dept, supplier_id=supplier_id, quantity=int(qty),
                        expected_date=expected, created_by=user_id))
    audit(s, user_id, f"created purchase order for {int(qty)} units"); s.commit()

def demand_path(s, med, dept, H):
    """Module 5 forecast if a daily run exists, else recent demand. Returns (mu, sigma, source)."""
    run = (s.query(ForecastRun).filter_by(medicine_id=med, department_id=dept, freq="D")
           .order_by(ForecastRun.id.desc()).first())
    if run:
        f = json.loads(run.forecast)
        mu = np.array([x["median"] for x in f], float)
        sg = np.array([(x["upper"] - x["lower"]) / 2.563 for x in f], float)
        pad = lambda a: np.concatenate([a, np.full(max(H - len(a), 0), a[-7:].mean())])[:H]
        return pad(mu), pad(sg), f"Module 5 forecast run #{run.id} ({run.data_source})"
    vals = []
    for r in (s.query(DemandRecord).filter_by(medicine_id=med, department_id=dept)
              .order_by(DemandRecord.day.desc()).limit(56)):
        v = r.requested if r.requested is not None else (None if r.stockout else r.issued)
        if v is not None:
            vals.append(v)
    if not vals:
        raise ValueError("No demand data or forecast for this medicine and department. Import data in Demand Forecast first.")
    return np.full(H, np.mean(vals)), np.full(H, np.std(vals)), "average of the last 56 days of imported demand"

def run(s, user_id, med, dept, supplier_id, **params):
    require(s, user_id, "manage_stock", dept)
    p = {**E.DEFAULTS, **params}
    medicine, sup, today = s.get(Medicine, med), s.get(Supplier, supplier_id), date.today()
    H = sup.lead_time_days + int(p["review_days"])
    mu, sigma, src = demand_path(s, med, dept, H)
    batches = [(b.quantity, 0, (bt.expiry_date - today).days) for b, bt in
               s.query(StockBalance, Batch).join(Batch, Batch.id == StockBalance.batch_id)
               .filter(Batch.medicine_id == med, StockBalance.department_id == dept,
                       StockBalance.quantity > 0, Batch.expiry_date >= today)]
    pos = []
    for po in s.query(PurchaseOrder).filter_by(medicine_id=med, department_id=dept, status="open"):
        a = max((po.expected_date - today).days, 0)
        pos.append((po.quantity, a, a + int(p["shelf_days"])))
    table, info = E.recommend(batches, pos, mu, sigma, sup.lead_time_days, medicine.criticality, p)
    best = table.set_index("Policy")
    q, fc = int(best.loc[E.PROPOSED, "Order qty"]), int(best.loc["Forecast-based", "Order qty"])
    why = [f"On hand: {info['on_hand']} units; on order: {info['on_order']}. A basic policy counts all "
           f"{info['ip']} as available.",
           f"Expected demand over the next {info['horizon']} days (supplier lead time {sup.lead_time_days} days "
           f"plus a {int(p['review_days'])}-day review window): about {info['demand']} units "
           f"(80% range {info['demand_lo']} to {info['demand_hi']}).",
           f"About {info['expiring']} on-hand units are expected to expire unused inside that window, "
           f"so usable stock is about {info['usable']}.",
           f"Recommended order: {q} units (basic forecast-based policy: {fc})."
           + (" The difference comes from stock that cannot be used before expiry." if q != fc else "")]
    assumptions = [f"Demand source: {src}. Forecast steps are used in order starting today.",
        f"Medicine criticality {medicine.criticality}: service factor z={E.Z[medicine.criticality]}, "
        f"shortage cost {E.SHORT[medicine.criticality]}x unit cost.",
        f"Unit cost {p['unit_cost']}, cost per order {p['order_cost']}, holding {p['hold_rate']*365:.0%} per year, "
        f"expiry write-off {p['expiry_mult']}x, emergency purchase {p['emergency_mult']}x, surplus after horizon "
        f"{p['leftover_mult']}x unit cost. Unit cost of consumed units is unavoidable and left out.",
        f"New deliveries are assumed to arrive with {int(p['shelf_days'])} days of shelf life. Open orders arrive on "
        "their expected date. No backorders are tracked. Quarantined and expired stock is excluded.",
        f"{int(p['scenarios'])} demand scenarios, normal daily demand cut at zero, same scenarios for every policy. "
        "Expiry after the planning window is not penalized.", "FEFO serves each unit of demand once."]
    s.add(ReplenishmentRun(user_id=user_id, medicine_id=med, department_id=dept,
        inputs=json.dumps({"supplier": sup.name, "params": {k: v for k, v in p.items()}, "assumptions": assumptions}),
        results=json.dumps({"policies": table.to_dict("records"), "info": info})))
    audit(s, user_id, f"replenishment comparison, proposed order {q}"); s.commit()
    return table, info, why, assumptions
