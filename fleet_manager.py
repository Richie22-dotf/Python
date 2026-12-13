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
        try:
            return psycopg2.connect(DATABASE_URL, sslmode="require", connect_timeout=8)
        except Exception as ex:
            PG_CONN_ERR = str(ex).strip()
            USE_POSTGRES = False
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

def decode_vin_nhtsa(vin: str) -> dict:
    clean_vin = re.sub(r"[^A-HJ-NPR-Z0-9]", "", vin.upper())
    if len(clean_vin) != 17:
        return {}
    try:
        url = f"https://dot.gov{clean_vin}?format=json"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            res = (data.get("Results") or [{}])[0]
            return {
                "vin": clean_vin,
                "year": str(res.get("ModelYear") or "").strip(),
                "make": str(res.get("Make") or "").strip().title(),
                "model": str(res.get("Model") or "").strip(),
                "trim": str(res.get("Trim") or "").strip(),
            }
    except Exception:
        return {"vin": clean_vin}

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

    candidate_models = []
    try:
        for m in client.models.list():
            name = getattr(m, "name", "")
            methods = getattr(m, "supported_generation_methods", []) or []
            if "gemini" in name.lower() and (not methods or "generateContent" in methods):
                if not any(x in name.lower() for x in ["embedding", "aqa", "imagen", "veo", "tts", "audio", "robotics", "computer-use"]):
                    candidate_models.append(name.replace("models/", ""))
    except Exception:
        pass

    priority = ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite-lite", "gemini-2.0-flash", "gemini-flash-latest"]
    ordered = [m for m in priority if m in candidate_models] + [m for m in candidate_models if m not in priority]
    if not ordered:
        ordered = ["gemini-3.5-flash-lite", "gemini-2.0-flash", "gemini-flash-latest"]

    last_err = None
    for model_name in ordered[:5]:
        try:
            resp = client.models.generate_content(model=model_name, contents=[img_rgb, prompt])
            raw = resp.text.strip()
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            parsed = json.loads(m.group(0)) if m else {}
            vin_val = re.sub(r"[^A-HJ-NPR-Z0-9]", "", str(parsed.get("vin", "")).upper())
            if len(vin_val) == 17:
                nhtsa = decode_vin_nhtsa(vin_val)
                return {
                    "vin": vin_val,
                    "year": parsed.get("year") or nhtsa.get("year", ""),
                    "make": parsed.get("make") or nhtsa.get("make", ""),
                    "model": parsed.get("model") or nhtsa.get("model", ""),
                    "trim": parsed.get("trim") or nhtsa.get("trim", ""),
                }
            return parsed
        except Exception as ex:
            last_err = f"[{model_name}] {ex}"
            continue
    raise Exception(f"All Gemini vision models failed. Last error: {last_err}")

def build_receipt_html(row, agency_name="ABOSI CAR RENTALS") -> str:
    days = int(row["Days"] or 1)
    rate = float(row["Daily_Rate"] or 0.0)
    total = days * rate
    receipt_no = f"REC-{datetime.datetime.now().strftime('%y%m%d')}-{str(row['VIN'])[-6:]}"
    lines = [
        "<!DOCTYPE html><html><head><meta charset='UTF-8'><title>ABOSI CAR RENTALS Receipt</title>",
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
        "<div class='sig'><div>Renter Signature & Date</div><div>ABOSI CAR RENTALS Agent Signature & Date</div></div>",
        "</div></body></html>",
    ]
    return "".join(lines)

init_db()

st.title("🚗 ABOSI CAR RENTALS • Fleet Command & Analytics")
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

df = load_fleet_df()

tab_add, tab_checkout, tab_receipt = st.tabs([
    "➕ Scan / Add Vehicle (iPhone Ready)",
    "🔑 Rental Check-Out / Return & Updates",
    "🧾 Printable Rental Receipt",
])

