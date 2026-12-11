import streamlit as st
from database.models import Barcode, Batch, Medicine
from medicine_master import barcode_service as bc, medicine_service as ms

FIELDS = {"generic_name": "Generic name", "brand_name": "Brand name", "strength": "Strength",
          "dosage_form": "Dosage form", "manufacturer": "Manufacturer",
          "atc_category": "ATC category (optional)", "storage": "Storage requirements"}

def render(s, user, run):
    meds = {f"#{m.id} {m.generic_name} {m.strength} ({m.brand_name})": m
            for m in s.query(Medicine).order_by(Medicine.generic_name)}
    add, batches, scan = st.tabs(["Medicines", "Batches & Labels", "Scan"])
    with add:
        choice = st.selectbox("Add new, or pick one to edit", ["New medicine", *meds])
        med = meds.get(choice)
        with st.form(f"med_{choice}"):
            data = {k: st.text_input(v, getattr(med, k, "") or "") for k, v in FIELDS.items()}
            levels = ["Critical", "Essential", "Routine"]
            data["criticality"] = st.selectbox("Criticality", levels,
                levels.index(med.criticality) if med else 2)
            ean = st.text_input("Add EAN-13 from the pack (optional)")
            if st.form_submit_button("Save medicine"):
                run(lambda: ms.save_medicine(s, user.id, data, ean, med.id if med else None),
                    "Medicine saved.")
                st.rerun()
        find = st.text_input("Search name or brand").lower()
        st.dataframe([{"Medicine": k, "Manufacturer": m.manufacturer,
                       "Criticality": m.criticality, "Storage": m.storage}
                      for k, m in meds.items() if find in k.lower()])
    with batches:
        if not meds:
            st.info("Register a medicine first.")
        else:
            name = st.selectbox("Medicine", list(meds))
            m = meds[name]
            with st.form("batch", clear_on_submit=True):
                no = st.text_input("Batch number")
                expiry = st.date_input("Expiry date")
                if st.form_submit_button("Add batch"):
                    run(lambda: ms.add_batch(s, user.id, m.id, no, expiry), "Batch added.")
                    st.rerun()
            labels = {}
            for b in s.query(Barcode).filter_by(medicine_id=m.id, kind="CODE128"):
                batch = s.get(Batch, b.batch_id) if b.batch_id else None
                labels[batch.batch_no if batch else "Product only"] = (b.code, batch)
            pick = st.selectbox("Label for", list(labels))
            code, batch = labels[pick]
            png = bc.label_png(code, f"{m.generic_name} {m.strength}",
                               batch.batch_no if batch else "")
            st.image(png)
            st.download_button("Download label", png, f"{code}.png", "image/png")
    with scan:
        source = st.radio("Input", ["Type or USB scanner", "Camera", "Upload photo"], horizontal=True)
        value = ""
        if source == "Type or USB scanner":
            value = st.text_input("Barcode")
        else:
            photo = (st.camera_input("Hold the barcode flat and well lit") if source == "Camera"
                     else st.file_uploader("Barcode photo", type=["png", "jpg", "jpeg"]))
            if photo:
                value = bc.decode_image(photo)
                if not value:
                    st.warning("No barcode detected. Try again or type it.")
        if value:
            try:
                m, batch, gs1 = bc.lookup(s, value)
                st.success(f"{m.generic_name} {m.strength} · {m.brand_name} · {m.manufacturer}")
                if batch:
                    st.write(f"Batch {batch.batch_no}, expires {batch.expiry_date}")
                    if gs1.get("expiry") not in (None, batch.expiry_date):
                        st.error("Expiry on the pack differs from the saved batch. Check it.")
                elif gs1:
                    st.write("Pack data (batch not yet registered):", gs1)
            except ValueError as e:
                st.error(str(e))
