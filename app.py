import streamlit as st
from database.connection import make_session_factory
from database.models import AuditLog, Department, User
from authentication import approvals, login
from authentication.permissions import ROLE_PERMISSIONS, can
from medicine_master import page as medicine_page
from inventory import page as stock_page
from inventory import fefo_page
from forecasting import page as forecast_page
from wastage import page as wastage_page
from replenishment import page as replenish_page
from redistribution import page as redistribution_page
from goods_receipt import page as receipt_page
from supplier_reliability import page as supplier_page
from wastewhy import page as wastewhy_page
from twin import page as twin_page

st.set_page_config(page_title="MedTrack", layout="wide")

@st.cache_resource
def factory():
    return make_session_factory()

def run(action, message):
    """Runs a service call. Returns True on success. Messages survive st.rerun()."""
    try:
        action()
        st.session_state.flash = ("success", message)
        return True
    except (ValueError, PermissionError) as e:
        s.rollback()
        st.session_state.flash = ("error", str(e))
        return False

def show_flash():
    kind, text = st.session_state.pop("flash", (None, None))
    if kind == "success":
        st.success(text)
    elif kind == "error":
        st.error(text)

with factory()() as s:
    user = s.get(User, st.session_state.get("uid", 0))
    if not user or not user.active:
        st.title("MedTrack login")
        with st.form("login"):
            name = st.text_input("Username")
            pw = st.text_input("Password", type="password")
            if st.form_submit_button("Log in"):
                found = login.authenticate(s, name, pw)
                if found:
                    st.session_state.uid = found.id
                    st.rerun()
                st.error("Invalid username or password.")
        st.stop()

    pages = ["Approval Centre", "My Account"]
    if can(user, "manage_users"):
        pages.insert(0, "Users")
    if can(user, "view_audit"):
        pages.append("Audit Log")
    if can(user, "manage_medicines"):
        pages.insert(0, "Medicines & Barcodes")
    if can(user, "manage_stock"):
        pages.insert(0, "Stock Operations")
    if can(user, "manage_stock") or can(user, "view_audit"):
        pages.append("Event Ledger")
        pages.insert(0, "Expiry & FEFO")
    if can(user, "manage_stock"):
        pages.insert(0, "Demand Forecast")
        pages.insert(0, "Wastage Risk")
        pages.insert(0, "Replenishment")
        pages.insert(0, "Redistribution")
        pages.insert(0, "Goods Receipt")
        pages.insert(0, "Supplier Reliability")
        pages.insert(0, "WasteWhy")
        pages.insert(0, "Digital Twin")
    st.sidebar.write(f"**{user.username}** · {user.role.name}")
    page = st.sidebar.radio("Page", pages)
    if st.sidebar.button("Log out"):
        st.session_state.clear()
        st.rerun()
    st.title(page)
    show_flash()
    departments = {d.name: d.id for d in s.query(Department)}
    names = {u.id: u.username for u in s.query(User)}

    if page == "Medicines & Barcodes":
        medicine_page.render(s, user, run)

    elif page == "Stock Operations":
        stock_page.operations(s, user, run)

    elif page == "Supplier Reliability":
        supplier_page.render(s, user, run)

    elif page == "Goods Receipt":
        receipt_page.render(s, user, run)

    elif page == "Redistribution":
        if "flash_red" in st.session_state:
            st.success(st.session_state.pop("flash_red"))
        redistribution_page.render(s, user, run)

    elif page == "Replenishment":
        replenish_page.render(s, user, run)

    elif page == "Digital Twin":
        twin_page.render(s, user, run)

    elif page == "WasteWhy":
        wastewhy_page.render(s, user, run)

    elif page == "Wastage Risk":
        wastage_page.render(s, user, run)

    elif page == "Demand Forecast":
        forecast_page.render(s, user, run)

    elif page == "Expiry & FEFO":
        fefo_page.render(s, user, run)

    elif page == "Event Ledger":
        stock_page.ledger(s, user)

    elif page == "Users":
        with st.form("new_user", clear_on_submit=True):
            name = st.text_input("Username")
            pw = st.text_input("Temporary password", type="password")
            role = st.selectbox("Role", list(ROLE_PERMISSIONS))
            chosen = st.multiselect("Departments", list(departments))
            if st.form_submit_button("Create user"):
                run(lambda: login.create_user(s, user.id, name, pw, role,
                    [departments[c] for c in chosen]), "User created.")
                st.rerun()
        st.dataframe([{"Username": u.username, "Role": u.role.name,
            "Departments": ", ".join(d.name for d in u.departments)} for u in s.query(User)])

    elif page == "Approval Centre":
        mine = {d.name: d.id for d in user.departments}
        if not mine:
            st.info("No department assigned, so there are no requests to show.")
            st.stop()
        if can(user, "request_approval"):
            n = st.session_state.get("form_n", 0)
            with st.form(f"request_{n}"):
                op = st.selectbox("Operation", approvals.OPERATIONS)
                dep = st.selectbox("Department", list(mine))
                details = st.text_area("Medicine, batch, quantity and reason",
                    placeholder="e.g. Paracetamol 500 mg, batch B1, 10 units, damaged in storage")
                if st.form_submit_button("Submit request"):
                    if run(lambda: approvals.request_approval(s, user.id, op, mine[dep], details),
                           "Request submitted."):
                        st.session_state.form_n = n + 1   # new empty form
                    st.rerun()
        rows = approvals.visible_requests(s, user.id)
        pending = [r for r in rows if r.status == "pending"]
        st.subheader(f"Pending ({len(pending)})")
        if not pending:
            st.caption("No requests are waiting for a decision.")
        if can(user, "decide_approval"):
            for r in pending:
                st.write(f"#{r.id} {r.operation} by {names[r.requested_by]}: {r.details}")
                yes, no = st.columns(2)
                for col, label, ok in [(yes, "Approve", True), (no, "Reject", False)]:
                    if col.button(label, key=f"{label}{r.id}"):
                        run(lambda: approvals.decide(s, user.id, r.id, ok),
                            f"Request #{r.id} {'approved' if ok else 'rejected'}.")
                        st.rerun()
        st.subheader("All requests")
        if rows:
            st.dataframe([{"ID": r.id, "Operation": r.operation, "Details": r.details,
                "Status": r.status, "Requested by": names[r.requested_by],
                "Decided by": names.get(r.decided_by, "")} for r in rows])
        else:
            st.info("No requests yet for your departments.")

    elif page == "My Account":
        with st.form("password", clear_on_submit=True):
            old = st.text_input("Current password", type="password")
            new = st.text_input("New password", type="password")
            if st.form_submit_button("Change password"):
                run(lambda: login.change_password(s, user.id, old, new), "Password changed.")
                st.rerun()

    else:
        st.dataframe([{"Time (UTC)": a.timestamp, "User": names.get(a.user_id, "unknown"),
            "Action": a.action} for a in s.query(AuditLog).order_by(AuditLog.id.desc()).limit(500)])
