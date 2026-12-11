from datetime import date, timedelta
import pytest
from database.models import Batch, FefoOverride, StockBalance
from inventory import fefo_service as fefo, stock_service as stock
from medicine_master import medicine_service as ms
from tests.test_authentication import env
from tests.test_barcode import DATA

def three_batches(s, ph, icu):
    med = ms.save_medicine(s, ph.id, dict(DATA))
    out = {}
    for no, days in [("LATE", 300), ("SOON", 40), ("MID", 100)]:   # registered out of order
        out[no] = ms.add_batch(s, ph.id, med.id, no, date.today() + timedelta(days=days))
        stock.record(s, ph.id, "Receipt", out[no].id, icu.id, 10, "GRN-" + no)
    return med, out

def qty(s, b, d):
    return s.get(StockBalance, (b.id, d.id)).quantity

def test_earliest_expiry_first(env):
    s, ph, _, icu, _ = env
    med, b = three_batches(s, ph, icu)
    fefo.issue(s, ph.id, med.id, icu.id, 15, "RX1")
    assert (qty(s, b["SOON"], icu), qty(s, b["MID"], icu), qty(s, b["LATE"], icu)) == (0, 5, 10)
    assert stock.reconcile(s) == []

def test_blocked_batches_and_shortage(env):
    s, ph, _, icu, _ = env
    med, b = three_batches(s, ph, icu)
    stock.record(s, ph.id, "Quarantine", b["MID"].id, icu.id, 10, "QC hold")
    s.get(Batch, b["LATE"].id).expiry_date = date.today() - timedelta(days=1)
    s.commit()
    with pytest.raises(ValueError, match="Short by 5"):
        fefo.issue(s, ph.id, med.id, icu.id, 15, "RX2")   # only SOON (10) is eligible
    assert qty(s, b["SOON"], icu) == 10                    # nothing was issued
    fefo.issue(s, ph.id, med.id, icu.id, 10, "RX3")

def test_override_needs_reason_and_is_logged(env):
    s, ph, _, icu, _ = env
    med, b = three_batches(s, ph, icu)
    with pytest.raises(ValueError, match="reason"):
        fefo.issue(s, ph.id, med.id, icu.id, 2, "RX4", b["LATE"].id, "no")
    fefo.issue(s, ph.id, med.id, icu.id, 2, "RX5", b["LATE"].id, "Patient needs sealed vials")
    o = s.query(FefoOverride).one()
    assert (o.user_id, o.recommended_batch_id, o.chosen_batch_id) == (ph.id, b["SOON"].id, b["LATE"].id)
    assert qty(s, b["SOON"], icu) == 10 and qty(s, b["LATE"], icu) == 8
