import json
import pandas as pd
import streamlit as st
from database.models import DemandRecord, ForecastRun, Medicine
from forecasting import methods as M, service as svc

def render(s, user, run):
    mine = {d.name: d.id for d in user.departments}
    meds = {f"{m.generic_name} {m.strength}": m.id for m in s.query(Medicine)}
    if not mine or not meds:
        st.info("You need a department and at least one registered medicine.")
        return
    dept = mine[st.sidebar.selectbox("Forecast department", list(mine))]
    med = meds[st.sidebar.selectbox("Forecast medicine", list(meds))]
    t_data, t_fc, t_runs = st.tabs(["Demand data", "Forecast", "Saved runs"])

    with t_data:
        st.caption("Requested demand stays unknown during stockouts; it is never treated as zero.")
        seed = st.number_input("Simulation seed", value=42, step=1)
        if st.button("Import SIMULATED sample (730 days, with stockouts)"):
            run(lambda: svc.import_frame(s, user.id, med, dept, svc.simulate(int(seed)),
                f"simulated seed={int(seed)}", True, int(seed)), "Simulated data imported.")
            st.rerun()
        up = st.file_uploader("Or upload real demand data (CSV or Excel)", type=["csv", "xlsx"])
        if up:
            df = pd.read_csv(up) if up.name.endswith("csv") else pd.read_excel(up)
            st.dataframe(df.head(5))
            cols, none = list(df.columns), "(none)"
            c_day = st.selectbox("Date column", cols)
            c_iss = st.selectbox("Issued quantity column", cols, index=min(1, len(cols) - 1))
            c_req, c_stk, c_out = (st.selectbox(t, [none, *cols]) for t in
                ("Requested quantity column (optional)", "Stock level column (optional)",
                 "Stockout flag column (optional)"))
            first = st.checkbox("Dates are day-first, like 31/12/2026")
            source = st.text_input("Data source name (e.g. Kaggle pharma-sales, M01AB)")
            sim = st.checkbox("This file is simulated")
            if st.button("Import file"):
                m = {"day": c_day, "issued": c_iss, "requested": c_req, "stock_level": c_stk, "stockout": c_out}
                frame = pd.DataFrame({k: df[v] for k, v in m.items() if v != none})
                frame["day"] = pd.to_datetime(frame["day"], dayfirst=first, errors="coerce")
                run(lambda: svc.import_frame(s, user.id, med, dept, frame, source, sim), "Imported.")
                st.rerun()

    sources = [r[0] for r in s.query(DemandRecord.data_source).filter_by(
        medicine_id=med, department_id=dept).distinct()]
    with t_fc:
        if not sources:
            st.info("Import demand data first.")
        else:
            src = st.selectbox("Data source", sources)
            sim = s.query(DemandRecord).filter_by(medicine_id=med, department_id=dept,
                data_source=src).first().is_simulated
            st.warning("SIMULATED data. Results are not real hospital observations.") if sim \
                else st.success("REAL data source (as labelled by you).")
            freq = st.selectbox("Aggregation", ["D", "W", "M"],
                format_func=lambda f: {"D": "Daily", "W": "Weekly", "M": "Monthly"}[f])
            h = int(st.number_input("Forecast horizon (periods)", 1, 90, 14))
            method = st.selectbox("Method for the forecast", [M.PROPOSED, "LightGBM quantile",
                *M.POINT])
            if st.button("Run backtest and forecast"):
                try:
                    st.session_state.fc = svc.run(s, user.id, med, dept, src, freq, h, method)
                except (ValueError, PermissionError) as e:
                    s.rollback(); st.error(str(e))
            if "fc" in st.session_state:
                frame, table, fc = st.session_state.fc
                gaps = frame[frame["demand"].isna()]
                st.write(f"**{len(gaps)} periods have unknown (censored) demand.** They are not scored; "
                         "values used to fit models there are interpolated estimates, not observations.")
                if len(gaps):
                    st.dataframe(gaps[["issued", "stockout_days"]].head(20))
                st.line_chart(pd.concat([frame[["demand", "issued"]].tail(180), fc]))
                st.subheader("Forecast (lower 10% / median / upper 90%)")
                st.dataframe(fc.round(1))
                st.subheader("Backtest on the chronological test set")
                st.dataframe(table, use_container_width=True)

    with t_runs:
        runs = s.query(ForecastRun).filter_by(medicine_id=med, department_id=dept).order_by(
            ForecastRun.id.desc()).limit(50).all()
        st.dataframe([{"Run": r.id, "Time (UTC)": r.timestamp, "Source": r.data_source,
            "Model version": r.model_version, "Aggregation": r.freq, "Horizon": r.horizon} for r in runs])
