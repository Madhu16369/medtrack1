from datetime import date
from database.models import (Batch, Department, FefoOverride, Medicine, StockBalance)
from authentication.permissions import audit, require
from inventory import stock_service as stock

BANDS = (180, 90, 60, 30, 7)   # default alert intervals in days

def days_left(batch):
    return (batch.expiry_date - date.today()).days

def status(batch, bal):
    if days_left(batch) < 0:
        return "Expired"
    if bal.quantity <= 0:
        return "Quarantined" if bal.quarantined > 0 else "Depleted"
    return "Available"

def alert(days, bands=BANDS):
    if days < 0:
        return "Expired"
    return next((f"within {b} days" for b in sorted(bands) if days <= b), "Safe")

def rows(s, dept_ids=None, bands=BANDS):
    q = (s.query(StockBalance, Batch, Medicine, Department)
         .join(Batch, Batch.id == StockBalance.batch_id)
         .join(Medicine, Medicine.id == Batch.medicine_id)
         .join(Department, Department.id == StockBalance.department_id)
         .order_by(Batch.expiry_date, Batch.id))
    if dept_ids is not None:
        q = q.filter(StockBalance.department_id.in_(dept_ids))
    return [{"Medicine": f"{m.generic_name} {m.strength}", "Batch": b.batch_no,
             "Department": d.name, "Available": bal.quantity, "Quarantined": bal.quarantined,
             "Expiry": b.expiry_date, "Days left": days_left(b), "Status": status(b, bal),
             "Alert": alert(days_left(b), bands)}
            for bal, b, m, d in q if bal.quantity or bal.quarantined]

def eligible(s, medicine_id, dept):
    """Batches that may be issued, earliest expiry first: not expired, not empty.
    Quarantined units are held separately, so they never count as available."""
    q = (s.query(Batch, StockBalance.quantity)
         .join(StockBalance, StockBalance.batch_id == Batch.id)
         .filter(Batch.medicine_id == medicine_id, StockBalance.department_id == dept,
                 StockBalance.quantity > 0, Batch.expiry_date >= date.today())
         .order_by(Batch.expiry_date, Batch.id))
    return [(b, a) for b, a in q]

def allocate(elig, qty):
    plan, left = [], qty
    for batch, avail in elig:
        if left == 0:
            break
        x = min(avail, left)
        plan.append((batch, x))
        left -= x
    return plan, left          # left = remaining shortage

def issue(s, user_id, medicine_id, dept, qty, doc, override_batch_id=None, reason=""):
    require(s, user_id, "manage_stock", dept)
    qty = stock._positive(qty)
    elig = eligible(s, medicine_id, dept)
    plan, short = allocate(elig, qty)
    try:
        if override_batch_id and elig and override_batch_id != elig[0][0].id:
            if len(reason.strip()) < 10:
                raise ValueError("A FEFO override needs a reason (at least 10 characters).")
            chosen = next(((b, a) for b, a in elig if b.id == override_batch_id), None)
            if not chosen:
                raise ValueError("That batch cannot be issued (expired, quarantined or empty).")
            if chosen[1] < qty:
                raise ValueError(f"That batch only has {chosen[1]} units available.")
            plan, short = [(chosen[0], qty)], 0
            s.add(FefoOverride(user_id=user_id, department_id=dept, medicine_id=medicine_id,
                recommended_batch_id=elig[0][0].id, chosen_batch_id=chosen[0].id,
                quantity=qty, reason=reason.strip(), document_ref=doc))
            audit(s, user_id, f"FEFO override: batch {chosen[0].batch_no} instead of {elig[0][0].batch_no}")
        elif short:
            raise ValueError(f"Not enough eligible stock. Short by {short} units; nothing was issued.")
        for batch, x in plan:
            stock._post(s, user_id, "Issue", batch, dept, -x, doc, source_id=dept)
        s.commit()
    except Exception:
        s.rollback()
        raise
    return plan

def overrides(s):
    return s.query(FefoOverride).order_by(FefoOverride.id.desc()).limit(200).all()
