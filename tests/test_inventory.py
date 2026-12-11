from datetime import date
import pytest
from database.models import ApprovalRequest, StockBalance, StockEvent
from authentication import approvals
from inventory import stock_service as stock
from medicine_master import medicine_service as ms
from tests.test_authentication import env
from tests.test_barcode import DATA

def test_issue_transfer_and_ledger(env):
    s, ph, mg, icu, er = env
    med = ms.save_medicine(s, ph.id, dict(DATA))
    b = ms.add_batch(s, ph.id, med.id, "B1", date(2099, 1, 1))
    stock.record(s, ph.id, "Receipt", b.id, icu.id, 100, "GRN1")
    stock.record(s, ph.id, "Issue", b.id, icu.id, 10, "RX1")
    for qty, ref in [(10, "RX1"), (500, "RX2")]:   # duplicate, then too much
        with pytest.raises(ValueError):
            stock.record(s, ph.id, "Issue", b.id, icu.id, qty, ref)
        s.rollback()
    stock.request_movement(s, ph.id, "transfer", b.id, icu.id, 5, "ER needs it", er.id)
    req = s.query(ApprovalRequest).one()
    with pytest.raises(ValueError):
        stock.execute(s, ph.id, req.id, "T1")
    s.rollback()
    approvals.decide(s, mg.id, req.id, True)
    stock.execute(s, ph.id, req.id, "T1")
    assert s.get(StockBalance, (b.id, icu.id)).quantity == 85
    assert s.get(StockBalance, (b.id, er.id)).quantity == 5
    assert stock.reconcile(s) == []
    s.delete(s.query(StockEvent).first())
    with pytest.raises(Exception, match="append-only"):
        s.commit()
