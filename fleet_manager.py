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
                val = str(st.secrets.get(key, "")).strip()
        except Exception:
            pass
    return val

DATABASE_URL = get_secret("DATABASE_URL")
USE_POSTGRES = bool(DATABASE_URL and psycopg2 is not None)

def get_conn():
    if USE_POSTGRES:
        return psycopg2.connect(DATABASE_URL, sslmode="require")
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
    if not USE_POSTGRES:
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
    c = conn.cursor()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    if status != "Rented":
        renter_name = ""
        rental_days = 0
        checkout_date = ""
        expected_return = ""

    params = (
        vin.strip().upper(), str(year).strip(), make.strip(), model.strip(),
        trim.strip(), color.strip(), plate.strip().upper(), int(mileage or 0),
        status, float(daily_rate or 0.0), renter_name.strip(), int(rental_days or 0),
        str(checkout_date).strip(), str(expected_return).strip(), notes.strip(), now,
    )

    if USE_POSTGRES:
        c.execute(
            """
            INSERT INTO vehicles (
                vin, year, make, model, trim, color, plate, mileage, status,
                daily_rate, renter_name, rental_days, checkout_date, expected_return, notes, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT(vin) DO UPDATE SET
                year=EXCLUDED.year, make=EXCLUDED.make, model=EXCLUDED.model, trim=EXCLUDED.trim,
                color=EXCLUDED.color, plate=EXCLUDED.plate, mileage=EXCLUDED.mileage, status=EXCLUDED.status,
                daily_rate=EXCLUDED.daily_rate, renter_name=EXCLUDED.renter_name, rental_days=EXCLUDED.rental_days,
                checkout_date=EXCLUDED.checkout_date, expected_return=EXCLUDED.expected_return,
                notes=EXCLUDED.notes, updated_at=EXCLUDED.updated_at
            """,
            params,
        )
    else:
        c.execute(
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
            params,
        )
    conn.commit()
    conn.close()

def delete_vehicle(vin: str):
    conn = get_conn()
    c = conn.cursor()
    if USE_POSTGRES:
        c.execute("DELETE FROM vehicles WHERE vin = %s", (vin.strip().upper(),))
    else:
        c.execute("DELETE FROM vehicles WHERE vin = ?", (vin.strip().upper(),))
    conn.commit()
    conn.close()

def load_fleet_df() -> pd.DataFrame:
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        """
        SELECT vin, year, make, model, trim, color, plate, mileage, status,
               daily_rate, renter_name, rental_days, checkout_date, expected_return,
               notes, updated_at
        FROM vehicles
        ORDER BY updated_at DESC
        """
    )
    rows = c.fetchall()
    conn.close()
    cols = [
        "VIN", "Year", "Make", "Model", "Trim", "Color", "Plate", "Mileage",
        "Status", "Daily_Rate", "Renter", "Days", "Checkout_Date",
        "Expected_Return", "Notes", "Last_Updated"
    ]
    return pd.DataFrame(rows, columns=cols)

def extract_vin_from_image(pil_img):
    api_key = get_secret("GEMINI_API_KEY")
    if not api_key:
        raise Exception("Missing GEMINI_API_KEY in environment or Streamlit Secrets.")
    client = genai.Client(api_key=api_key)
    img_rgb = pil_img.copy().convert("RGB")
    img_rgb.thumbnail((1100, 1100))
    prompt = (
        "Extract the 17-character Vehicle Identification Number (VIN) from this photo "
        "(windshield sticker, door jamb label, or barcode text). Also decode its standard year, make, and model if recognizable. "
        'Return ONLY valid JSON with keys: {"vin": "", "year": "", "make": "", "model": "", "trim": ""}.'
    )
    last_err = None
    for model_name in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]:
        try:
            resp = client.models.generate_content(model=model_name, contents=[img_rgb, prompt])
            raw = resp.text.strip()
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if m:
                return json.loads(m.group(0))
            return {"vin": "", "year": "", "make": "", "model": "", "trim": ""}
        except Exception as ex:
            last_err = ex
            continue
    raise Exception(f"Gemini vision call failed: {last_err}")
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
                val = str(st.secrets.get(key, "")).strip()
        except Exception:
            pass
    return val

