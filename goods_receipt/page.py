import json
from datetime import date, timedelta
import streamlit as st
from database.models import GoodsReceipt, Medicine
from goods_receipt import service as svc

def render(s, user, run):
    mine = [d.id for d in user.departments]
    meds = {m.id: f"{m.generic_name} {m.strength}" for m in s.query(Medicine)}
    t_new, t_hist = st.tabs(["Inspect delivery", "History"])
    with t_new:
        pos = {f"PO #{p.id}: {meds[p.medicine_id]}, {p.quantity} units, due {p.expected_date}": p for p in svc.open_pos(s, mine)}
        if not pos:
            st.info("No open purchase orders for your departments. Create one in Replenishment.")
        else:
            po = pos[st.selectbox("Purchase order", list(pos))]
            with st.form("delivery"):
                note_med = st.selectbox("Medicine on the delivery note", list(meds), format_func=meds.get,
                                        index=list(meds).index(po.medicine_id))
                c = st.columns(3)
                batch = c[0].text_input("Batch number"); maker = c[1].text_input("Manufacturer")
                qty = c[2].number_input("Delivered quantity", 0, 1000000, po.quantity)
                has_m = st.checkbox("Manufacturing date is printed"); mfg = st.date_input("Manufacturing date", date.today() - timedelta(days=60))
                exp = st.date_input("Expiry date", date.today() + timedelta(days=365))
                d = st.columns(4)
                pack = d[0].checkbox("Packaging intact", True); stor = d[1].checkbox("Storage record within range", True)
                cold = d[2].checkbox("Cold chain required"); cold_ok = d[3].checkbox("Cold-chain evidence provided")
                e = st.columns(3)
                flex = e[0].checkbox("Contract allows partial acceptance or return")
                waive = e[1].checkbox("Contract allows short-dated delivery")
                mind = e[2].number_input("Minimum remaining shelf life (days)", 0, 1000, svc.MIN_DAYS)
                notes = st.text_input("Notes")
                if st.form_submit_button("Assess delivery"):
                    try:
                        r = svc.create(s, user.id, po.id, medicine_id=note_med, batch_no=batch, manufacturer=maker,
                            delivered_qty=int(qty), mfg_date=mfg if has_m else None, expiry_date=exp, packaging_ok=pack,
                            storage_ok=stor, cold_required=cold, cold_ok=cold_ok, contract_flexible=flex,
                            short_waiver=waive, min_days=int(mind), notes=notes)
                        st.session_state.gr = r.id
                    except (ValueError, PermissionError) as ex:
                        s.rollback(); st.error(str(ex))
    gid = st.session_state.get("gr")
    r = s.get(GoodsReceipt, gid) if gid else None
    if r and r.status == "pending":
        with t_new:
            a = json.loads(r.evidence)
            st.subheader("Checks")
            st.dataframe(a["checks"], use_container_width=True)
            st.subheader("Current stock of this medicine in the department")
            st.dataframe(a["existing"] or [{"Batch": "none", "Units": 0, "Days to expiry": "-"}])
            if a["table"]:
                i = a["impact"]
                st.write(f"Demand over the next {i['horizon']} days: about {i['demand']} units. Accepting the whole delivery "
                         f"changes expected expired units by {i['d_expired']:+} and expected shortage units by {i['d_shortage']:+}. " + a["note"])
                if a["hard"]:
                    st.warning("A mandatory check failed, so this table is for information only. The delivery cannot be accepted.")
                st.dataframe(a["table"], use_container_width=True)
            rec = a["recommendation"]
            st.success(f"Recommendation: {rec['decision']} ({rec['qty']} units). {rec['reason']}.")
            dec = st.selectbox("Decision", a["allowed"], index=a["allowed"].index(rec["decision"]) if rec["decision"] in a["allowed"] else 0)
            pq = st.number_input("Quantity (partial acceptance only)", 0, 1000000, int(rec["qty"]))
            why = st.text_input("Reason, if you differ from the recommendation")
            if st.button("Record decision"):
                run(lambda: svc.decide(s, user.id, r.id, dec, pq, why), "Decision recorded.")
                st.session_state.pop("gr", None); st.rerun()
    with t_hist:
        rows = s.query(GoodsReceipt).filter(GoodsReceipt.department_id.in_(mine)).order_by(GoodsReceipt.id.desc()).all()
        st.dataframe([{"Receipt": x.id, "PO": x.po_id, "Batch": x.batch_no, "Delivered": x.delivered_qty, "Status": x.status,
            "Recommended": x.recommended, "Decision": x.decision, "Accepted": x.accepted_qty, "Quarantined": x.quarantined_qty,
            "Rejected": x.rejected_qty, "Deviation reason": x.deviation_reason} for x in rows])
