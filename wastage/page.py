import json
import streamlit as st
from wastage import ml, service as svc

def render(s, user, run):
    st.error("PREDICTED and SIMULATED-TRAINED: no real batch outcomes exist yet. Do not treat these "
             "numbers as observations of your hospital.")
    t_train, t_risk = st.tabs(["Train and evaluate (simulated)", "Batch risk"])
    with t_train:
        with st.expander("How the simulated outcomes are generated"):
            st.write(ml.DATA_CARD)
        seed = st.number_input("Simulation seed", value=7, step=1)
        if st.button("Generate simulated outcomes and train models"):
            with st.spinner("Training..."):
                run(lambda: svc.train(s, user.id, seed), "Models trained and saved.")
        r, _ = svc.latest(s)
        if r:
            m = json.loads(r.metrics)
            st.caption(f"{r.data_source} | {r.model_version} | {m['info']}")
            st.subheader("Classification: will any quantity expire unused? (test set)")
            st.dataframe(m["classification"], use_container_width=True)
            st.subheader("Expected expired quantity (test set)")
            st.dataframe(m["regression"], use_container_width=True)
    with t_risk:
        r, bundle = svc.latest(s)
        if not r:
            st.info("Train the models first.")
        else:
            ids = [d.id for d in user.departments]
            rows = svc.assess(s, ids, bundle) if ids else []
            st.caption("Risk bands: Low below 0.25, Medium below 0.50, High from 0.50.")
            st.dataframe(rows, use_container_width=True) if rows else st.info("No usable stock to assess.")
