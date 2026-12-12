import datetime
import json
import os
import re
import sqlite3
import urllib.request
import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from google import genai
from PIL import Image

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:
    pass

try:
    import psycopg2
except Exception:
    psycopg2 = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "fleet_inventory.db")

st.set_page_config(page_title="ABOSI CAR RENTALS • Fleet Command", page_icon="🚗", layout="wide")

def get_secret(key: str) -> str:
    val = os.environ.get(key, "")
    if not val:
        try:
            if key in st.secrets:
                val = str(st.secrets[key]).strip()
            else:
                for _, v in st.secrets.items():
                    if isinstance(v, dict) and key in v:
                        val = str(v[key]).strip()
                        break
        except Exception:
            pass
    return val.strip().strip("'").strip('"')

RAW_DB_URL = get_secret("DATABASE_URL")
m_uri = re.search(r"(postgres(?:ql)?://[^\s'\"]+)", RAW_DB_URL)
DATABASE_URL = m_uri.group(1) if m_uri else RAW_DB_URL
USE_POSTGRES = bool(DATABASE_URL and psycopg2 is not None)
PG_CONN_ERR = ""

def get_conn():
    global USE_POSTGRES, PG_CONN_ERR
    if USE_POSTGRES:
    st.success("🟢 Connected to Persistent Cloud PostgreSQL Database (Data saved permanently across devices)")
else:
    diag = []
    if PG_CONN_ERR:
        diag.append(f"Connection failed: {PG_CONN_ERR}")
    if not DATABASE_URL:
        diag.append("DATABASE_URL secret empty/not found")
    elif "@db." in DATABASE_URL:
        diag.append("Use Supabase Session Pooler (.pooler.supabase.com) instead of @db. IPv6 host")
    if psycopg2 is None:
        diag.append("psycopg2-binary not installed")
    st.warning(f"🟡 Local SQLite Mode — {' | '.join(diag) or 'fallback'}")

total_cars = len(df)
avail_cars = int((df["Status"] == "Available").sum()) if total_cars else 0
rented_cars = int((df["Status"] == "Rented").sum()) if total_cars else 0
maint_cars = int((df["Status"] == "Maintenance").sum()) if total_cars else 0
util_pct = (rented_cars / total_cars * 100.0) if total_cars else 0.0
active_daily_rev = float(df.loc[df["Status"] == "Rented", "Daily_Rate"].sum()) if total_cars else 0.0
contract_total = float((df.loc[df["Status"] == "Rented", "Daily_Rate"] * df.loc[df["Status"] == "Rented", "Days"].clip(lower=1)).sum()) if total_cars else 0.0

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Total Fleet", total_cars, f"{avail_cars} Ready")
k2.metric("Fleet Utilization", f"{util_pct:.0f}%", f"{rented_cars} Rented")
k3.metric("In Maintenance", maint_cars)
k4.metric("Daily Run Rate", f"${active_daily_rev:,.2f}/day")
k5.metric("Open Contract Value", f"${contract_total:,.2f}")

