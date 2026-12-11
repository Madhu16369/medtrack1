from database.models import AuditLog, Permission, Role, User

ROLE_PERMISSIONS = {
    "Administrator": ["manage_users", "view_audit"],
    "Pharmacy Manager": ["request_approval", "decide_approval", "view_audit", "manage_medicines", "manage_stock"],
    "Pharmacist": ["request_approval", "manage_medicines", "manage_stock"],
}

def seed_roles(s):
    perms = {p.code: p for p in s.query(Permission)}
    for name, codes in ROLE_PERMISSIONS.items():
        role = s.query(Role).filter_by(name=name).first()
        if not role:
            role = Role(name=name)
            s.add(role)
        for c in codes:   # also adds new permissions to an existing database
            perms.setdefault(c, Permission(code=c))
            if perms[c] not in role.permissions:
                role.permissions.append(perms[c])
    s.commit()

def can(user, code, department_id=None):
    if not user or not user.active:
        return False
    if code not in [p.code for p in user.role.permissions]:
        return False
    return department_id is None or department_id in [d.id for d in user.departments]

def require(s, user_id, code, department_id=None):
    """Re-reads the user from the database, so stale sessions cannot act."""
    user = s.get(User, user_id, populate_existing=True)
    if not can(user, code, department_id):
        raise PermissionError("You are not authorised for this action.")
    return user

def audit(s, user_id, action):
    s.add(AuditLog(user_id=user_id, action=action))
