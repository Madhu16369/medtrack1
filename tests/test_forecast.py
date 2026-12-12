import pytest
from database.models import ForecastRun
from forecasting import methods as M, service as svc
from medicine_master import medicine_service as ms
from tests.test_authentication import env
from tests.test_barcode import DATA

SRC = "simulated seed=42"

def loaded(s, ph, icu):
    med = ms.save_medicine(s, ph.id, dict(DATA))
    svc.import_frame(s, ph.id, med.id, icu.id, svc.simulate(42), SRC, True, 42)
    return med

def test_stockout_is_unknown_not_zero(env):
    s, ph, _, icu, _ = env
    med = loaded(s, ph, icu)
    d = svc.series(s, med.id, icu.id, SRC, "D")
    assert d["demand"].isna().sum() == (d["stockout_days"] > 0).sum() > 0
    w = svc.series(s, med.id, icu.id, SRC, "W")
    assert w.loc[w["stockout_days"] > 0, "demand"].isna().all()
    assert d["issued"].sum() < svc.simulate(42)["requested"].fillna(0).sum() + d["issued"].sum()

def test_backtest_and_forecast_saved(env):
    s, ph, _, icu, _ = env
    med = loaded(s, ph, icu)
    frame, table, fc = svc.run(s, ph.id, med.id, icu.id, SRC, "D", 14, M.PROPOSED)
    assert M.PROPOSED in set(table["Method"]) and len(table) == 6
    cov = table.set_index("Method")["Coverage (target 0.80)"]
    assert 0.6 <= cov[M.PROPOSED] <= 1.0
    assert len(fc) == 14 and fc.index[0] > frame.index[-1]
    assert ((fc["lower"] <= fc["median"]) & (fc["median"] <= fc["upper"])).all()
    assert s.query(ForecastRun).count() == 1
    print(table.to_string())

def test_other_department_cannot_import(env):
    s, ph, _, _, er = env
    med = ms.save_medicine(s, ph.id, dict(DATA))
    with pytest.raises(PermissionError):
        svc.import_frame(s, ph.id, med.id, er.id, svc.simulate(1), "x", True, 1)
