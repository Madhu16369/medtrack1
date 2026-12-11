import streamlit as st
from database.models import Batch, Department, Medicine, User
from authentication.permissions import can
from inventory import fefo_service as fefo

def render(s, user, run):
    admin = user.role.name == "Administrator"
    dept_ids = None if admin else [d.id for d in user.departments]
    text = st.sidebar.text_input("Alert intervals (days)", "180,90,60,30,7")
    bands = tuple(int(x) for x in text.split(",") if x.strip().isdigit()) or fefo.BANDS
    data = fefo.rows(s, dept_ids, bands)
    t_risk, t_batches, t_issue, t_over = st.tabs(
        ["Risk dashboard", "Batches", "FEFO issue", "Overrides"])

    with t_risk:
        expired = sum(r["Available"] + r["Quarantined"] for r in data if r["Status"] == "Expired")
        near = sum(r["Available"] for r in data if r["Alert"].startswith("within")
                   and r["Status"] != "Expired")
        a, b = st.columns(2)
        a.metric("Expired units still on hand (dispose)", expired)
        b.metric("Usable units inside an alert window", near)
        order = ["Expired"] + [f"within {x} days" for x in sorted(bands)] + ["Safe"]
        units = {k: sum(r["Available"] for r in data if r["Alert"] == k) for k in order}
        st.bar_chart(units)

    with t_batches:
        pick = st.selectbox("Status", ["All", "Available", "Quarantined", "Expired"])
        st.dataframe([r for r in data if pick in ("All", r["Status"])], use_container_width=True)

    with t_issue:
        mine = {d.name: d.id for d in user.departments}
        if not can(user, "manage_stock") or not mine:
            st.info("Only stock staff with a department can issue medicine.")
        else:
            dept = mine[st.selectbox("Department", list(mine))]
            meds = {f"{m.generic_name} {m.strength}": m.id for m in s.query(Medicine)}
            if not meds:
                st.info("No medicines registered yet.")
            else:
                med = meds[st.selectbox("Medicine", list(meds))]
                qty = st.number_input("Quantity", min_value=1, value=1, step=1)
                doc = st.text_input("Document reference (prescription / requisition)")
                elig = fefo.eligible(s, med, dept)
                plan, short = fefo.allocate(elig, qty)
                st.write("**FEFO recommendation**")
                st.dataframe([{"Batch": b.batch_no, "Expiry": b.expiry_date, "Take": x}
                              for b, x in plan])
                if short:
                    st.warning(f"Only {qty - short} eligible units. Short by {short}.")
                chosen, reason = None, ""
                if len(elig) > 1 and st.checkbox("Override FEFO order"):
                    labels = {f"{b.batch_no} (exp {b.expiry_date}, {a} units)": b.id
                              for b, a in elig}
                    chosen = labels[st.selectbox("Issue from batch", list(labels))]
                    reason = st.text_input("Reason for override (required)")
                if st.button("Issue"):
                    run(lambda: fefo.issue(s, user.id, med, dept, qty, doc, chosen, reason),
                        "Issued.")
                    st.rerun()

    with t_over:
        names = {u.id: u.username for u in s.query(User)}
        batches = {b.id: b.batch_no for b in s.query(Batch)}
        st.dataframe([{"Time (UTC)": o.timestamp, "User": names[o.user_id],
            "Recommended": batches[o.recommended_batch_id], "Used": batches[o.chosen_batch_id],
            "Qty": o.quantity, "Reason": o.reason} for o in fefo.overrides(s)])
