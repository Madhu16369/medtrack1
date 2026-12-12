from datetime import date, timedelta
import streamlit as st
from database.models import Medicine, PurchaseOrder, Supplier
from replenishment import service as svc

def render(s, user, run):
    mine = {d.name: d.id for d in user.departments}
    meds = {f"{m.generic_name} {m.strength}": m.id for m in s.query(Medicine)}
    sups = {f"{x.name} ({x.lead_time_days} d)": x.id for x in s.query(Supplier)}
    t_po, t_rec = st.tabs(["Suppliers and purchase orders", "Recommendation"])
    with t_po:
        with st.form("supplier", clear_on_submit=True):
            name = st.text_input("Supplier name")
            lead = st.number_input("Lead time (days)", 1, 120, 14)
            if st.form_submit_button("Add supplier"):
                run(lambda: svc.add_supplier(s, user.id, name, lead), "Supplier added.")
        if sups and meds and mine:
            with st.form("po", clear_on_submit=True):
                m = st.selectbox("Medicine", list(meds)); d = st.selectbox("Department", list(mine))
                sp = st.selectbox("Supplier", list(sups)); qty = st.number_input("Quantity", 1, 100000, 100)
                due = st.date_input("Expected delivery", date.today() + timedelta(days=7))
                if st.form_submit_button("Create purchase order"):
                    run(lambda: svc.create_po(s, user.id, meds[m], mine[d], sups[sp], qty, due), "Purchase order created.")
        names = {v: k for k, v in meds.items()}
        st.dataframe([{"PO": o.id, "Medicine": names.get(o.medicine_id), "Quantity": o.quantity,
            "Expected": o.expected_date, "Status": o.status}
            for o in s.query(PurchaseOrder).filter(PurchaseOrder.department_id.in_(list(mine.values())))
            .order_by(PurchaseOrder.id.desc())])
    with t_rec:
        if not (sups and meds and mine):
            st.info("Add a supplier and register a medicine first.")
            return
        d = mine[st.selectbox("Department ", list(mine))]; m = meds[st.selectbox("Medicine ", list(meds))]
        sp = sups[st.selectbox("Supplier ", list(sups))]
        with st.expander("Cost and planning assumptions"):
            unit = st.number_input("Unit cost", 0.1, 100000.0, 10.0)
            order = st.number_input("Cost per order", 0.0, 100000.0, 50.0)
            review = st.number_input("Review window (days)", 1, 90, 14)
            shelf = st.number_input("Shelf life of new deliveries (days)", 30, 1500, 365)
        if st.button("Compare replenishment policies"):
            try:
                st.session_state.rep = svc.run(s, user.id, m, d, sp, unit_cost=unit, order_cost=order,
                                               review_days=review, shelf_days=shelf)
            except (ValueError, PermissionError) as e:
                s.rollback(); st.error(str(e))
        if "rep" in st.session_state:
            table, info, why, assumptions = st.session_state.rep
            a, b, c = st.columns(3)
            a.metric("On hand", info["on_hand"]); b.metric("On order", info["on_order"])
            c.metric("Expected to expire", info["expiring"])
            st.subheader("Why")
            for line in why:
                st.write("- " + line)
            st.subheader("Policy comparison (simulated demand scenarios)")
            st.dataframe(table, use_container_width=True)
            with st.expander("Assumptions behind this recommendation"):
                for line in assumptions:
                    st.write("- " + line)
