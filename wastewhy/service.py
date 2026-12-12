import json
from datetime import date
from database.models import Batch, Department, Medicine, StockBalance, StockEvent, WasteWhyRun
from authentication.permissions import audit, require
from wastewhy import engine

day = lambda ts: ts.date().toordinal()

def wasted_batches(s, dept_ids):
    """Expired batches that still hold stock or were disposed of, per department."""
    out = []
    for b in s.query(Batch).filter(Batch.expiry_date < date.today()):
        for d in dept_ids:
            w = _wasted(s, b.id, d)
            if w > 0:
                out.append((b, s.get(Department, d), w))
    return out

def _wasted(s, batch_id, dept):
    bal = s.get(StockBalance, (batch_id, dept))
    disposed = -sum(e.quantity_change + e.quarantine_change for e in s.query(StockEvent)
                    .filter_by(batch_id=batch_id, department_id=dept, event_type="Disposal"))
    return (bal.quantity + bal.quarantined if bal else 0) + disposed

def build(s, batch_id, dept, **params):
    b = s.get(Batch, batch_id)
    mine = s.query(StockEvent).filter_by(batch_id=batch_id, department_id=dept)
    ins = [e for e in mine if e.quantity_change > 0 and e.event_type in ("Receipt", "Transfer")]
    if not ins:
        raise ValueError("No receipt found for this batch in this department.")
    recv, exp = min(day(e.timestamp) for e in ins), b.expiry_date.toordinal()
    events = []
    for e in s.query(StockEvent).join(Batch, Batch.id == StockEvent.batch_id).filter(
            StockEvent.medicine_id == b.medicine_id, StockEvent.event_type == "Issue"):
        other_b = s.get(Batch, e.batch_id)
        if e.department_id != dept:
            events.append(("other", day(e.timestamp), -e.quantity_change))
        elif e.batch_id == batch_id:
            events.append(("this", day(e.timestamp), -e.quantity_change))
        elif other_b.expiry_date > b.expiry_date:
            events.append(("later", day(e.timestamp), -e.quantity_change))
    inp = dict(received=sum(e.quantity_change for e in ins), recv_day=recv, expiry_day=exp,
               wasted=_wasted(s, batch_id, dept), events=events)
    return inp, engine.story(**inp, **params)

def run_batch(s, user_id, batch_id, dept, **params):
    require(s, user_id, "manage_stock", dept)
    inp, st = build(s, batch_id, dept, **params)
    a = engine.analyse(st)
    s.add(WasteWhyRun(user_id=user_id, batch_id=batch_id, department_id=dept, data_source="LEDGER",
        result=json.dumps(a), assumptions=json.dumps({**engine.DEFAULTS, **params})))
    audit(s, user_id, f"WasteWhy analysis of batch #{batch_id}")
    s.commit()
    return a, inp["events"]

def run_validation(s, user_id, seed=1):
    require(s, user_id, "manage_stock")
    m = engine.validate(seed=int(seed))
    s.add(WasteWhyRun(user_id=user_id, data_source=f"PLANTED seed={int(seed)}", result=json.dumps(m),
                      assumptions=json.dumps(engine.DEFAULTS)))
    s.commit()
    return m
