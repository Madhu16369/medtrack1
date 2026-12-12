import pandas as pd
import streamlit as st
from database.models import Supplier
from supplier_reliability import engine as E, service as svc

def render(s, user, run):
    sups = {x.name: x.id for x in s.query(Supplier)}
    if not sups:
        st.info("Add a supplier in Replenishment first.")
        return
    with st.expander("Prior belief (what we assume before seeing any data)"):
        c = st.columns(2)
        pm = c[0].slider("Prior mean reliability", 0.05, 0.95, 0.80)
        ps = c[1].slider("Prior strength (pseudo-observations)", 1, 20, 4)
        a0, b0 = E.prior(pm, ps)
        st.caption(f"Prior is Beta({a0:.1f}, {b0:.1f}). Each measure gets its own posterior. They are never combined into one score.")
    t_rel, t_cmp, t_add = st.tabs(["Reliability", "Compare two suppliers", "Add history"])
    with t_rel:
        name = st.selectbox("Supplier", list(sups))
        rows = svc.summary(s, sups[name], pm, ps)
        st.dataframe([{k: v for k, v in r.items() if not k.startswith("_")} for r in rows], use_container_width=True)
        st.caption("Raw rate is good / observations. The posterior mean is pulled toward the prior when there are few observations. "
                   "These figures inform Goods Receipt as information only; they never accept or reject a delivery.")
    with t_cmp:
        if len(sups) < 2:
            st.info("Add a second supplier to compare.")
        else:
            c = st.columns(3)
            a_n = c[0].selectbox("Supplier A", list(sups)); b_n = c[1].selectbox("Supplier B", list(sups), index=1)
            m = c[2].selectbox("Measure", svc.MEASURES)
            a, b, p = svc.compare(s, sups[a_n], sups[b_n], m, pm, ps)
            st.dataframe([{"Supplier": n, "Observations": r["Observations"], "Raw rate": r["Raw rate"],
                "Posterior mean": r["Posterior mean"], "95% credible interval": r["95% credible interval"],
                "Evidence": r["Evidence"]} for n, r in ((a_n, a), (b_n, b))], use_container_width=True)
            st.write(f"Probability that {a_n} is more reliable than {b_n} on this measure: **{p:.0%}**")
            x, ya = E.density(a["_a"], a["_b"]); _, yb = E.density(b["_a"], b["_b"])
            st.line_chart(pd.DataFrame({a_n: ya, b_n: yb}, index=x.round(3)))
    with t_add:
        st.caption("Enter counts from before MedTrack, or outcomes MedTrack cannot observe (for example return acceptance). "
                   "Deliveries inspected in Goods Receipt are counted automatically.")
        with st.form("hist", clear_on_submit=True):
            sn = st.selectbox("Supplier ", list(sups)); me = st.selectbox("Measure", svc.MEASURES)
            c = st.columns(2)
            good = c[0].number_input("Good outcomes", 0, 100000, 0); bad = c[1].number_input("Bad outcomes", 0, 100000, 0)
            note = st.text_input("Source of these counts")
            if st.form_submit_button("Add history"):
                run(lambda: svc.add_history(s, user.id, sups[sn], me, good, bad, note), "History added.")
