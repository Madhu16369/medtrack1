from datetime import date
import pytest
from database.models import Batch
from medicine_master import barcode_service as bc, medicine_service as ms
from tests.test_authentication import env

DATA = dict(generic_name="Paracetamol", brand_name="Demo", strength="500 mg",
            dosage_form="Tablet", manufacturer="Test Pharma", atc_category="",
            criticality="Routine", storage="Room temperature")

def test_check_digit_and_gs1():
    assert bc.valid_gtin("4006381333931")
    assert not bc.valid_gtin("4006381333932")
    got = bc.parse_gs1("]d20104006381333931" "17270600" "10AB12")
    assert (got["batch"], got["expiry"]) == ("AB12", date(2027, 6, 30))
    with pytest.raises(ValueError):
        bc.parse_gs1("(99)123")

def test_register_batch_scan_and_duplicate(env):
    s, ph, *_ = env
    med = ms.save_medicine(s, ph.id, dict(DATA), "4006381333931")
    batch = ms.add_batch(s, ph.id, med.id, "b1", date(2027, 6, 30))
    assert bc.lookup(s, f"MTB{batch.id:06d}")[1].batch_no == "B1"
    assert bc.lookup(s, "4006381333931")[0].id == med.id
    with pytest.raises(ValueError):
        ms.save_medicine(s, ph.id, dict(DATA))
