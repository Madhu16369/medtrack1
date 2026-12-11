from sqlalchemy import update
from database.models import ApprovalRequest, User, now
from authentication.permissions import audit, require

OPERATIONS = ["disposal", "transfer", "return", "stock correction"]

def request_approval(s, user_id, operation, department_id, details):
    require(s, user_id, "request_approval", department_id)
    if operation not in OPERATIONS:
        raise ValueError("Choose a valid operation.")
    if not (details or "").strip():
        raise ValueError("Type the medicine, batch, quantity and reason in the text box.")
    if len(details.strip()) < 10:
        raise ValueError("Please give more detail (medicine, batch, quantity and reason).")
    req = ApprovalRequest(operation=operation, department_id=department_id,
                          details=details.strip(), requested_by=user_id)
    s.add(req)
    s.flush()
    audit(s, user_id, f"requested {operation} #{req.id}")
    s.commit()
    return req

def decide(s, user_id, request_id, approve):
    req = s.get(ApprovalRequest, request_id)
    if not req:
        raise ValueError("Request not found.")
    require(s, user_id, "decide_approval", req.department_id)
    if req.requested_by == user_id:
        raise PermissionError("You cannot decide your own request.")
    status = "approved" if approve else "rejected"
    # Conditional update: only one decision can ever succeed
    result = s.execute(update(ApprovalRequest)
        .where(ApprovalRequest.id == request_id, ApprovalRequest.status == "pending")
        .values(status=status, decided_by=user_id, decided_at=now()))
    if result.rowcount != 1:
        s.rollback()
        raise ValueError("This request was already decided.")
    audit(s, user_id, f"{status} request #{request_id}")
    s.commit()

def visible_requests(s, user_id):
    ids = [d.id for d in s.get(User, user_id).departments]
    return (s.query(ApprovalRequest).filter(ApprovalRequest.department_id.in_(ids))
            .order_by(ApprovalRequest.id.desc()).all())
