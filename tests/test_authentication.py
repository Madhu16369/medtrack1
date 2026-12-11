import pytest
from database.connection import make_session_factory
from database.models import Department
from authentication import approvals, login
from authentication.permissions import seed_roles

@pytest.fixture
def env(tmp_path):
    with make_session_factory(f"sqlite:///{tmp_path}/t.db")() as s:
        seed_roles(s)
        icu, er = Department(name="ICU"), Department(name="ER")
        s.add_all([icu, er]); s.flush()
        ph = login.add_user(s, "pharm", "password123", "Pharmacist", [icu.id])
        mg = login.add_user(s, "boss", "password123", "Pharmacy Manager", [icu.id])
        s.commit()
        yield s, ph, mg, icu, er

def test_login_and_hashing(env):
    s, ph, *_ = env
    assert ph.password_hash != "password123"
    assert login.authenticate(s, "pharm", "password123")
    assert login.authenticate(s, "pharm", "wrong") is None

def test_approval_flow(env):
    s, ph, mg, icu, _ = env
    req = approvals.request_approval(s, ph.id, "disposal", icu.id, "10 units damaged")
    with pytest.raises(PermissionError):
        approvals.decide(s, ph.id, req.id, True)
    approvals.decide(s, mg.id, req.id, True)
    s.refresh(req)
    assert (req.status, req.decided_by) == ("approved", mg.id)
    with pytest.raises(ValueError):
        approvals.decide(s, mg.id, req.id, False)

def test_department_restriction(env):
    s, ph, _, _, er = env
    with pytest.raises(PermissionError):
        approvals.request_approval(s, ph.id, "disposal", er.id, "x")

def test_empty_details_rejected_with_clear_message(env):
    s, ph, _, icu, _ = env
    with pytest.raises(ValueError, match="text box"):
        approvals.request_approval(s, ph.id, "disposal", icu.id, "   ")
    with pytest.raises(ValueError, match="valid operation"):
        approvals.request_approval(s, ph.id, "nonsense", icu.id, "10 units damaged")

def test_manager_sees_only_own_department_requests(env):
    s, ph, mg, icu, er = env
    approvals.request_approval(s, ph.id, "disposal", icu.id, "10 units damaged")
    assert len(approvals.visible_requests(s, mg.id)) == 1
    other = login.add_user(s, "er_boss", "password123", "Pharmacy Manager", [er.id]); s.commit()
    assert approvals.visible_requests(s, other.id) == []
