from twin import service as svc, sim
from tests.test_authentication import env

SHORT = dict(days=120)

def test_same_seed_is_repeatable_and_policies_share_demand():
    a = [sim.simulate(SHORT, p, 5) for p in sim.POLICIES.values()]
    assert a[0] == sim.simulate(SHORT, sim.POLICIES["Fixed Min-Max"], 5)
    assert len({r["demand"] for r in a}) == 1          # identical scenario for every policy

def test_metrics_are_sane_and_confidence_interval_present():
    res = sim.experiment(SHORT, sim.POLICIES, range(1, 6))
    for sm in res["summary"].values():
        assert 0 <= sm["fill_rate"]["mean"] <= 1 and sm["total_cost"]["lo"] <= sm["total_cost"]["hi"]
    assert res["summary"]["Forecast + FEFO"]["expired_qty"]["mean"] <= \
        res["summary"]["Forecast-Based"]["expired_qty"]["mean"]

def test_experiment_is_saved(env):
    s, ph, *_ = env
    svc.run(s, ph.id, SHORT, "ablation", reps=3)
    assert svc.history(s)[0].data_source == "SIMULATED"
