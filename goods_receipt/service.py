import json
from datetime import date
from database.models import (Batch, GoodsReceipt, Medicine, PurchaseOrder, StockBalance, Supplier, now)
from authentication.permissions import audit, require
from inventory import stock_service as stock
from medicine_master import medicine_service as ms
from goods_receipt import engine as G
from replenishment.service import demand_path

ACCEPT, PARTIAL, QUARANTINE, REJECT = "Accept", "Partially accept", "Quarantine for quality review", "Reject or return"
MIN_DAYS = 120

def _remaining(s, po):
    got = sum((r.accepted_qty or 0) + (r.quarantined_qty or 0) for r in
              s.query(GoodsReceipt).filter_by(po_id=po.id, status="decided"))
    return po.quantity - got

def open_pos(s, dept_ids):
    return [po for po in s.query(PurchaseOrder).filter(PurchaseOrder.status == "open",
            PurchaseOrder.department_id.in_(dept_ids)).order_by(PurchaseOrder.id)]

def create(s, user_id, po_id, **f):
    po = s.get(PurchaseOrder, po_id)
    require(s, user_id, "manage_stock", po.department_id)
    r = GoodsReceipt(po_id=po.id, department_id=po.department_id, supplier_id=po.supplier_id,
        created_by=user_id, min_days=int(f.pop("min_days", MIN_DAYS)), **f)
    s.add(r); s.flush()
    r.evidence = json.dumps(assess(s, r), default=str)
    r.recommended, r.recommended_qty = json.loads(r.evidence)["recommendation"]["decision"], json.loads(r.evidence)["recommendation"]["qty"]
    audit(s, user_id, f"goods receipt #{r.id} assessed: recommend {r.recommended}"); s.commit()
    return r

def assess(s, r):
    po, med, today = s.get(PurchaseOrder, r.po_id), s.get(Medicine, r.medicine_id), date.today()
    days_left, remaining = (r.expiry_date - today).days, _remaining(s, po)
    qfull = max(0, min(r.delivered_qty, remaining))
    old = s.query(Batch).filter_by(medicine_id=r.medicine_id, batch_no=r.batch_no.strip()).first()
    hist = {k: s.query(GoodsReceipt).filter(GoodsReceipt.supplier_id == r.supplier_id, GoodsReceipt.status == "decided",
            GoodsReceipt.decision.in_(v)).count() for k, v in
            {"accepted": [ACCEPT, PARTIAL], "quarantined": [QUARANTINE], "rejected": [REJECT]}.items()}
    C = []   # (check, result, detail, kind)  kind: hard / quality / info
    add = lambda n, ok, d, k="hard": C.append({"Check": n, "Result": "Pass" if ok else "FAIL", "Detail": d, "kind": k})
    add("Purchase order", po.status == "open" and remaining > 0, f"PO #{po.id} is {po.status}, {remaining} units still to receive")
    add("Medicine identity", r.medicine_id == po.medicine_id, "Delivery note medicine matches the order" if r.medicine_id == po.medicine_id else "Delivered medicine differs from the PO")
    add("Batch number", bool(r.batch_no.strip()) and not (old and old.expiry_date != r.expiry_date),
        "Batch number present" if not old or old.expiry_date == r.expiry_date else f"Batch already exists with expiry {old.expiry_date}")
    add("Manufacturer", r.manufacturer.strip().lower() == med.manufacturer.strip().lower(), f"Expected {med.manufacturer}, delivered {r.manufacturer}")
    add("Delivered quantity", r.delivered_qty > 0 and qfull > 0, f"{r.delivered_qty} delivered; at most {qfull} can be accepted against the PO")
    ok_m = r.mfg_date is None or (r.mfg_date <= today and r.mfg_date < r.expiry_date)
    add("Manufacturing date", ok_m, "Not provided" if r.mfg_date is None else "Plausible" if ok_m else "Date is in the future or after expiry")
    add("Expiry date", days_left > 0, f"{days_left} days remaining")
    short_ok = days_left >= r.min_days or r.short_waiver
    add("Minimum remaining shelf life", short_ok, f"{days_left} days left; policy minimum {r.min_days}" + (" (waived by contract)" if r.short_waiver and days_left < r.min_days else ""))
    add("Packaging condition", r.packaging_ok, "Intact" if r.packaging_ok else "Damaged or tampered", "quality")
    add("Quality and storage conditions", r.storage_ok, "Within range" if r.storage_ok else "Storage record out of range", "quality")
    add("Cold-chain evidence", (not r.cold_required) or r.cold_ok, "Not required" if not r.cold_required else "Evidence provided" if r.cold_ok else "Required but missing", "quality")
    C.append({"Check": "Supplier reliability", "Result": "Info", "kind": "info",
              "Detail": f"Previous deliveries: {hist['accepted']} accepted, {hist['quarantined']} quarantined, {hist['rejected']} rejected (Bayesian analysis arrives in Module 10)"})
    hard = [c["Check"] for c in C if c["kind"] == "hard" and c["Result"] == "FAIL"]
    qual = [c["Check"] for c in C if c["kind"] == "quality" and c["Result"] == "FAIL"]
    out = dict(checks=[{k: v for k, v in c.items() if k != "kind"} for c in C], hard=hard, quality=qual, qfull=qfull,
               days_left=days_left, existing=[], table=None, impact=None, note="")
    if hard:
        out["allowed"] = [REJECT]; rec = (REJECT, 0, "Mandatory check failed: " + ", ".join(hard))
    elif qual:
        out["allowed"] = [QUARANTINE, REJECT]; rec = (QUARANTINE, qfull, "Quality check failed: " + ", ".join(qual))
    else:
        out["allowed"] = [ACCEPT, QUARANTINE, REJECT] + ([PARTIAL] if r.contract_flexible else [])
        rec = (ACCEPT, qfull, "All mandatory checks passed")
    today_b = s.query(StockBalance, Batch).join(Batch, Batch.id == StockBalance.batch_id).filter(
        Batch.medicine_id == po.medicine_id, StockBalance.department_id == r.department_id,
        StockBalance.quantity > 0, Batch.expiry_date >= today).order_by(Batch.expiry_date).all()
    existing = [(bal.quantity, 0, (b.expiry_date - today).days) for bal, b in today_b]
    out["existing"] = [{"Batch": b.batch_no, "Units": bal.quantity, "Days to expiry": (b.expiry_date - today).days} for bal, b in today_b]
    if not hard and qfull > 0 and days_left > 0:        # economics only ever chooses among permitted options
        try:
            H = max(30, min(days_left + 1, 400))
            mu, sg, src = demand_path(s, po.medicine_id, r.department_id, H)
            others = [(o.quantity, max((o.expected_date - today).days, 0), max((o.expected_date - today).days, 0) + 365)
                      for o in s.query(PurchaseOrder).filter_by(medicine_id=po.medicine_id, department_id=r.department_id, status="open") if o.id != po.id]
            table, q_star, imp = G.economics(existing, others, days_left, qfull, mu, sg, med.criticality, r.min_days, r.contract_flexible, {})
            table["Rejected or returned qty"] = r.delivered_qty - table["Accepted qty"]
            out["table"], out["impact"], out["note"] = table.to_dict("records"), imp, f"Demand source: {src}."
            if not qual:
                dec = ACCEPT if q_star == qfull else PARTIAL if q_star > 0 else REJECT
                rec = (dec, q_star, f"Lowest expected inventory cost among permitted quantities ({q_star} of {qfull})")
        except ValueError:
            out["note"] = "No demand data, so no economic assessment. Quality checks only."
    out["recommendation"] = dict(decision=rec[0], qty=rec[1], reason=rec[2])
    return out

