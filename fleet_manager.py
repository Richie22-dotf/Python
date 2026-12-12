import datetime
import json
import os
import re
import sqlite3
import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from google import genai
from PIL import Image

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "fleet_inventory.db")

st.set_page_config(page_title="ABOSI CAR RENTALS • Fleet Command", page_icon="🚗", layout="wide")

def get_conn():
    return sqlite3.connect(DB_PATH, check_same_thread=False)

def init_db():
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS vehicles (
            vin TEXT PRIMARY KEY,
            year TEXT,
            make TEXT,
            model TEXT,
            trim TEXT DEFAULT '',
            color TEXT DEFAULT '',
            plate TEXT DEFAULT '',
            mileage INTEGER DEFAULT 0,
            status TEXT DEFAULT 'Available',
            daily_rate REAL DEFAULT 0.0,
            renter_name TEXT DEFAULT '',
            rental_days INTEGER DEFAULT 0,
            checkout_date TEXT DEFAULT '',
            expected_return TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            updated_at TEXT DEFAULT ''
        )
        """
    )
    existing_cols = {row[1] for row in c.execute("PRAGMA table_info(vehicles)").fetchall()}
    migrations = {
        "trim": "TEXT DEFAULT ''",
        "color": "TEXT DEFAULT ''",
        "plate": "TEXT DEFAULT ''",
        "mileage": "INTEGER DEFAULT 0",
        "status": "TEXT DEFAULT 'Available'",
        "daily_rate": "REAL DEFAULT 0.0",
        "renter_name": "TEXT DEFAULT ''",
        "rental_days": "INTEGER DEFAULT 0",
        "checkout_date": "TEXT DEFAULT ''",
        "expected_return": "TEXT DEFAULT ''",
        "notes": "TEXT DEFAULT ''",
        "updated_at": "TEXT DEFAULT ''",
    }
    for col, col_def in migrations.items():
        if col not in existing_cols:
            c.execute(f"ALTER TABLE vehicles ADD COLUMN {col} {col_def}")
    conn.commit()
    conn.close()

def upsert_vehicle(
    vin, year, make, model, trim, color, plate, mileage, status,
    daily_rate, renter_name, rental_days, checkout_date, expected_return, notes
):
    conn = get_conn()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    if status != "Rented":
        renter_name = ""
        rental_days = 0
        checkout_date = ""
        expected_return = ""
    conn.execute(
        """
        INSERT INTO vehicles (
            vin, year, make, model, trim, color, plate, mileage, status,
            daily_rate, renter_name, rental_days, checkout_date, expected_return, notes, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(vin) DO UPDATE SET
            year=excluded.year, make=excluded.make, model=excluded.model, trim=excluded.trim,
            color=excluded.color, plate=excluded.plate, mileage=excluded.mileage, status=excluded.status,
            daily_rate=excluded.daily_rate, renter_name=excluded.renter_name, rental_days=excluded.rental_days,
            checkout_date=excluded.checkout_date, expected_return=excluded.expected_return,
            notes=excluded.notes, updated_at=excluded.updated_at
        """,
        (
            vin.strip().upper(), str(year).strip(), make.strip(), model.strip(),
            trim.strip(), color.strip(), plate.strip().upper(), int(mileage or 0),
            status, float(daily_rate or 0.0), renter_name.strip(), int(rental_days or 0),
            str(checkout_date).strip(), str(expected_return).strip(), notes.strip(), now,
        ),
    )
    conn.commit()
    conn.close()

def delete_vehicle(vin: str):
    conn = get_conn()
    conn.execute("DELETE FROM vehicles WHERE vin = ?", (vin.strip().upper(),))
    conn.commit()
    conn.close()

def load_fleet_df() -> pd.DataFrame:
    conn = get_conn()
    df = pd.read_sql_query(
        """
        SELECT vin AS VIN, year AS Year, make AS Make, model AS Model, trim AS Trim,
               color AS Color, plate AS Plate, mileage AS Mileage, status AS Status,
               daily_rate AS Daily_Rate, renter_name AS Renter, rental_days AS Days,
               checkout_date AS Checkout_Date, expected_return AS Expected_Return,
               notes AS Notes, updated_at AS Last_Updated
        FROM vehicles
        ORDER BY updated_at DESC, rowid DESC
        """,
        conn,
    )
    conn.close()
    return df

def extract_vin_from_image(pil_img):
    api_key = os.environ.get("GEMINI_API_KEY", "")
    try:
        if not api_key and "GEMINI_API_KEY" in st.secrets:
            api_key = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        pass
    if not api_key:
        raise Exception("Missing GEMINI_API_KEY in environment or Streamlit Secrets.")
    client = genai.Client(api_key=api_key)
    models = [
        m.name.replace("models/", "")
        for m in client.models.list()
        if "gemini" in m.name.lower()
        and not any(x in m.name.lower() for x in ["audio", "tts", "embedding", "vision-001", "aqa", "imagen", "veo"])
    ]
    models.sort(key=lambda x: (0 if "flash" in x else (1 if "lite" in x else 2), x))
    img_rgb = pil_img.copy().convert("RGB")
    img_rgb.thumbnail((1100, 1100))
    prompt = (
        "Extract the 17-character Vehicle Identification Number (VIN) from this photo "
        "(windshield sticker, door jamb label, or barcode text). Also decode its standard year, make, and model if recognizable. "
        'Return ONLY valid JSON with keys: {"vin": "", "year": "", "make": "", "model": "", "trim": ""}.'
    )
    resp = client.models.generate_content(model=models[0], contents=[img_rgb, prompt])
    raw = resp.text.strip()
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if m:
        return json.loads(m.group(0))
    return {"vin": "", "year": "", "make": "", "model": "", "trim": ""}
def build_receipt_html(row, agency_name="ABOSI CAR RENTALS") -> str:
    days = int(row["Days"] or 1)
    rate = float(row["Daily_Rate"] or 0.0)
    total = days * rate
    receipt_no = f"REC-{datetime.datetime.now().strftime('%y%m%d')}-{str(row['VIN'])[-6:]}"
    lines = [
        "<!DOCTYPE html><html><head><meta charset='UTF-8'><title>Rental Receipt</title>",
        "<style>",
        "body{font-family:-apple-system,BlinkMacSystemFont,sans-serif;color:#0f172a;margin:0;padding:24px;background:#f8fafc}",
        ".receipt{max-width:620px;margin:auto;background:#fff;border:1px solid #cbd5e1;border-radius:10px;padding:28px 32px}",
        ".hdr{display:flex;justify-content:space-between;align-items:center;border-bottom:2px solid #0f172a;padding-bottom:12px;margin-bottom:18px}",
        ".badge{background:#dcfce7;color:#166534;padding:4px 10px;border-radius:999px;font-size:0.78rem;font-weight:700}",
        "table{width:100%;border-collapse:collapse;margin:14px 0}",
        "th,td{text-align:left;padding:9px 6px;border-bottom:1px solid #e2e8f0;font-size:0.92rem}",
        "th{color:#475569;width:42%}",
        ".total-box{background:#f1f5f9;padding:14px 16px;border-radius:8px;display:flex;justify-content:space-between;font-size:1.1rem;font-weight:800;margin-top:14px}",
        ".sig{margin-top:28px;display:flex;justify-content:space-between;gap:24px;font-size:0.82rem;color:#475569}",
        ".sig div{flex:1;border-top:1px solid #94a3b8;padding-top:6px}",
        ".print-bar{text-align:right;max-width:620px;margin:0 auto 12px auto}",
        ".print-btn{background:#0284c7;color:#fff;border:none;padding:8px 16px;border-radius:6px;font-weight:700;cursor:pointer}",
        "@media print{body{background:#fff;padding:0}.print-bar{display:none}.receipt{border:none}}",
        "</style></head><body>",
        "<div class='print-bar'><button class='print-btn' onclick='window.print()'>Print / Save PDF Receipt</button></div>",
        f"<div class='receipt'><div class='hdr'><div><h2 style='margin:0'>{agency_name}</h2>",
        "<div style='font-size:0.82rem;color:#64748b'>Official Vehicle Rental Agreement & Receipt</div></div>",
        "<span class='badge'>ACTIVE RENTAL</span></div><table>",
        f"<tr><th>Receipt Number</th><td><strong>{receipt_no}</strong></td></tr>",
        f"<tr><th>Renter Full Name</th><td><strong>{row['Renter'] or 'Walk-In Customer'}</strong></td></tr>",
        f"<tr><th>Vehicle</th><td>{row['Year']} {row['Make']} {row['Model']} {row['Trim']} ({row['Color'] or 'Standard'})</td></tr>",
        f"<tr><th>VIN / License Plate</th><td>{row['VIN']} | Plate: <strong>{row['Plate'] or 'N/A'}</strong></td></tr>",
        f"<tr><th>Odometer at Check-Out</th><td>{int(row['Mileage'] or 0):,} miles</td></tr>",
        f"<tr><th>Check-Out Date</th><td>{row['Checkout_Date'] or datetime.date.today()}</td></tr>",
        f"<tr><th>Rental Duration</th><td><strong>{days} Day(s)</strong></td></tr>",
        f"<tr><th>Expected Return Date</th><td><strong>{row['Expected_Return'] or 'TBD'}</strong></td></tr>",
        f"<tr><th>Daily Rate</th><td>${rate:,.2f} / day</td></tr></table>",
        f"<div class='total-box'><span>TOTAL ESTIMATED RENTAL DUE</span><span>${total:,.2f}</span></div>",
        f"<p style='font-size:0.8rem;color:#64748b;margin-top:14px'>Notes: {row['Notes'] or 'Vehicle inspected at check-out.'}</p>",
        "<div class='sig'><div>Renter Signature & Date</div><div>Fleet Agent Signature & Date</div></div>",
        "</div></body></html>",
    ]
    return "".join(lines)

init_db()
df = load_fleet_df()

st.title("🚗 ABOSI CAR RENTALS • Fleet Command & Analytics")
st.caption("Persistent SQLite Database (`fleet_inventory.db`) • Visual Fleet Telemetry & Printable Rental Receipts")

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
            .properties(height=250)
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
            .properties(height=250)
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
            .properties(height=250)
        )
        st.altair_chart(rev_chart, use_container_width=True)

st.divider()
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
        st.download_button("⬇️ Export Fleet CSV", data=df.to_csv(index=False).encode("utf-8"), file_name=f"fleet_inventory_{datetime.date.today()}.csv", mime="text/csv", use_container_width=True)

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
st.divider()
tab_checkout, tab_receipt, tab_add = st.tabs([
    "🔑 Rental Check-Out / Return & Updates",
    "🧾 Printable Rental Receipt",
    "➕ Scan / Add New Vehicle",
])

with tab_checkout:
    if df.empty:
        st.info("No vehicles in database yet. Add your first vehicle in the 'Scan / Add New Vehicle' tab!")
    else:
        options = {
            f"{row['VIN']} — {row['Year']} {row['Make']} {row['Model']} ({row['Plate'] or 'No Plate'}) [{row['Status']}]": row
            for _, row in df.iterrows()
        }
        chosen_label = st.selectbox("Select Vehicle", list(options.keys()), key="manage_select")
        sel = options[chosen_label]
        with st.form("quick_update_form"):
            u1, u2, u3, u4 = st.columns(4)
            new_status = u1.selectbox(
                "Status",
                ["Available", "Rented", "Maintenance"],
                index=["Available", "Rented", "Maintenance"].index(sel["Status"]) if sel["Status"] in ["Available", "Rented", "Maintenance"] else 0,
            )
            new_renter = u2.text_input("Renter Full Name", value=sel["Renter"] or "")
            new_days = u3.number_input("Rental Duration (Days)", min_value=1, max_value=365, value=max(1, int(sel["Days"] or 3)))
            new_checkout = u4.date_input("Check-Out Date", value=datetime.date.today())

            m1, m2, m3 = st.columns(3)
            new_mileage = m1.number_input("Odometer Mileage", min_value=0, step=50, value=int(sel["Mileage"] or 0))
            new_rate = m2.number_input("Daily Rate ($)", min_value=0.0, step=5.0, value=float(sel["Daily_Rate"] or 55.0))
            new_plate = m3.text_input("License Plate", value=sel["Plate"] or "")
            new_notes = st.text_input("Inspection / Rental Notes", value=sel["Notes"] or "")

            calc_return = new_checkout + datetime.timedelta(days=int(new_days))
            st.caption(f"If Rented: Expected Return = **{calc_return.strftime('%Y-%m-%d')}** | Estimated Total = **${new_days * new_rate:,.2f}**")

            b1, b2 = st.columns([3, 1])
            save_upd = b1.form_submit_button("✅ Save Rental / Status Update", type="primary", use_container_width=True)
            del_upd = b2.form_submit_button("🗑️ Delete Vehicle", use_container_width=True)

            if save_upd:
                exp_ret_str = calc_return.strftime("%Y-%m-%d") if new_status == "Rented" else ""
                chk_str = new_checkout.strftime("%Y-%m-%d") if new_status == "Rented" else ""
                upsert_vehicle(
                    sel["VIN"], sel["Year"], sel["Make"], sel["Model"], sel["Trim"] or "",
                    sel["Color"] or "", new_plate, new_mileage, new_status, new_rate,
                    new_renter, new_days, chk_str, exp_ret_str, new_notes
                )
                st.success(f"Updated {sel['Year']} {sel['Make']} {sel['Model']} ({new_status})!")
                st.rerun()
            if del_upd:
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
            rec_choice = st.selectbox("Select Rented Vehicle for Receipt", list(rec_options.keys()))
        with r_col2:
            agency_name = st.text_input("Rental Company Header", value="ABOSI CAR RENTALS")

        chosen_row = rec_options[rec_choice]
        receipt_html = build_receipt_html(chosen_row, agency_name=agency_name.strip() or "ABOSI CAR RENTALS")
        st.download_button(
            "⬇️ Download Printable Receipt (.HTML)",
            data=receipt_html.encode("utf-8"),
            file_name=f"ABOSI_Receipt_{chosen_row['VIN'][-6:]}_{datetime.date.today()}.html",
            mime="text/html",
        )
        components.html(receipt_html, height=620, scrolling=True)

with tab_add:
    for k in ["vin_in", "year_in", "make_in", "model_in", "trim_in"]:
        if k not in st.session_state:
            st.session_state[k] = ""

    scan_col, form_col = st.columns([1, 1.4])
    with scan_col:
        st.markdown("#### AI VIN Scanner (Single or Batch)")
        auto_save_scan = st.checkbox("⚡ Auto-Save to Database Immediately on Scan", value=True, help="Automatically saves each scanned vehicle into fleet_inventory.db right after Gemini decodes the VIN.")
        uploaded_files = st.file_uploader("Upload VIN Sticker / Door Jamb Photo(s)", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True)
        if uploaded_files and st.button("🔍 Scan & Decode VIN(s) with Gemini AI", type="primary", use_container_width=True):
            saved_count = 0
            for up_file in uploaded_files:
                try:
                    with st.spinner(f"Scanning {up_file.name}..."):
                        extracted = extract_vin_from_image(Image.open(up_file))
                        v_vin = str(extracted.get("vin", "")).strip().upper()
                        v_year = str(extracted.get("year", "")).strip()
                        v_make = str(extracted.get("make", "")).strip()
                        v_model = str(extracted.get("model", "")).strip()
                        v_trim = str(extracted.get("trim", "")).strip()

                        st.session_state["vin_in"] = v_vin
                        st.session_state["year_in"] = v_year
                        st.session_state["make_in"] = v_make
                        st.session_state["model_in"] = v_model
                        st.session_state["trim_in"] = v_trim

                        if auto_save_scan and len(v_vin) >= 5:
                            upsert_vehicle(
                                v_vin, v_year, v_make or "Unknown", v_model or "Unknown", v_trim,
                                "", "", 0, "Available", 55.0, "", 0, "", "", f"Scanned from {up_file.name}"
                            )
                            saved_count += 1
                            st.success(f"✅ Scanned & Saved: {v_year} {v_make} {v_model} ({v_vin})")
                        elif len(v_vin) >= 5:
                            st.info(f"Decoded {v_vin} — review details on the right and click Save.")
                        else:
                            st.warning(f"Could not read a valid VIN from {up_file.name}. Try a clearer photo or enter manually.")
                except Exception as ex:
                    st.error(f"Scan failed for {up_file.name}: {ex}")
            if saved_count > 0:
                st.toast(f"Saved {saved_count} vehicle(s) to database!")
                st.rerun()

    with form_col:
        st.markdown("#### Vehicle Record Details (Manual Edit or Save)")
        with st.form("vehicle_form", clear_on_submit=False):
            r1a, r1b, r1c = st.columns([2, 1, 1.2])
            vin_in = r1a.text_input("VIN (17 Characters)*", key="vin_in")
            year_in = r1b.text_input("Year", key="year_in")
            plate_in = r1c.text_input("License Plate", placeholder="ABC-1234")

            r2a, r2b, r2c, r2d = st.columns(4)
            make_in = r2a.text_input("Make*", key="make_in")
            model_in = r2b.text_input("Model*", key="model_in")
            trim_in = r2c.text_input("Trim", key="trim_in")
            color_in = r2d.text_input("Color")

            r3a, r3b, r3c = st.columns(3)
            mileage_in = r3a.number_input("Mileage", min_value=0, step=100, value=0)
            status_in = r3b.selectbox("Initial Status", ["Available", "Rented", "Maintenance"])
            rate_in = r3c.number_input("Daily Rate ($)", min_value=0.0, step=5.0, value=55.0)

            r4a, r4b, r4c = st.columns(3)
            renter_in = r4a.text_input("Renter Name (if Rented)")
            days_in = r4b.number_input("Duration (Days)", min_value=1, max_value=365, value=3)
            chk_in = r4c.date_input("Check-Out Date", value=datetime.date.today())

            notes_in = st.text_input("Notes (tires, oil service due, damage notes, etc.)")
            submitted = st.form_submit_button("💾 Save / Update Vehicle in Database", type="primary", use_container_width=True)
            if submitted:
                if len(vin_in.strip()) < 5 or not make_in.strip() or not model_in.strip():
                    st.error("Please provide at least a valid VIN, Make, and Model.")
                else:
                    exp_ret = (chk_in + datetime.timedelta(days=int(days_in))).strftime("%Y-%m-%d") if status_in == "Rented" else ""
                    chk_str = chk_in.strftime("%Y-%m-%d") if status_in == "Rented" else ""
                    upsert_vehicle(
                        vin_in, year_in, make_in, model_in, trim_in, color_in,
                        plate_in, mileage_in, status_in, rate_in, renter_in, days_in, chk_str, exp_ret, notes_in
                    )
                    st.success(f"Saved {year_in} {make_in} {model_in} ({vin_in.strip().upper()}) to database!")
                    st.rerun()