DATABASE_URL = get_secret("DATABASE_URL")
USE_POSTGRES = bool(DATABASE_URL and psycopg2 is not None)

def get_conn():
    if USE_POSTGRES:
        return psycopg2.connect(DATABASE_URL, sslmode="require")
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
    if not USE_POSTGRES:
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
    c = conn.cursor()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    if status != "Rented":
        renter_name = ""
        rental_days = 0
        checkout_date = ""
        expected_return = ""

    params = (
        vin.strip().upper(), str(year).strip(), make.strip(), model.strip(),
        trim.strip(), color.strip(), plate.strip().upper(), int(mileage or 0),
        status, float(daily_rate or 0.0), renter_name.strip(), int(rental_days or 0),
        str(checkout_date).strip(), str(expected_return).strip(), notes.strip(), now,
    )

    if USE_POSTGRES:
        c.execute(
            """
            INSERT INTO vehicles (
                vin, year, make, model, trim, color, plate, mileage, status,
                daily_rate, renter_name, rental_days, checkout_date, expected_return, notes, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT(vin) DO UPDATE SET
                year=EXCLUDED.year, make=EXCLUDED.make, model=EXCLUDED.model, trim=EXCLUDED.trim,
                color=EXCLUDED.color, plate=EXCLUDED.plate, mileage=EXCLUDED.mileage, status=EXCLUDED.status,
                daily_rate=EXCLUDED.daily_rate, renter_name=EXCLUDED.renter_name, rental_days=EXCLUDED.rental_days,
                checkout_date=EXCLUDED.checkout_date, expected_return=EXCLUDED.expected_return,
                notes=EXCLUDED.notes, updated_at=EXCLUDED.updated_at
            """,
            params,
        )
    else:
        c.execute(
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
            params,
        )
    conn.commit()
    conn.close()

def delete_vehicle(vin: str):
    conn = get_conn()
    c = conn.cursor()
    if USE_POSTGRES:
        c.execute("DELETE FROM vehicles WHERE vin = %s", (vin.strip().upper(),))
    else:
        c.execute("DELETE FROM vehicles WHERE vin = ?", (vin.strip().upper(),))
    conn.commit()
    conn.close()

def load_fleet_df() -> pd.DataFrame:
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        """
        SELECT vin, year, make, model, trim, color, plate, mileage, status,
               daily_rate, renter_name, rental_days, checkout_date, expected_return,
               notes, updated_at
        FROM vehicles
        ORDER BY updated_at DESC
        """
    )
    rows = c.fetchall()
    conn.close()
    cols = [
        "VIN", "Year", "Make", "Model", "Trim", "Color", "Plate", "Mileage",
        "Status", "Daily_Rate", "Renter", "Days", "Checkout_Date",
        "Expected_Return", "Notes", "Last_Updated"
    ]
    return pd.DataFrame(rows, columns=cols)

def extract_vin_from_image(pil_img):
    api_key = get_secret("GEMINI_API_KEY")
    if not api_key:
        raise Exception("Missing GEMINI_API_KEY in environment or Streamlit Secrets.")
    client = genai.Client(api_key=api_key)
    img_rgb = pil_img.copy().convert("RGB")
    img_rgb.thumbnail((1100, 1100))
    prompt = (
        "Extract the 17-character Vehicle Identification Number (VIN) from this photo "
        "(windshield sticker, door jamb label, or barcode text). Also decode its standard year, make, and model if recognizable. "
        'Return ONLY valid JSON with keys: {"vin": "", "year": "", "make": "", "model": "", "trim": ""}.'
    )
    last_err = None
    for model_name in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]:
        try:
            resp = client.models.generate_content(model=model_name, contents=[img_rgb, prompt])
            raw = resp.text.strip()
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if m:
                return json.loads(m.group(0))
            return {"vin": "", "year": "", "make": "", "model": "", "trim": ""}
        except Exception as ex:
            last_err = ex
            continue
    raise Exception(f"Gemini vision call failed: {last_err}")
df = load_fleet_df()

st.divider()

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
