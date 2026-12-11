import csv
import io
import streamlit as st
from database.models import (ApprovalItem, ApprovalRequest, Batch, Department, Medicine,
                             StockBalance, StockEvent, User)
from medicine_master import barcode_service as bc
from inventory import stock_service as stock

def operations(s, user, run):
    mine = {d.name: d.id for d in user.departments}
    if not mine:
        st.info("Ask the administrator to give you a department.")
        return
    dept = mine[st.selectbox("Your department", list(mine))]
    if st.radio("Input", ["Type / USB scanner", "Camera"], horizontal=True) == "Camera":
        photo = st.camera_input("Scan the batch label")
        code = bc.decode_image(photo) if photo else ""
    else:
        code = st.text_input("Batch barcode (e.g. MTB000001)")
    if code:
        try:
            med, batch, _ = bc.lookup(s, code)
            if not batch:
                raise ValueError("This is a product barcode. Scan the batch label.")
            bal = s.get(StockBalance, (batch.id, dept))
            st.success(f"{med.generic_name} {med.strength} · batch {batch.batch_no} · "
                       f"usable {bal.quantity if bal else 0} · "
                       f"quarantined {bal.quarantined if bal else 0}")
            kind = st.selectbox("Operation", ["Receipt", "Issue", "Quarantine", "Release",
                                "transfer", "return", "disposal", "stock correction"])
            direct = kind[0].isupper()
            with st.form("move", clear_on_submit=True):
                qty = st.number_input("Quantity (corrections may be negative)", value=1, step=1)
                text = st.text_input("Document reference" if direct else "Reason")
                others = {d.name: d.id for d in s.query(Department) if d.id != dept}
                dest = st.selectbox("Destination (transfers only)", list(others))
                held = st.checkbox("Use quarantined stock (return/disposal/correction)")
                if st.form_submit_button("Record" if direct else "Request approval"):
                    if direct:
                        run(lambda: stock.record(s, user.id, kind, batch.id, dept, qty, text),
                            f"{kind} recorded.")
                    else:
                        run(lambda: stock.request_movement(s, user.id, kind, batch.id, dept,
                            qty, text, others.get(dest), held), "Sent for approval.")
                    st.rerun()
        except ValueError as e:
            st.error(str(e))
    st.subheader("Approved, waiting to be carried out")
    for req in s.query(ApprovalRequest).join(
            ApprovalItem, ApprovalItem.approval_id == ApprovalRequest.id).filter(
            ApprovalRequest.status == "approved", ApprovalRequest.department_id == dept):
        st.write(f"#{req.id} {req.operation}: {req.details}")
        if st.button(f"Execute #{req.id}"):
            run(lambda: stock.execute(s, user.id, req.id, f"Approval #{req.id}"), "Executed.")
            st.rerun()

def ledger(s, user):
    depts = {d.id: d.name for d in s.query(Department)}
    allowed = list(depts) if user.role.name == "Administrator" else [d.id for d in user.departments]
    batches = {b.id: b.batch_no for b in s.query(Batch)}
    meds = {m.id: f"{m.generic_name} {m.strength}" for m in s.query(Medicine)}
    names = {u.id: u.username for u in s.query(User)}
    st.subheader("Current stock")
    st.dataframe([{"Batch": batches[b.batch_id], "Department": depts[b.department_id],
        "Usable": b.quantity, "Quarantined": b.quarantined}
        for b in s.query(StockBalance).filter(StockBalance.department_id.in_(allowed))])
    st.subheader("Event history")
    rows = [{"ID": e.id, "Time (UTC)": str(e.timestamp), "Type": e.event_type,
        "Medicine": meds[e.medicine_id], "Batch": batches[e.batch_id],
        "Change": e.quantity_change, "Quarantine change": e.quarantine_change,
        "Department": depts[e.department_id], "From": depts.get(e.source_id, ""),
        "To": depts.get(e.destination_id, ""), "User": names[e.user_id],
        "Approval": e.approval_id, "Reference": e.document_ref, "Linked": e.linked_event_id}
        for e in s.query(StockEvent).filter(StockEvent.department_id.in_(allowed))
        .order_by(StockEvent.id.desc())]
    st.dataframe(rows)
    if rows:
        out = io.StringIO()
        writer = csv.DictWriter(out, rows[0])
        writer.writeheader()
        writer.writerows(rows)
        st.download_button("Download audit report (CSV)", out.getvalue(), "ledger.csv")
    problems = stock.reconcile(s)
    if problems:
        st.error("Balances do not match the ledger.")
        st.dataframe(problems)
    else:
        st.success("Reconciliation passed: balances match the ledger.")
