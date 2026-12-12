import json
import pandas as pd
import streamlit as st
from twin import service as svc, sim

METRICS = {"total_cost": "Total cost", "expired_qty": "Expired quantity", "stockout_days": "Stockout days (dept-days)",
           "fill_rate": "Fill rate", "expiry_cost": "Expiry cost", "critical_stockout_days": "Critical stockout days",
           "emergency_units": "Emergency procurement (units)", "transfer_cost": "Transfer cost",
           "avg_inventory": "Average inventory", "service_level": "Service level"}

def show(res):
    rows = {n: {METRICS[k]: f"{v['mean']:.2f} [{v['lo']:.2f}, {v['hi']:.2f}]" for k, v in sm.items() if k in METRICS}
            for n, sm in res["summary"].items()}
    st.caption(f"SIMULATED. {len(res['seeds'])} replications, seeds {res['seeds'][0]}..{res['seeds'][-1]}. Cells: mean [95% CI].")
    st.dataframe(pd.DataFrame(rows).T)
    for key in ("total_cost", "expired_qty", "stockout_days", "fill_rate"):
        st.write(METRICS[key])
        st.bar_chart(pd.Series({n: sm[key]["mean"] for n, sm in res["summary"].items()}))
    first = next(iter(res["paired_vs_first"]))
    st.write(f"Paired total-cost difference versus '{first}' (negative = cheaper), 95% CI:")
    st.dataframe(pd.DataFrame({n: {"mean": v["mean"], "low": v["lo"], "high": v["hi"]}
                               for n, v in res["paired_vs_first"].items()}).T)
    with st.expander("Saved configuration"):
        st.json({"scenario": res["scenario"], "policies": res["policies"]})

def render(s, user, run):
    st.error("SIMULATED DATA ONLY. These results come from a model with assumed parameters. They are not "
             "measured hospital savings and must not be reported as real-world improvements.")
    t1, t2, t3 = st.tabs(["Compare policies", "Ablation study", "Saved experiments"])
    d = sim.SCENARIO
    with t1:
        c1, c2 = st.columns(2)
        sc = {"mean_a": c1.number_input("Daily demand, department A", value=float(d["mean_a"])),
              "mean_b": c2.number_input("Daily demand, department B", value=float(d["mean_b"])),
              "cv": c1.number_input("Demand variability (CV)", value=d["cv"]),
              "season": c2.number_input("Seasonality amplitude", value=d["season"]),
              "shift": c1.number_input("Demand shift after day 180 (A up, B down)", value=d["shift"]),
              "lead": c2.number_input("Supplier lead time (days)", value=d["lead"], step=1),
              "delay_p": c1.number_input("Delivery delay probability", value=d["delay_p"]),
              "shelf": c2.number_input("Batch shelf life (days)", value=d["shelf"], step=1),
              "short_p": c1.number_input("Short-dated delivery probability", value=d["short_p"]),
              "transfer_cost": c2.number_input("Transfer cost per unit", value=d["transfer_cost"]),
              "init_stock": c1.number_input("Initial stock per department", value=d["init_stock"], step=1),
              "critical": c2.checkbox("Critical medicine (shortages bought at emergency price)")}
        reps = st.number_input("Replications (random seeds)", 2, 60, 20)
        if st.button("Run all six policies"):
            with st.spinner("Simulating..."):
                run(lambda: st.session_state.update(twin=svc.run(s, user.id, sc, "comparison", reps)), "Experiment saved.")
        if "twin" in st.session_state:
            show(st.session_state["twin"])
    with t2:
        st.write("Removes one MedTrack component at a time from the integrated policy, using the settings from the first tab.")
        if st.button("Run ablation study"):
            with st.spinner("Simulating..."):
                run(lambda: st.session_state.update(abl=svc.run(s, user.id, {}, "ablation", 20)), "Ablation saved (default scenario).")
        if "abl" in st.session_state:
            show(st.session_state["abl"])
    with t3:
        for e in svc.history(s):
            with st.expander(f"#{e.id} {e.kind} · {e.timestamp:%Y-%m-%d %H:%M} · {e.data_source}"):
                show(json.loads(e.results))
