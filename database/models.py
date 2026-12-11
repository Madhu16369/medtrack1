from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Table, Boolean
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
