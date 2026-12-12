import random
import streamlit as st
from wastewhy import engine, service as svc

def show(a):
    st.info(engine.explain(a))
    st.bar_chart({engine.FACTORS[f]: v for f, v in a["phi"].items()})
    st.dataframe([{"Intervention": engine.FACTORS[f], "Avoids if used alone": a["alone"][f],
                   "Contribution (Shapley)": round(a["phi"][f], 1)} for f in a["phi"]])

def render(s, user, run):
    st.warning("Counterfactual estimates from replaying events under assumptions. They do NOT prove "
               "real-world causation. Contributions are a counterfactual performance decomposition, "
               "not SHAP feature importance.")
    t1, t2 = st.tabs(["Expired batches (real ledger)", "Planted-cause validation"])
    with t1:
        rows = svc.wasted_batches(s, [d.id for d in user.departments])
        if not rows:
            st.info("No expired batch with wastage in your departments.")
        else:
            pick = st.selectbox("Expired batch", [f"{b.batch_no} · {d.name} · {w} units wasted (#{b.id}-{d.id})"
                                                  for b, d, w in rows])
            bid, did = map(int, pick.rsplit("(#", 1)[1].rstrip(")").split("-"))
            with st.expander("Assumptions"):
                buf = st.number_input("Safety stock (days of demand)", value=7)
                move = st.number_input("Days other departments could consume transferred stock", value=30)
                short = st.number_input("Short-dated if shelf life at receipt is below (days)", value=90)
            if st.button("Analyse this batch"):
                a, ev = svc.run_batch(s, user.id, bid, did, buffer_days=int(buf),
                                      transfer_days=int(move), short_days=int(short)) or (None, None)
                st.subheader("Timeline")
                st.dataframe([{"Day": d, "Event": {"this": "Issued from this batch", "later": "Issued from later-expiry batch",
                               "other": "Issued in another department"}[k], "Qty": q} for k, d, q in sorted(ev, key=lambda x: x[1])])
                show(a)
    with t2:
        st.write("Synthetic batches with known planted causes check that the method recovers them.")
        seed = st.number_input("Seed", value=1, step=1)
        if st.button("Run validation"):
            run(lambda: st.session_state.update(ww=svc.run_validation(s, user.id, seed)), "Validation saved.")
        if "ww" in st.session_state:
            st.json(st.session_state["ww"])
        st.subheader("One planted example")
        inp, truth = engine.planted(random.Random(int(seed)))
        a = engine.analyse(engine.story(**inp))
        st.caption(f"Planted counterfactual capacity (units): {truth}")
        show(a)
