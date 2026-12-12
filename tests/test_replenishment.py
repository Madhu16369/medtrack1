from datetime import date, timedelta
import numpy as np
import pytest
from database.models import ReplenishmentRun
from forecasting import service as fsvc
from inventory import stock_service as stock
from medicine_master import medicine_service as ms
from replenishment import engine as E, service as svc
from tests.test_authentication import env
from tests.test_barcode import DATA

def test_fefo_serves_each_unit_once_and_counts_expiry():
    d = np.full((5, 20), 10.0)                       # 10 units a day, no randomness
    r = E.simulate([(100, 0, 5)], d, 7, 0, 365)      # 100 units expire on day 5
    assert r["expired"] == pytest.approx(50)         # 50 used, 50 expire unused
    assert r["shortage"] == pytest.approx(150)       # days 5..19 have no stock

def test_expiring_stock_is_not_counted_as_usable():
    mu, sg = np.full(21, 10.0), np.full(21, 2.0)
    near = [(300, 0, 3)]                             # 300 units that expire in 3 days
    table, info = E.recommend(near, [], mu, sg, 7, "Essential", {})
    q = table.set_index("Policy")["Order qty"]
    assert info["expiring"] > 250 and info["usable"] < 50
    assert q[E.PROPOSED] > q["Forecast-based"] + 100  # basic policy thinks 300 units are safe

def test_end_to_end_with_purchase_order(env):
    s, ph, _, icu, er = env
    med = ms.save_medicine(s, ph.id, dict(DATA))
    for no, days, qty in [("A", 20, 40), ("B", 70, 60), ("C", 300, 30)]:
        b = ms.add_batch(s, ph.id, med.id, no, date.today() + timedelta(days=days))
        stock.record(s, ph.id, "Receipt", b.id, icu.id, qty, "GRN-" + no)
    fsvc.import_frame(s, ph.id, med.id, icu.id, fsvc.simulate(42), "simulated seed=42", True, 42)
    svc.add_supplier(s, ph.id, "MediSupply", 14)
    sup = s.query(svc.Supplier).one()
    base, *_ = svc.run(s, ph.id, med.id, icu.id, sup.id)
    svc.create_po(s, ph.id, med.id, icu.id, sup.id, 150, date.today() + timedelta(days=10))
    with_po, info, why, assumptions = svc.run(s, ph.id, med.id, icu.id, sup.id)
    q = lambda t: t.set_index("Policy").loc[E.PROPOSED, "Order qty"]
    assert len(with_po) == 4 and info["on_order"] == 150 and q(with_po) < q(base)
    assert s.query(ReplenishmentRun).count() == 2 and assumptions and why
    print(base[["Policy", "Order qty", "Expected total cost", "Expected shortage units", "Expected expired units"]].to_string())
    print(with_po[["Policy", "Order qty", "Expected total cost", "Expected shortage units", "Expected expired units"]].to_string()); print(info)
    with pytest.raises(PermissionError):
        svc.run(s, ph.id, med.id, er.id, sup.id)