if total_cars > 0:
    v1, v2, v3 = st.columns(3)
    with v1:
        st.markdown("#### Fleet Status Mix")
        status_counts = df["Status"].value_counts().reindex(["Available", "Rented", "Maintenance"], fill_value=0).reset_index()
        status_counts.columns = ["Status", "Count"]
        status_counts = status_counts[status_counts["Count"] > 0]
        donut = (
            alt.Chart(status_counts)
            .mark_arc(innerRadius=58, outerRadius=95, cornerRadius=6)
            .encode(
                theta=alt.Theta(field="Count", type="quantitative"),
                color=alt.Color(
                    field="Status",
                    type="nominal",
                    scale=alt.Scale(domain=["Available", "Rented", "Maintenance"], range=["#10B981", "#F59E0B", "#EF4444"]),
                    legend=alt.Legend(orient="bottom"),
                ),
                tooltip=["Status", "Count"],
            )
            .properties(height=240)
        )
        st.altair_chart(donut, use_container_width=True)

    with v2:
        st.markdown("#### Inventory by Make & Status")
        make_status = df.groupby(["Make", "Status"]).size().reset_index(name="Vehicles")
        make_bar = (
            alt.Chart(make_status)
            .mark_bar(cornerRadiusTopRight=5, cornerRadiusBottomRight=5)
            .encode(
                x=alt.X("Vehicles:Q", title="Vehicles", axis=alt.Axis(tickMinStep=1)),
                y=alt.Y("Make:N", sort="-x", title=""),
                color=alt.Color(
                    "Status:N",
                    scale=alt.Scale(domain=["Available", "Rented", "Maintenance"], range=["#10B981", "#F59E0B", "#EF4444"]),
                    legend=None,
                ),
                tooltip=["Make", "Status", "Vehicles"],
            )
            .properties(height=240)
        )
        st.altair_chart(make_bar, use_container_width=True)

    with v3:
        st.markdown("#### Daily Rate Potential by Make ($)")
        rev_make = df.groupby("Make", as_index=False)["Daily_Rate"].sum()
        rev_chart = (
            alt.Chart(rev_make)
            .mark_bar(color="#38BDF8", cornerRadiusTopRight=5, cornerRadiusBottomRight=5)
            .encode(
                x=alt.X("Daily_Rate:Q", title="Daily Rate ($)"),
                y=alt.Y("Make:N", sort="-x", title=""),
                tooltip=["Make", alt.Tooltip("Daily_Rate:Q", format="$,.2f")],
            )
            .properties(height=240)
        )
        st.altair_chart(rev_chart, use_container_width=True)

st.subheader("🔍 Vehicle Search & Active Rental Tracker")
s_col1, s_col2, s_col3 = st.columns([2.2, 1.3, 1])
with s_col1:
    search_q = st.text_input("Search VIN (full or last 6), Make, Model, Plate, or Renter", placeholder="e.g., 1HGCM8, Camry, NC-8821, or John Doe...").strip().lower()
with s_col2:
    status_filter = st.multiselect("Filter Status", options=["Available", "Rented", "Maintenance"], default=["Available", "Rented", "Maintenance"])
with s_col3:
    st.write("")
    st.write("")
    if not df.empty:
        st.download_button("⬇️ Export Fleet CSV", data=df.to_csv(index=False).encode("utf-8"), file_name=f"abosi_fleet_inventory_{datetime.date.today()}.csv", mime="text/csv", use_container_width=True)

filtered_df = df.copy()
if not filtered_df.empty:
    if status_filter:
        filtered_df = filtered_df[filtered_df["Status"].isin(status_filter)]
    if search_q:
        mask = (
            filtered_df["VIN"].str.lower().str.contains(search_q, na=False)
            | filtered_df["Year"].astype(str).str.lower().str.contains(search_q, na=False)
            | filtered_df["Make"].str.lower().str.contains(search_q, na=False)
            | filtered_df["Model"].str.lower().str.contains(search_q, na=False)
            | filtered_df["Plate"].str.lower().str.contains(search_q, na=False)
            | filtered_df["Renter"].str.lower().str.contains(search_q, na=False)
        )
        filtered_df = filtered_df[mask]

st.dataframe(filtered_df, use_container_width=True, hide_index=True)

