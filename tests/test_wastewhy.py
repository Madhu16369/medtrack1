from datetime import date, timedelta
from database.models import Batch
from inventory import stock_service as stock
from medicine_master import medicine_service as ms
from tests.test_authentication import env
from tests.test_barcode import DATA
from wastewhy import engine, service as svc

def test_shapley_is_efficient_and_overlap_is_shared():
    a = engine.analyse(engine.story(100, 0, 120, 70, [("other", 100, 3)] * 28 + [("later", 50, 20)]))
    assert round(sum(a["phi"].values()), 6) == a["avoidable"] == 70
    assert a["phi"]["fefo"] < a["phi"]["order"]

def test_planted_cause_validation():
    m = engine.validate(150, seed=3)
    assert m["mean_abs_share_error"] < 0.25 and m["top_factor_agreement"] > 0.7

def test_real_ledger_batch(env):
    s, ph, mg, icu, er = env
    med = ms.save_medicine(s, ph.id, dict(DATA))
    b = ms.add_batch(s, ph.id, med.id, "OLD1", date.today() + timedelta(days=30))
    stock.record(s, ph.id, "Receipt", b.id, icu.id, 100, "GRN")
    stock.record(s, ph.id, "Issue", b.id, icu.id, 30, "RX")
    s.get(Batch, b.id).expiry_date = date.today() - timedelta(days=1)
    s.commit()
    a, _ = svc.run_batch(s, ph.id, b.id, icu.id)
    assert a["wasted"] == 70 and round(sum(a["phi"].values())) == a["avoidable"]
