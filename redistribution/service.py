import json
from datetime import date
from database.models import (Batch, DemandRecord, Department, Medicine, RedistributionRun, StockBalance)
from authentication.permissions import audit, can, require
from inventory import stock_service as stock
from redistribution import engine as E
from replenishment.service import demand_path

def gather(s, user, T):
    """Only departments this user can access are included, matching Module 1 access rules."""
    ids, today = [d.id for d in user.departments], date.today()
    q = (s.query(StockBalance, Batch, Medicine, Department)
         .join(Batch, Batch.id == StockBalance.batch_id).join(Medicine, Medicine.id == Batch.medicine_id)
         .join(Department, Department.id == StockBalance.department_id)
         .filter(StockBalance.department_id.in_(ids), StockBalance.quantity > 0, Batch.expiry_date >= today))
    stock_rows = [dict(dept=bal.department_id, med=m.id, batch=b.id, bno=b.batch_no, qty=bal.quantity,
                       days=(b.expiry_date - today).days) for bal, b, m, d in q]
    pairs = {(r["dept"], r["med"]) for r in stock_rows}
    pairs |= {(r[1], r[0]) for r in s.query(DemandRecord.medicine_id, DemandRecord.department_id)
              .filter(DemandRecord.department_id.in_(ids)).distinct()}
    rate, notes = {}, []
    for d, m in sorted(pairs):
        try:
            mu, sg, _ = demand_path(s, m, d, T)
            rate[(d, m)] = (float(mu.mean()), float(sg.mean()))
        except ValueError:
            notes.append((d, m))                    # unknown demand: never a source or destination
    meds = {m.id: m for m in s.query(Medicine).filter(Medicine.id.in_({m for _, m in rate}))}
    return stock_rows, rate, {k: v.criticality for k, v in meds.items()}, notes

def run(s, user_id, **params):
    user = require(s, user_id, "manage_stock")
    p = {**E.DEFAULTS, **params}
    stock_rows, rate, crit, notes = gather(s, user, int(p["horizon"]))
    state = E.build_state([r for r in stock_rows if (r["dept"], r["med"]) in rate])
    table, plans, info = E.compare(state, rate, crit, p)
    names = {d.id: d.name for d in s.query(Department)}
    meds = {m.id: f"{m.generic_name} {m.strength}" for m in s.query(Medicine)}
    bno = {r["batch"]: r["bno"] for r in stock_rows}
    show = lambda ls: [{"From": names[l["src"]], "To": names[l["dst"]], "Medicine": meds[l["med"]],
        "Batch": bno[l["batch"]], "Quantity": l["qty"], "Days to expiry": l["days"]} for l in ls]
    overview = [{"Department": names[d], "Medicine": meds[m], "Usable stock": v["usable"],
        "Demand/day": round(v["rate"], 1), "Projected shortage": round(v["short"], 1),
        "Transferable surplus": v["S"], "Reserve kept": v["reserve"],
        "Projected expired": round(v["expired"], 1),
        "Status": "Shortage" if v["D"] else "Surplus" if v["S"] else "Balanced"} for (d, m), v in sorted(info.items())]
    skipped = [f"{names[d]}: {meds[m]}" for d, m in notes]
    s.add(RedistributionRun(user_id=user_id, inputs=json.dumps({"params": p, "unknown_demand": skipped}),
        results=json.dumps({"table": table.to_dict("records"), "plan": show(plans["OR-Tools optimization"])})))
    audit(s, user_id, f"redistribution plan: {len(plans['OR-Tools optimization'])} lines"); s.commit()
    return dict(table=table, overview=overview, plan=plans["OR-Tools optimization"], plan_view=show(plans["OR-Tools optimization"]),
                greedy_view=show(plans["Greedy redistribution"]), skipped=skipped)

def request_plan(s, user_id, plan):
    """One approval request per plan line. Needs access to the source department."""
    user = require(s, user_id, "request_approval")
    done = skipped = 0
    for l in plan:
        if can(user, "request_approval", l["src"]):
            stock.request_movement(s, user_id, "transfer", l["batch"], l["src"], l["qty"],
                                   "Redistribution plan: projected shortage at destination", l["dst"])
            done += 1
        else:
            skipped += 1
    return done, skipped