def decide(s, user_id, receipt_id, decision, qty, deviation=""):
    r = s.get(GoodsReceipt, receipt_id)
    require(s, user_id, "manage_stock", r.department_id)
    if r.status != "pending":
        raise ValueError("This delivery already has a decision.")
    a = assess(s, r)                                           # re-checked here, never trusted from the screen
    if decision not in a["allowed"]:
        raise ValueError(f"'{decision}' is not allowed: " + (", ".join(a["hard"] + a["quality"]) or "contract") + ".")
    qty = {ACCEPT: a["qfull"], QUARANTINE: a["qfull"], REJECT: 0}.get(decision, int(qty))
    if decision == PARTIAL and not 0 < qty < a["qfull"]:
        raise ValueError(f"Enter a quantity between 1 and {a['qfull'] - 1}.")
    rec = a["recommendation"]
    if (decision, qty) != (rec["decision"], rec["qty"]) and len(deviation.strip()) < 10:
        raise ValueError("You chose differently from the recommendation. Give a reason (at least 10 characters).")
    try:
        if qty > 0:
            b = s.query(Batch).filter_by(medicine_id=r.medicine_id, batch_no=r.batch_no.strip()).first() or \
                ms.add_batch(s, user_id, r.medicine_id, r.batch_no.strip(), r.expiry_date)
            doc = f"GR-{r.id}"
            stock._post(s, user_id, "Receipt", b, r.department_id, qty, doc, destination_id=r.department_id)
            if decision == QUARANTINE:
                stock._post(s, user_id, "Quarantine", b, r.department_id, -qty, doc, qty, source_id=r.department_id)
        r.decision, r.status, r.decided_by, r.decided_at = decision, "decided", user_id, now()
        r.accepted_qty, r.quarantined_qty = (0, qty) if decision == QUARANTINE else (qty, 0)
        r.rejected_qty, r.deviation_reason = r.delivered_qty - qty, deviation.strip() or None
        po = s.get(PurchaseOrder, r.po_id)
        if _remaining(s, po) <= 0:
            po.status = "received"
        audit(s, user_id, f"goods receipt #{r.id}: {decision}, {qty} units")
        s.commit()
    except Exception:
        s.rollback(); raise
    return r
