from datetime import date, timedelta
import pytest
from authentication import login
from goods_receipt import service as g
from replenishment import service as rsvc
from supplier_reliability import engine as E, service as svc
from tests.test_authentication import env
from tests.test_goods_receipt import base, delivery

def test_beta_binomial_math_and_shrinkage():
    a0, b0 = E.prior(0.8, 4)
    assert (a0, b0) == pytest.approx((3.2, 0.8))
    small = E.posterior(a0, b0, 3, 0)          # 3 of 3
    big = E.posterior(a0, b0, 90, 10)          # 90 of 100
    assert small["alpha"] == pytest.approx(6.2) and small["mean"] == pytest.approx(6.2 / 7.0)
    assert small["mean"] < 1.0                                  # does not trust a perfect record of 3
    assert (small["hi"] - small["lo"]) > 3 * (big["hi"] - big["lo"])
    assert 0.3 < E.prob_better(small["alpha"], small["beta"], big["alpha"], big["beta"]) < 0.65
    assert E.evidence(3) == "Thin" and E.evidence(100) == "Good"

def test_counts_combine_inspected_deliveries_and_history(env):
    s, ph, _, icu, _ = env
    med, po = base(s, ph, icu, onhand=0)
    sup = s.query(rsvc.Supplier).one()
    late = rsvc.create_po(s, ph.id, med.id, icu.id, sup.id, 50, date.today() - timedelta(days=3))
    r1 = g.create(s, ph.id, po.id, **delivery(med, batch_no="A1"))
    r2 = g.create(s, ph.id, po.id, **delivery(med, batch_no="A2", packaging_ok=False, days=60))
    for r in (r1, r2):
        g.decide(s, ph.id, r.id, g.REJECT, 0, "rejected for the test")
    svc.add_history(s, ph.id, sup.id, "Return accepted by supplier", 4, 1, "contract file")
    c = svc.counts(s, sup.id)
    assert c["On-time delivery"][:2] == [2, 0] and c["Shelf-life compliance"][:2] == [1, 1]
    assert c["No quality failure"][:2] == [1, 1] and c["Delivery accepted"][:2] == [0, 2]
    assert c["Return accepted by supplier"] == [4, 1, 0, 5]
    rows = {r["Measure"]: r for r in svc.summary(s, sup.id)}
    assert rows["Shelf-life compliance"]["Evidence"] == "Thin" and len(rows) == 6

def test_reliability_is_information_only_in_goods_receipt(env):
    s, ph, _, icu, _ = env
    med, po = base(s, ph, icu, onhand=0)
    sup = s.query(rsvc.Supplier).one()
    first = g.create(s, ph.id, po.id, **delivery(med, batch_no="B1"))
    for m in svc.MEASURES:
        svc.add_history(s, ph.id, sup.id, m, 0, 30, "very bad history")
    second = g.create(s, ph.id, po.id, **delivery(med, batch_no="B2"))
    assert (second.recommended, second.recommended_qty) == (first.recommended, first.recommended_qty)
    detail = next(c for c in g.assess(s, second)["checks"] if c["Check"] == "Supplier reliability")["Detail"]
    assert "Information only" in detail and "On-time delivery" in detail

def test_history_needs_stock_permission(env):
    s, ph, *_ = env
    admin = login.add_user(s, "adminx", "password123", "Administrator", []); s.commit()
    s.add(rsvc.Supplier(name="X", lead_time_days=5)); s.commit()
    with pytest.raises(PermissionError):
        svc.add_history(s, admin.id, 1, "On-time delivery", 1, 0)
