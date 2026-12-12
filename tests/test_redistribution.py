from datetime import date, timedelta
import pytest
from authentication import approvals, login
from database.models import ApprovalRequest, Department
from forecasting import service as fsvc
from inventory import stock_service as stock
from medicine_master import medicine_service as ms
from redistribution import engine as E, service as svc
from tests.test_authentication import env
from tests.test_barcode import DATA

def stock_rows(spec):          # (dept, med, batch, qty, days)
    return E.build_state([dict(dept=d, med=m, batch=b, qty=q, days=e) for d, m, b, q, e in spec])

def test_fefo_counts_expiry_and_shortage():
    short, exp = E.fefo([(100, 5)], 5, 10)
    assert (round(short), round(exp)) == (25, 75)

def test_plan_respects_reserve_batches_and_beats_nothing():
    st = stock_rows([(1, 1, 10, 200, 100), (1, 1, 11, 50, 20), (2, 1, 12, 20, 100)])
    rate = {(1, 1): (2.0, 0.5), (2, 1): (10.0, 2.0)}
    table, plans, info = E.compare(st, rate, {1: "Essential"}, {})
    lines = plans["OR-Tools optimization"]
    moved = sum(l["qty"] for l in lines)
    assert 0 < moved <= info[(1, 1)]["S"]                          # never below demand plus reserve
    assert all(l["qty"] <= q for l in lines for q, _, b in st[(1, 1)] if b == l["batch"])
    assert all(l["days"] >= 14 for l in lines)
    rows = table.set_index("Strategy")
    assert rows.loc["OR-Tools optimization", "Projected shortage"] < rows.loc["No redistribution", "Projected shortage"]
    assert rows.loc["OR-Tools optimization", "Projected shortage"] <= rows.loc["Greedy redistribution", "Projected shortage"] + 1e-6
    assert min(l["days"] for l in lines) == 20 or moved > 50       # earlier-expiring batch is used first

def test_critical_medicine_gets_scarce_units_first():
    st = stock_rows([(1, 1, 10, 500, 100), (1, 2, 11, 500, 100), (2, 1, 12, 0, 100), (2, 2, 13, 0, 100)])
    st = {k: v for k, v in st.items() if v[0][0] > 0}
    rate = {(1, 1): (1.0, 0.0), (1, 2): (1.0, 0.0), (2, 1): (10.0, 0.0), (2, 2): (10.0, 0.0)}
    _, plans, _ = E.compare(st, rate, {1: "Critical", 2: "Routine"}, {"max_units": 100})
    by = {}
    for l in plans["OR-Tools optimization"]:
        by[l["med"]] = by.get(l["med"], 0) + l["qty"]
    assert by.get(1, 0) == 100 and by.get(2, 0) == 0

def test_plan_to_approval_to_ledger(env):
    s, ph, mg, icu, er = env
    ph2 = login.add_user(s, "ph2", "password123", "Pharmacist", [icu.id, er.id])
    mg2 = login.add_user(s, "mg2", "password123", "Pharmacy Manager", [icu.id, er.id]); s.commit()
    med = ms.save_medicine(s, ph2.id, dict(DATA))
    b = ms.add_batch(s, ph2.id, med.id, "R1", date.today() + timedelta(days=200))
    stock.record(s, ph2.id, "Receipt", b.id, icu.id, 600, "GRN-ICU")
    b2 = ms.add_batch(s, ph2.id, med.id, "R2", date.today() + timedelta(days=200))
    stock.record(s, ph2.id, "Receipt", b2.id, er.id, 30, "GRN-ER")
    for d in (icu, er):
        fsvc.import_frame(s, ph2.id, med.id, d.id, fsvc.simulate(42), "simulated seed=42", True, 42)
    res = svc.run(s, ph2.id)
    assert res["plan"] and res["table"].set_index("Strategy").loc["OR-Tools optimization", "Shortage reduction %"] > 50
    done, skipped = svc.request_plan(s, ph2.id, res["plan"])
    assert done == len(res["plan"]) and skipped == 0
    req = s.query(ApprovalRequest).filter_by(operation="transfer").first()
    approvals.decide(s, mg2.id, req.id, True)
    stock.execute(s, ph2.id, req.id, f"Approval #{req.id}")
    assert stock.reconcile(s) == []
    with pytest.raises(PermissionError):
        svc.run(s, mg.id + 999)
