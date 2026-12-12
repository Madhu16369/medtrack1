from datetime import date, timedelta
from database.models import WastageModelRun
from forecasting import service as fsvc
from inventory import stock_service as stock
from medicine_master import medicine_service as ms
from tests.test_authentication import env
from tests.test_barcode import DATA
from wastage import ml, service as svc

SMALL = ml.simulate(3, n_batches=400)

def test_split_is_chronological_and_grouped():
    tr, va, te = ml.split(SMALL)
    b = lambda m: set(SMALL.loc[m, "batch"])
    assert not (b(tr) & b(va)) and not (b(tr) & b(te)) and not (b(va) & b(te))
    assert SMALL.loc[tr, "expiry"].max() <= SMALL.loc[te, "expiry"].min()
    assert 0.15 < SMALL["W"].mean() < 0.85          # both outcomes occur

def test_training_reports_all_metrics():
    res, _ = ml.train_all(SMALL)
    c = res["classification"].set_index("Method")
    assert len(c) == 5 and c.loc["LightGBM", "ROC-AUC"] > 0.5
    assert 0 <= c.loc["LightGBM (isotonic calibrated)", "Brier"] <= 0.5
    assert len(res["regression"]) == 3
    print(res["classification"].to_string()); print(res["regression"].to_string()); print(res["info"])

def test_real_batch_assessment_and_saved_run(env):
    s, ph, _, icu, _ = env
    med = ms.save_medicine(s, ph.id, dict(DATA))
    b = ms.add_batch(s, ph.id, med.id, "W1", date.today() + timedelta(days=45))
    stock.record(s, ph.id, "Receipt", b.id, icu.id, 100, "GRN-W1")
    fsvc.import_frame(s, ph.id, med.id, icu.id, fsvc.simulate(42), "simulated seed=42", True, 42)
    svc.train(s, ph.id, 3)
    run, bundle = svc.latest(s)
    assert s.query(WastageModelRun).count() == 1 and run.data_source.startswith("SIMULATED")
    rows = svc.assess(s, [icu.id], bundle)
    assert len(rows) == 1 and rows[0]["Risk"] in ("Low", "Medium", "High")
    assert 0 <= rows[0]["P(waste) [predicted]"] <= 1
