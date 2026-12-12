import streamlit as st
from redistribution import service as svc

def render(s, user, run):
    st.caption("Plans cover the departments you can access. Quarantined and expired stock is never moved.")
    c1, c2, c3, c4 = st.columns(4)
    horizon = c1.number_input("Planning horizon (days)", 7, 90, 28)
    mind = c2.number_input("Minimum days to expiry to move a batch", 0, 365, 14)
    tcost = c3.number_input("Transfer cost per unit", 0.0, 1000.0, 1.0)
    cap = c4.number_input("Max units to move (0 = no limit)", 0, 100000, 0)
    if st.button("Compare redistribution strategies"):
        try:
            st.session_state.red = svc.run(s, user.id, horizon=int(horizon), min_days=int(mind),
                                           transfer_cost=float(tcost), max_units=int(cap))
        except (ValueError, PermissionError) as e:
            s.rollback(); st.error(str(e))
    r = st.session_state.get("red")
    if not r:
        return
    t_over, t_cmp, t_plan = st.tabs(["Department stock", "Strategy comparison", "Transfer plan"])
    with t_over:
        st.dataframe(r["overview"], use_container_width=True)
        if r["skipped"]:
            st.warning("No demand data, so these are excluded from planning: " + "; ".join(r["skipped"]))
    with t_cmp:
        st.dataframe(r["table"], use_container_width=True)
    with t_plan:
        if not r["plan_view"]:
            st.info("No feasible transfers: no department has surplus, or the shortage cannot be filled in time.")
        else:
            st.write("**OR-Tools plan**")
            st.dataframe(r["plan_view"], use_container_width=True)
            if st.button("Request approval for all plan lines"):
                try:
                    done, skipped = svc.request_plan(s, user.id, r["plan"])
                    st.session_state.pop("red")
                    st.session_state.flash_red = f"{done} requests sent for approval, {skipped} skipped (no access to source)."
                    st.rerun()
                except (ValueError, PermissionError) as e:
                    s.rollback(); st.error(str(e))
            with st.expander("Greedy plan, for comparison"):
                st.dataframe(r["greedy_view"], use_container_width=True)
