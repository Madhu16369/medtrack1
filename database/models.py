from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Table, Boolean, Date, UniqueConstraint, CheckConstraint, DDL, event
from sqlalchemy.orm import DeclarativeBase, relationship

def now():
    return datetime.now(timezone.utc)

class Base(DeclarativeBase):
    pass

role_permissions = Table("role_permissions", Base.metadata,
    Column("role_id", ForeignKey("roles.id"), primary_key=True),
    Column("permission_id", ForeignKey("permissions.id"), primary_key=True))

user_department_access = Table("user_department_access", Base.metadata,
    Column("user_id", ForeignKey("users.id"), primary_key=True),
    Column("department_id", ForeignKey("departments.id"), primary_key=True))

class Permission(Base):
    __tablename__ = "permissions"
    id = Column(Integer, primary_key=True)
    code = Column(String, unique=True, nullable=False)

class Role(Base):
    __tablename__ = "roles"
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True, nullable=False)
    permissions = relationship(Permission, secondary=role_permissions, lazy="selectin")

class Department(Base):
    __tablename__ = "departments"
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True, nullable=False)

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role_id = Column(ForeignKey("roles.id"), nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    role = relationship(Role, lazy="selectin")
    departments = relationship(Department, secondary=user_department_access, lazy="selectin")

class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    id = Column(Integer, primary_key=True)
    operation = Column(String, nullable=False)
    department_id = Column(ForeignKey("departments.id"), nullable=False, index=True)
    details = Column(String, nullable=False)
    status = Column(String, default="pending", nullable=False, index=True)
    requested_by = Column(ForeignKey("users.id"), nullable=False)
    requested_at = Column(DateTime, default=now)
    decided_by = Column(ForeignKey("users.id"))
    decided_at = Column(DateTime)
    executed_by = Column(ForeignKey("users.id"))   # filled by Module 3
    executed_at = Column(DateTime)

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    user_id = Column(ForeignKey("users.id"))
    action = Column(String, nullable=False)
    timestamp = Column(DateTime, default=now, index=True)

class Medicine(Base):
    __tablename__ = "medicines"
    id = Column(Integer, primary_key=True)
    identity = Column(String, unique=True, nullable=False)  # blocks duplicates
    generic_name = Column(String, nullable=False, index=True)
    brand_name = Column(String, nullable=False)
    strength = Column(String, nullable=False)
    dosage_form = Column(String, nullable=False)
    manufacturer = Column(String, nullable=False)
    atc_category = Column(String)
    criticality = Column(String, nullable=False)
    storage = Column(String, nullable=False)

class Batch(Base):
    __tablename__ = "batches"
    __table_args__ = (UniqueConstraint("medicine_id", "batch_no"),)
    id = Column(Integer, primary_key=True)
    medicine_id = Column(ForeignKey("medicines.id"), nullable=False, index=True)
    batch_no = Column(String, nullable=False)
    expiry_date = Column(Date, nullable=False, index=True)

class Barcode(Base):
    __tablename__ = "barcodes"
    id = Column(Integer, primary_key=True)
    code = Column(String, unique=True, nullable=False)
    kind = Column(String, nullable=False)          # EAN13 or CODE128
    medicine_id = Column(ForeignKey("medicines.id"), nullable=False)
    batch_id = Column(ForeignKey("batches.id"))    # empty = product barcode

class StockBalance(Base):   # projection of the ledger
    __tablename__ = "stock_balances"
    __table_args__ = (CheckConstraint("quantity >= 0 AND quarantined >= 0"),)
    batch_id = Column(ForeignKey("batches.id"), primary_key=True)
    department_id = Column(ForeignKey("departments.id"), primary_key=True)
    quantity = Column(Integer, nullable=False, default=0)
    quarantined = Column(Integer, nullable=False, default=0)

class StockEvent(Base):     # append-only ledger
    __tablename__ = "stock_events"
    id = Column(Integer, primary_key=True)
    medicine_id = Column(ForeignKey("medicines.id"), nullable=False)
    batch_id = Column(ForeignKey("batches.id"), nullable=False, index=True)
    event_type = Column(String, nullable=False)
    quantity_change = Column(Integer, nullable=False)
    quarantine_change = Column(Integer, nullable=False, default=0)
    department_id = Column(ForeignKey("departments.id"), nullable=False)
    source_id = Column(ForeignKey("departments.id"))
    destination_id = Column(ForeignKey("departments.id"))
    timestamp = Column(DateTime, default=now, index=True)
    user_id = Column(ForeignKey("users.id"), nullable=False)
    approval_id = Column(ForeignKey("approval_requests.id"))
    document_ref = Column(String, nullable=False)
    linked_event_id = Column(ForeignKey("stock_events.id"))  # transfer-in -> transfer-out

class ApprovalItem(Base):   # exact stock that an approval covers
    __tablename__ = "approval_items"
    approval_id = Column(ForeignKey("approval_requests.id"), primary_key=True)
    batch_id = Column(ForeignKey("batches.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    destination_id = Column(ForeignKey("departments.id"))
    from_quarantine = Column(Boolean, nullable=False, default=False)

for action in ("UPDATE", "DELETE"):
    event.listen(StockEvent.__table__, "after_create", DDL(
        f"CREATE TRIGGER no_{action.lower()}_events BEFORE {action} ON stock_events "
        "BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END"))

class FefoOverride(Base):   # every deliberate break of FEFO order
    __tablename__ = "fefo_overrides"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=now, index=True)
    user_id = Column(ForeignKey("users.id"), nullable=False)
    department_id = Column(ForeignKey("departments.id"), nullable=False)
    medicine_id = Column(ForeignKey("medicines.id"), nullable=False)
    recommended_batch_id = Column(ForeignKey("batches.id"), nullable=False)
    chosen_batch_id = Column(ForeignKey("batches.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    reason = Column(String, nullable=False)
    document_ref = Column(String, nullable=False)

from sqlalchemy import Float

class DemandRecord(Base):   # one row per day; requested stays empty when unknown
    __tablename__ = "demand_records"
    __table_args__ = (UniqueConstraint("medicine_id", "department_id", "day", "data_source"),)
    id = Column(Integer, primary_key=True)
    medicine_id = Column(ForeignKey("medicines.id"), nullable=False, index=True)
    department_id = Column(ForeignKey("departments.id"), nullable=False)
    day = Column(Date, nullable=False)
    requested = Column(Float)
    issued = Column(Float, nullable=False)
    stock_level = Column(Float)
    stockout = Column(Boolean, nullable=False, default=False)
    data_source = Column(String, nullable=False)
    is_simulated = Column(Boolean, nullable=False, default=False)
    simulation_seed = Column(Integer)

class ForecastRun(Base):
    __tablename__ = "forecast_runs"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=now)
    user_id = Column(ForeignKey("users.id"), nullable=False)
    medicine_id = Column(ForeignKey("medicines.id"), nullable=False)
    department_id = Column(ForeignKey("departments.id"), nullable=False)
    freq = Column(String, nullable=False)
    horizon = Column(Integer, nullable=False)
    data_source = Column(String, nullable=False)
    model_version = Column(String, nullable=False)
    metrics = Column(String, nullable=False)    # JSON backtest table
    forecast = Column(String, nullable=False)   # JSON lower/median/upper

from sqlalchemy import LargeBinary

class WastageModelRun(Base):
    __tablename__ = "wastage_model_runs"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=now)
    user_id = Column(ForeignKey("users.id"), nullable=False)
    data_source = Column(String, nullable=False)    # e.g. "SIMULATED seed=7"
    model_version = Column(String, nullable=False)
    metrics = Column(String, nullable=False)        # JSON
    blob = Column(LargeBinary, nullable=False)      # fitted models (joblib)

class Supplier(Base):
    __tablename__ = "suppliers"
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True, nullable=False)
    lead_time_days = Column(Integer, nullable=False)

class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id = Column(Integer, primary_key=True)
    medicine_id = Column(ForeignKey("medicines.id"), nullable=False, index=True)
    department_id = Column(ForeignKey("departments.id"), nullable=False)
    supplier_id = Column(ForeignKey("suppliers.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    expected_date = Column(Date, nullable=False)
    status = Column(String, default="open", nullable=False)   # open / received / cancelled
    created_by = Column(ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=now)

class ReplenishmentRun(Base):
    __tablename__ = "replenishment_runs"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=now)
    user_id = Column(ForeignKey("users.id"), nullable=False)
    medicine_id = Column(ForeignKey("medicines.id"), nullable=False)
    department_id = Column(ForeignKey("departments.id"), nullable=False)
    inputs = Column(String, nullable=False)    # JSON: assumptions and parameters
    results = Column(String, nullable=False)   # JSON: policy comparison

class RedistributionRun(Base):
    __tablename__ = "redistribution_runs"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=now)
    user_id = Column(ForeignKey("users.id"), nullable=False)
    inputs = Column(String, nullable=False)    # JSON: parameters and assumptions
    results = Column(String, nullable=False)   # JSON: strategy comparison and plan

class GoodsReceipt(Base):   # one inspected delivery; stock changes only through the ledger
    __tablename__ = "goods_receipts"
    id = Column(Integer, primary_key=True)
    po_id = Column(ForeignKey("purchase_orders.id"), nullable=False, index=True)
    medicine_id = Column(ForeignKey("medicines.id"), nullable=False)       # as written on the delivery note
    department_id = Column(ForeignKey("departments.id"), nullable=False)
    supplier_id = Column(ForeignKey("suppliers.id"), nullable=False)
    batch_no = Column(String, nullable=False)
    manufacturer = Column(String, nullable=False)
    delivered_qty = Column(Integer, nullable=False)
    mfg_date = Column(Date)
    expiry_date = Column(Date, nullable=False)
    packaging_ok = Column(Boolean, nullable=False)
    storage_ok = Column(Boolean, nullable=False)
    cold_required = Column(Boolean, nullable=False, default=False)
    cold_ok = Column(Boolean, nullable=False, default=False)
    contract_flexible = Column(Boolean, nullable=False, default=False)
    short_waiver = Column(Boolean, nullable=False, default=False)
    min_days = Column(Integer, nullable=False)
    notes = Column(String)
    status = Column(String, nullable=False, default="pending")             # pending / decided
    recommended = Column(String)
    recommended_qty = Column(Integer)
    decision = Column(String)
    accepted_qty = Column(Integer, default=0)
    quarantined_qty = Column(Integer, default=0)
    rejected_qty = Column(Integer, default=0)
    deviation_reason = Column(String)
    evidence = Column(String)                                              # JSON: checks, economics
    created_by = Column(ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=now)
    decided_by = Column(ForeignKey("users.id"))
    decided_at = Column(DateTime)

class SupplierOutcome(Base):   # manually entered history: counts of good and bad outcomes for one measure
    __tablename__ = "supplier_outcomes"
    id = Column(Integer, primary_key=True)
    supplier_id = Column(ForeignKey("suppliers.id"), nullable=False, index=True)
    measure = Column(String, nullable=False)
    successes = Column(Integer, nullable=False)
    failures = Column(Integer, nullable=False)
    note = Column(String)
    recorded_by = Column(ForeignKey("users.id"), nullable=False)
    recorded_at = Column(DateTime, default=now)

class WasteWhyRun(Base):    # stored analysis with its assumptions
    __tablename__ = "wastewhy_runs"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=now)
    user_id = Column(ForeignKey("users.id"), nullable=False)
    batch_id = Column(ForeignKey("batches.id"))
    department_id = Column(ForeignKey("departments.id"))
    data_source = Column(String, nullable=False)    # LEDGER or PLANTED seed=n
    result = Column(String, nullable=False)         # JSON
    assumptions = Column(String, nullable=False)    # JSON

class TwinExperiment(Base):   # simulated experiments only; never mixed with real observations
    __tablename__ = "twin_experiments"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=now)
    user_id = Column(ForeignKey("users.id"), nullable=False)
    kind = Column(String, nullable=False)
    data_source = Column(String, nullable=False)
    config = Column(String, nullable=False)
    results = Column(String, nullable=False)
