from getpass import getpass
from database.connection import make_session_factory
from database.models import Department, User
from authentication.permissions import seed_roles
from authentication.login import add_user

with make_session_factory()() as s:
    seed_roles(s)
    for name in ["Central Pharmacy", "ICU", "Emergency"]:
        if not s.query(Department).filter_by(name=name).first():
            s.add(Department(name=name))
    s.commit()
    if s.query(User).first():
        print("Users already exist. Nothing to do.")
    else:
        add_user(s, input("Admin username: "), getpass("Password (min 8, hidden): "), "Administrator")
        s.commit()
        print("Administrator created.")
