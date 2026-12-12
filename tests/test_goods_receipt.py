from datetime import date, timedelta
import pytest
from database.models import Batch, PurchaseOrder, StockBalance
from forecasting import service as fsvc
from inventory import stock_service as stock
from medicine_master import medicine_service as ms
from replenishment import service as rsvc
from goods_receipt import service as g
from tests.test_authentication import env
from tests.test_barcode import DATA

def base(s, ph, icu, onhand_days=300, onhand=100, po_qty=200):
    med = ms.save_medicine(s, ph.id, dict(DATA))
    if onhand:
        b = ms.add_batch(s, ph.id, med.id, "OLD", date.today() + timedelta(days=onhand_days))
        stock.record(s, ph.id, "Receipt", b.id, icu.id, onhand, "GRN-OLD")
    fsvc.import_frame(s, ph.id, med.id, icu.id, fsvc.simulate(42), "simulated seed=42", True, 42)
    rsvc.add_supplier(s, ph.id, "MediSupply", 14)
    sup = s.query(rsvc.Supplier).one()
    rsvc.create_po(s, ph.id, med.id, icu.id, sup.id, po_qty, date.today() + timedelta(days=5))
    return med, s.query(PurchaseOrder).one()

def delivery(med, days=365, qty=200, **kw):
    f = dict(medicine_id=med.id, batch_no="NEW1", manufacturer=DATA["manufacturer"], delivered_qty=qty,
             expiry_date=date.today() + timedelta(days=days), packaging_ok=True, storage_ok=True)
    return {**f, **kw}

def usable(s, med, dept):
    return sum(b.quantity for b in s.query(StockBalance).join(Batch, Batch.id == StockBalance.batch_id)
               .filter(Batch.medicine_id == med.id, StockBalance.department_id == dept.id)), \
           sum(b.quarantined for b in s.query(StockBalance).join(Batch, Batch.id == StockBalance.batch_id)
               .filter(Batch.medicine_id == med.id, StockBalance.department_id == dept.id))

def test_quality_failure_cannot_be_accepted_only_quarantined(env):
    s, ph, _, icu, _ = env
    med, po = base(s, ph, icu, onhand=0)
    r = g.create(s, ph.id, po.id, **delivery(med, packaging_ok=False))
    assert r.recommended == g.QUARANTINE
    with pytest.raises(ValueError, match="not allowed"):
        g.decide(s, ph.id, r.id, g.ACCEPT, 200, "I know best, accept anyway")
    g.decide(s, ph.id, r.id, g.QUARANTINE, 0)
    assert usable(s, med, icu) == (0, 200) and stock.reconcile(s) == []

def test_hard_failure_only_allows_rejection(env):
    s, ph, _, icu, _ = env
    med, po = base(s, ph, icu)
    r = g.create(s, ph.id, po.id, **delivery(med, manufacturer="Unknown Pharma"))
    assert r.recommended == g.REJECT
    with pytest.raises(ValueError):
        g.decide(s, ph.id, r.id, g.QUARANTINE, 0)
    g.decide(s, ph.id, r.id, g.REJECT, 0)
    assert usable(s, med, icu) == (100, 0)                          # nothing was added

def test_accept_over_delivery_and_deviation_rule(env):
    s, ph, _, icu, _ = env
    med, po = base(s, ph, icu, onhand=0, po_qty=200)
    r = g.create(s, ph.id, po.id, **delivery(med, qty=300, contract_flexible=True))
    assert r.recommended in (g.ACCEPT, g.PARTIAL)
    other = g.PARTIAL if r.recommended == g.ACCEPT else g.ACCEPT
    with pytest.raises(ValueError, match="reason"):
        g.decide(s, ph.id, r.id, g.PARTIAL, 50, "") if r.recommended == g.ACCEPT else g.decide(s, ph.id, r.id, g.ACCEPT, 0, "")
    g.decide(s, ph.id, r.id, r.recommended, r.recommended_qty)
    assert r.rejected_qty == 300 - r.accepted_qty
    if r.accepted_qty == 200:
        assert s.get(PurchaseOrder, po.id).status == "received"
    assert stock.reconcile(s) == []

def table(s, r):
    return {x["Strategy"]: x for x in g.assess(s, r)["table"]}

def test_queue_aware_cuts_waste_for_oversized_short_dated_batch(env):
    s, ph, _, icu, _ = env
    med, po = base(s, ph, icu, onhand_days=300, onhand=250, po_qty=200)
    r = g.create(s, ph.id, po.id, **delivery(med, days=20, short_waiver=True, contract_flexible=True))
    t = table(s, r)
    q, full = t["Queue-aware acceptance (proposed)"], t["Full acceptance"]
    assert q["Accepted qty"] < 200 and r.recommended in (g.PARTIAL, g.REJECT)
    assert q["Expected expired units"] < full["Expected expired units"]
    assert q["Inventory cost"] < full["Inventory cost"]

def test_queue_aware_accepts_short_dated_stock_that_will_sell(env):
    s, ph, _, icu, _ = env
    med, po = base(s, ph, icu, onhand=0, po_qty=200)
    r = g.create(s, ph.id, po.id, **delivery(med, days=100, short_waiver=True, contract_flexible=True))
    t = table(s, r)
    q, fixed = t["Queue-aware acceptance (proposed)"], t["Fixed remaining-shelf-life rule"]
    assert fixed["Accepted qty"] == 0                      # fixed 120-day rule rejects it
    assert q["Accepted qty"] == 200 and q["Inventory cost"] < fixed["Inventory cost"]
    print(t)