with tab_checkout:
    if df.empty:
        st.info("No vehicles in database yet. Add or scan your first vehicle above!")
    else:
        options = {
            f"{row['VIN']} — {row['Year']} {row['Make']} {row['Model']} ({row['Plate'] or 'No Plate'}) [{row['Status']}]": row
            for _, row in df.iterrows()
        }
        chosen_label = st.selectbox("Select Vehicle", list(options.keys()), key="manage_select")
        sel = options[chosen_label]
        u1, u2, u3, u4 = st.columns(4)
        new_status = u1.selectbox(
            "Status",
            ["Available", "Rented", "Maintenance"],
            index=["Available", "Rented", "Maintenance"].index(sel["Status"]) if sel["Status"] in ["Available", "Rented", "Maintenance"] else 0,
            key="upd_status",
        )
        new_renter = u2.text_input("Renter Full Name", value=sel["Renter"] or "", key="upd_renter")
        new_days = u3.number_input("Rental Duration (Days)", min_value=1, max_value=365, value=max(1, int(sel["Days"] or 3)), key="upd_days")
        new_checkout = u4.date_input("Check-Out Date", value=datetime.date.today(), key="upd_chk")

        m1, m2, m3 = st.columns(3)
        new_mileage = m1.number_input("Odometer Mileage", min_value=0, step=50, value=int(sel["Mileage"] or 0), key="upd_mi")
        new_rate = m2.number_input("Daily Rate ($)", min_value=0.0, step=5.0, value=float(sel["Daily_Rate"] or 55.0), key="upd_rate")
        new_plate = m3.text_input("License Plate", value=sel["Plate"] or "", key="upd_plate")
        new_notes = st.text_input("Inspection / Rental Notes", value=sel["Notes"] or "", key="upd_notes")

        calc_return = new_checkout + datetime.timedelta(days=int(new_days))
        st.caption(f"If Rented: Expected Return = **{calc_return.strftime('%Y-%m-%d')}** | Estimated Total = **${new_days * new_rate:,.2f}**")

        b1, b2 = st.columns([3, 1])
        if b1.button("✅ Save Rental / Status Update", type="primary", use_container_width=True, key="btn_upd_save"):
            exp_ret_str = calc_return.strftime("%Y-%m-%d") if new_status == "Rented" else ""
            chk_str = new_checkout.strftime("%Y-%m-%d") if new_status == "Rented" else ""
            upsert_vehicle(
                sel["VIN"], sel["Year"], sel["Make"], sel["Model"], sel["Trim"] or "",
                sel["Color"] or "", new_plate, new_mileage, new_status, new_rate,
                new_renter, new_days, chk_str, exp_ret_str, new_notes
            )
            st.success(f"✅ Updated {sel['Year']} {sel['Make']} {sel['Model']} ({new_status})!")
            st.rerun()
        if b2.button("🗑️ Delete Vehicle", use_container_width=True, key="btn_upd_del"):
            delete_vehicle(sel["VIN"])
            st.warning(f"Deleted {sel['VIN']} from fleet database.")
            st.rerun()

with tab_receipt:
    rented_df = df[df["Status"] == "Rented"] if not df.empty else pd.DataFrame()
    target_df = rented_df if not rented_df.empty else df
    if target_df.empty:
        st.info("No vehicles available to generate a receipt yet.")
    else:
        if rented_df.empty:
            st.warning("No vehicles are currently marked 'Rented'. Showing all vehicles so you can preview a sample receipt.")
        r_col1, r_col2 = st.columns([2, 1])
        with r_col1:
            rec_options = {
                f"{row['Renter'] or 'Unassigned'} — {row['Year']} {row['Make']} {row['Model']} ({row['VIN']})": row
                for _, row in target_df.iterrows()
            }
            rec_choice = st.selectbox("Select Rented Vehicle for Receipt", list(rec_options.keys()), key="rec_select")
        with r_col2:
            agency_name = st.text_input("Rental Company Header", value="ABOSI CAR RENTALS", key="rec_agency")

        chosen_row = rec_options[rec_choice]
        receipt_html = build_receipt_html(chosen_row, agency_name=agency_name.strip() or "ABOSI CAR RENTALS")
        st.download_button(
            "⬇️ Download Printable Receipt (.HTML)",
            data=receipt_html.encode("utf-8"),
            file_name=f"ABOSI_Receipt_{chosen_row['VIN'][-6:]}_{datetime.date.today()}.html",
            mime="text/html",
        )
        components.html(receipt_html, height=620, scrolling=True)