with tab_add:
    for k in ["prefill_vin", "prefill_year", "prefill_make", "prefill_model", "prefill_trim"]:
        if k not in st.session_state:
            st.session_state[k] = ""

    if st.session_state.get("last_save_msg"):
        st.success(st.session_state.pop("last_save_msg"))

    scan_col, form_col = st.columns([1, 1.35])
    with scan_col:
        st.markdown("#### 1. Scan VIN Photo (iPhone Camera or Upload)")
        auto_save_scan = st.checkbox("⚡ Auto-Save Immediately on Scan", value=True, key="auto_save_chk")
        cam_photo = st.camera_input("📸 Snap VIN Sticker with Camera", key="vin_cam")
        uploaded_files = st.file_uploader(
            "Or Upload VIN Photo(s) (HEIC / JPG / PNG)",
            type=["jpg", "jpeg", "png", "webp", "heic", "heif"],
            accept_multiple_files=True,
            key="vin_uploader",
        )

        if st.button("🔍 Scan & Decode VIN(s) Now", type="primary", use_container_width=True, key="btn_run_scan"):
            images_to_scan = []
            if cam_photo is not None:
                images_to_scan.append(("Camera_Snap.jpg", cam_photo))
            if uploaded_files:
                for f in uploaded_files:
                    images_to_scan.append((f.name, f))

            if not images_to_scan:
                st.warning("⚠️ Please snap a photo or upload an image first, then click Scan.")
            else:
                saved_msgs = []
                for fname, img_file in images_to_scan:
                    try:
                        with st.spinner(f"Reading VIN from {fname}..."):
                            img_file.seek(0)
                            extracted = extract_vin_from_image(Image.open(img_file))
                            v_vin = re.sub(r"[^A-HJ-NPR-Z0-9]", "", str(extracted.get("vin", "")).upper())
                            v_year = str(extracted.get("year", "")).strip()
                            v_make = str(extracted.get("make", "")).strip()
                            v_model = str(extracted.get("model", "")).strip()
                            v_trim = str(extracted.get("trim", "")).strip()

                            st.session_state["prefill_vin"] = v_vin
                            st.session_state["prefill_year"] = v_year
                            st.session_state["prefill_make"] = v_make
                            st.session_state["prefill_model"] = v_model
                            st.session_state["prefill_trim"] = v_trim

                            if auto_save_scan and len(v_vin) >= 5:
                                upsert_vehicle(
                                    v_vin, v_year, v_make or "Unknown", v_model or "Unknown", v_trim,
                                    "", "", 0, "Available", 55.0, "", 0, "", "", f"Scanned from {fname}"
                                )
                                saved_msgs.append(f"{v_year} {v_make} {v_model} ({v_vin})")
                            elif len(v_vin) >= 5:
                                st.info(f"Decoded {v_vin} — review on the right and click Save Vehicle.")
                            else:
                                st.warning(f"Could not read a valid VIN from {fname}. Try closer lighting or enter manually.")
                    except Exception as ex:
                        st.error(f"Scan error on {fname}: {ex}")
                if saved_msgs:
                    st.session_state["last_save_msg"] = f"✅ SAVED TO CLOUD DB: {', '.join(saved_msgs)}"
                    st.rerun()

    with form_col:
        st.markdown("#### 2. Manual Entry or Edit Vehicle")
        with st.form("manual_vehicle_form", clear_on_submit=False):
            r1a, r1b, r1c = st.columns([2, 1, 1.2])
            vin_in = r1a.text_input("VIN (17 Characters)*", value=st.session_state["prefill_vin"])
            year_in = r1b.text_input("Year", value=st.session_state["prefill_year"])
            plate_in = r1c.text_input("License Plate", placeholder="ABC-1234")

            r2a, r2b, r2c, r2d = st.columns(4)
            make_in = r2a.text_input("Make*", value=st.session_state["prefill_make"])
            model_in = r2b.text_input("Model*", value=st.session_state["prefill_model"])
            trim_in = r2c.text_input("Trim", value=st.session_state["prefill_trim"])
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

            b_decode, b_save = st.columns([1, 2])
            decode_clicked = b_decode.form_submit_button("🔎 Lookup VIN (NHTSA)", use_container_width=True)
            save_clicked = b_save.form_submit_button("💾 Save Vehicle to Database", type="primary", use_container_width=True)

            if decode_clicked:
                clean_v = re.sub(r"[^A-HJ-NPR-Z0-9]", "", vin_in.upper())
                if len(clean_v) != 17:
                    st.error("Enter a full 17-character VIN first to look up via NHTSA.")
                else:
                    info = decode_vin_nhtsa(clean_v)
                    st.session_state["prefill_vin"] = clean_v
                    st.session_state["prefill_year"] = info.get("year", "") or year_in
                    st.session_state["prefill_make"] = info.get("make", "") or make_in
                    st.session_state["prefill_model"] = info.get("model", "") or model_in
                    st.session_state["prefill_trim"] = info.get("trim", "") or trim_in
                    st.rerun()

            if save_clicked:
                clean_v = re.sub(r"[^A-HJ-NPR-Z0-9]", "", vin_in.upper())
                if len(clean_v) < 5 or not make_in.strip() or not model_in.strip():
                    st.error("Please enter a valid VIN (at least 5 characters), Make, and Model.")
                else:
                    try:
                        exp_ret = (chk_in + datetime.timedelta(days=int(days_in))).strftime("%Y-%m-%d") if status_in == "Rented" else ""
                        chk_str = chk_in.strftime("%Y-%m-%d") if status_in == "Rented" else ""
                        upsert_vehicle(
                            clean_v, year_in, make_in, model_in, trim_in, color_in,
                            plate_in, mileage_in, status_in, rate_in, renter_in, days_in, chk_str, exp_ret, notes_in
                        )
                        for k in ["prefill_vin", "prefill_year", "prefill_make", "prefill_model", "prefill_trim"]:
                            st.session_state[k] = ""
                        st.session_state["last_save_msg"] = f"✅ SAVED TO CLOUD DB: {year_in} {make_in} {model_in} ({clean_v})"
                        st.rerun()
                    except Exception as ex:
                        st.error(f"Database save error: {ex}")

df = load_fleet_df()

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
