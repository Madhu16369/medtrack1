from datetime import date, timedelta
from sqlalchemy import func, update
from database.models import (ApprovalItem, ApprovalRequest, Batch, Department,
                             StockBalance, StockEvent, now)
from authentication import approvals
from authentication.permissions import audit, require

def _post(s, user_id, kind, batch, dept, change, doc, quarantine=0, **extra):
    """The only function that changes stock. The caller commits."""
    doc = (doc or "").strip()
    if not doc:
        raise ValueError("Enter a document reference or reason.")
    key = (StockBalance.batch_id == batch.id, StockBalance.department_id == dept)
    if not s.get(StockBalance, (batch.id, dept)):
        s.add(StockBalance(batch_id=batch.id, department_id=dept, quantity=0, quarantined=0))
        s.flush()
    done = s.execute(update(StockBalance).where(*key,
        StockBalance.quantity + change >= 0, StockBalance.quarantined + quarantine >= 0)
        .values(quantity=StockBalance.quantity + change,
                quarantined=StockBalance.quarantined + quarantine))
    if done.rowcount != 1:
        raise ValueError("Not enough stock for this operation.")
    since = now().replace(tzinfo=None) - timedelta(seconds=60)
    if s.query(StockEvent).filter(StockEvent.batch_id == batch.id,
            StockEvent.department_id == dept, StockEvent.event_type == kind,
            StockEvent.quantity_change == change, StockEvent.quarantine_change == quarantine,
            StockEvent.document_ref == doc, StockEvent.timestamp > since).first():
        raise ValueError("Duplicate scan: this was recorded less than a minute ago.")
    e = StockEvent(medicine_id=batch.medicine_id, batch_id=batch.id, event_type=kind,
                   department_id=dept, quantity_change=change, quarantine_change=quarantine,
                   user_id=user_id, document_ref=doc, **extra)
    s.add(e)
    s.flush()
    audit(s, user_id, f"{kind} event #{e.id}")
    return e

def _positive(qty):
    if int(qty) <= 0:
        raise ValueError("Quantity must be more than zero.")
    return int(qty)

def _not_expired(batch):
    if batch.expiry_date < date.today():
        raise ValueError("This batch has expired.")

def record(s, user_id, kind, batch_id, dept, qty, doc):
    """Receipt, Issue, Quarantine and Release (no prior approval needed)."""
    permission = "decide_approval" if kind == "Release" else "manage_stock"
    require(s, user_id, permission, dept)
    batch, qty = s.get(Batch, batch_id), _positive(qty)
    if kind in ("Receipt", "Issue"):
        _not_expired(batch)
    change, held = {"Receipt": (qty, 0), "Issue": (-qty, 0),
                    "Quarantine": (-qty, qty), "Release": (qty, -qty)}[kind]
    route = {"destination_id": dept} if kind == "Receipt" else {"source_id": dept}
    _post(s, user_id, kind, batch, dept, change, doc, held, **route)
    s.commit()

def request_movement(s, user_id, operation, batch_id, dept, qty, reason,
                     destination=None, from_quarantine=False):
    require(s, user_id, "request_approval", dept)
    qty = int(qty) if operation == "stock correction" else _positive(qty)
    if qty == 0:
        raise ValueError("Quantity cannot be zero.")
    if operation == "transfer" and destination in (None, dept):
        raise ValueError("Choose a different destination department.")
    if not reason.strip():
        raise ValueError("Enter a reason.")
    batch = s.get(Batch, batch_id)
    to = f" to {s.get(Department, destination).name}" if operation == "transfer" else ""
    held = " (quarantined stock)" if from_quarantine and operation != "transfer" else ""
    req = approvals.request_approval(s, user_id, operation, dept,
        f"Batch {batch.batch_no} (id {batch.id}), qty {qty}{to}{held}: {reason.strip()}")
    s.add(ApprovalItem(approval_id=req.id, batch_id=batch.id, quantity=qty,
        destination_id=destination if operation == "transfer" else None,
        from_quarantine=bool(held)))
    s.commit()

def execute(s, user_id, approval_id, doc):
    req, item = s.get(ApprovalRequest, approval_id), s.get(ApprovalItem, approval_id)
    if not req or not item:
        raise ValueError("This approval has no stock attached.")
    require(s, user_id, "manage_stock", req.department_id)
    claimed = s.execute(update(ApprovalRequest)
        .where(ApprovalRequest.id == approval_id, ApprovalRequest.status == "approved")
        .values(status="executed", executed_by=user_id, executed_at=now()))
    if claimed.rowcount != 1:
        raise ValueError("Not approved, or already executed.")
    batch, dept, qty = s.get(Batch, item.batch_id), req.department_id, item.quantity
    ref = {"approval_id": approval_id}
    if req.operation == "transfer":
        _not_expired(batch)
        out = _post(s, user_id, "Transfer", batch, dept, -qty, doc,
                    source_id=dept, destination_id=item.destination_id, **ref)
        _post(s, user_id, "Transfer", batch, item.destination_id, qty, doc, source_id=dept,
              destination_id=item.destination_id, linked_event_id=out.id, **ref)
    else:
        kind = {"disposal": "Disposal", "return": "Return",
                "stock correction": "Adjustment"}[req.operation]
        change = qty if kind == "Adjustment" else -qty
        usable, held = (0, change) if item.from_quarantine else (change, 0)
        _post(s, user_id, kind, batch, dept, usable, doc, held, source_id=dept, **ref)
    s.commit()

def reconcile(s):
    """Returns every balance that disagrees with the ledger (empty = healthy)."""
    ledger = {(b, d): (q, h) for b, d, q, h in s.query(
        StockEvent.batch_id, StockEvent.department_id, func.sum(StockEvent.quantity_change),
        func.sum(StockEvent.quarantine_change))
        .group_by(StockEvent.batch_id, StockEvent.department_id)}
    saved = {(b.batch_id, b.department_id): (b.quantity, b.quarantined)
             for b in s.query(StockBalance)}
    return [{"batch_id": k[0], "department_id": k[1], "ledger": ledger.get(k, (0, 0)),
             "balance": saved.get(k, (0, 0))} for k in ledger.keys() | saved.keys()
            if ledger.get(k, (0, 0)) != saved.get(k, (0, 0))]
