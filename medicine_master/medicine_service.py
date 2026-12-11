from database.models import Barcode, Batch, Medicine
from authentication.permissions import audit, require
from medicine_master.barcode_service import valid_gtin

REQUIRED = ["generic_name", "brand_name", "strength", "dosage_form",
            "manufacturer", "criticality", "storage"]

def save_medicine(s, user_id, data, ean="", medicine_id=None):
    """Adds a medicine, or edits it when medicine_id is given."""
    require(s, user_id, "manage_medicines")
    data = {k: " ".join((v or "").split()) for k, v in data.items()}
    if not all(data.get(k) for k in REQUIRED):
        raise ValueError("Fill in every field (only ATC category is optional).")
    ean = ean.strip()
    if ean and not (len(ean) == 13 and valid_gtin(ean)):
        raise ValueError("EAN-13 must be 13 digits with a correct check digit.")
    identity = "|".join(data[k].lower().replace(" ", "") for k in REQUIRED[:5])
    other = s.query(Medicine).filter_by(identity=identity).first()
    if other and other.id != medicine_id:
        raise ValueError("This medicine is already registered.")
    if ean and s.query(Barcode).filter_by(code=ean).first():
        raise ValueError("That barcode is already registered.")
    med = s.get(Medicine, medicine_id) if medicine_id else Medicine()
    for key, value in data.items():
        setattr(med, key, value)
    med.identity = identity
    s.add(med)
    s.flush()
    if not medicine_id:
        s.add(Barcode(code=f"MED{med.id:05d}", kind="CODE128", medicine_id=med.id))
    if ean:
        s.add(Barcode(code=ean, kind="EAN13", medicine_id=med.id))
    audit(s, user_id, f"saved medicine #{med.id}")
    s.commit()
    return med

def add_batch(s, user_id, medicine_id, batch_no, expiry):
    require(s, user_id, "manage_medicines")
    batch_no = batch_no.strip().upper()
    if not batch_no:
        raise ValueError("Enter the batch number.")
    if s.query(Batch).filter_by(medicine_id=medicine_id, batch_no=batch_no).first():
        raise ValueError("This batch already exists for this medicine.")
    batch = Batch(medicine_id=medicine_id, batch_no=batch_no, expiry_date=expiry)
    s.add(batch)
    s.flush()
    s.add(Barcode(code=f"MTB{batch.id:06d}", kind="CODE128",
                  medicine_id=medicine_id, batch_id=batch.id))
    audit(s, user_id, f"added batch {batch_no} to medicine #{medicine_id}")
    s.commit()
    return batch
