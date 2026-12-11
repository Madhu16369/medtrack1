import bcrypt
from database.models import Department, Role, User
from authentication.permissions import audit, require

def hash_password(password):
    if len(password) < 8 or len(password.encode()) > 72:
        raise ValueError("Password must be 8 to 72 characters.")
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def verify(password, hashed):
    data = password.encode()
    return len(data) <= 72 and bcrypt.checkpw(data, hashed.encode())

def authenticate(s, username, password):
    user = s.query(User).filter_by(username=username.strip(), active=True).first()
    ok = bool(user) and verify(password, user.password_hash)
    audit(s, user.id if user else None, "login" if ok else "failed login")
    s.commit()
    return user if ok else None

def add_user(s, username, password, role_name, department_ids=()):
    username = username.strip()
    if not username or s.query(User).filter_by(username=username).first():
        raise ValueError("Username is empty or already taken.")
    user = User(username=username, password_hash=hash_password(password),
                role=s.query(Role).filter_by(name=role_name).one(),
                departments=[s.get(Department, i) for i in department_ids])
    s.add(user)
    s.flush()
    return user

def create_user(s, admin_id, username, password, role_name, department_ids):
    require(s, admin_id, "manage_users")
    user = add_user(s, username, password, role_name, department_ids)
    audit(s, admin_id, f"created user {user.username} ({role_name})")
    s.commit()
    return user

def change_password(s, user_id, old, new):
    user = s.get(User, user_id)
    if not verify(old, user.password_hash):
        raise ValueError("Current password is wrong.")
    user.password_hash = hash_password(new)
    audit(s, user_id, "changed password")
    s.commit()
