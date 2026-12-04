import streamlit as st
from pillow_heif import register_heif_opener
from PIL import Image
from google import genai
from pydantic import BaseModel
from datetime import datetime, timedelta
import sqlite3, json, os, time

register_heif_opener()
st.set_page_config(page_title="FleetCommand AI - Rental Inventory & VIN Scanner", page_icon="🚗", layout="wide")

st.markdown("""
    <style>
    .stApp { background-color: #0B111A; color: #F1F5F9; }
    h1, h2, h3 { color: #38BDF8 !important; font-family: "Helvetica Neue", sans-serif; }
    .kpi-box { background-color: #131C2B; border: 1px solid #1E293B; border-radius: 10px; padding: 16px; text-align: center; }
    .status-avail { background-color: #064E3B; color: #6EE7B7; border: 1px solid #10B981; padding: 12px 16px; border-radius: 8px; margin: 10px 0; }
    .status-rented { background-color: #451A03; color: #FCD34D; border: 1px solid #F59E0B; padding: 12px 16px; border-radius: 8px; margin: 10px 0; }
    button[data-testid="stBaseButton-primary"], button[data-testid="stBaseButton-secondary"], div.stButton > button {
        background-color: #0284C7 !important; color: #FFFFFF !important; border: 1px solid #38BDF8 !important; font-weight: bold !important; border-radius: 8px !important;
    }
    </style>
""", unsafe_allow_html=True)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fleet_inventory.db")

class VinScanResult(BaseModel):
    vin: str
    year: str
    make: str
    model: str

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS vehicles (vin TEXT PRIMARY KEY, year TEXT, make TEXT, model TEXT, plate TEXT, status TEXT DEFAULT 'Available', renter_name TEXT, rented_date TEXT, duration_days INTEGER DEFAULT 0, due_date TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS rental_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, vin TEXT, renter_name TEXT, rented_date TEXT, duration_days INTEGER, due_date TEXT, returned_date TEXT)")
    c.execute("SELECT COUNT(*) FROM vehicles")
    if c.fetchone()[0] == 0:
        today = datetime.now().strftime("%Y-%m-%d")
        samples = [
            ("1HGCM82633A004352", "2024", "Honda", "Accord", "NC-8492", "Available", "", "", 0, ""),
            ("5YJ3E1EA7NF123456", "2025", "Tesla", "Model 3", "NC-3019", "Rented", "Marcus Vance", today, 4, (datetime.now() + timedelta(days=4)).strftime("%Y-%m-%d")),
            ("1FTFW1E84MFA98765", "2024", "Ford", "F-150 XLT", "NC-7741", "Available", "", "", 0, ""),
            ("2T1BURHE0JC054321", "2023", "Toyota", "Camry SE", "NC-5510", "Rented", "Elena Rostova", today, 6, (datetime.now() + timedelta(days=6)).strftime("%Y-%m-%d")),
        ]
        c.executemany("INSERT INTO vehicles VALUES (?,?,?,?,?,?,?,?,?,?)", samples)
    conn.commit()
    conn.close()

init_db()

def get_all_vehicles():
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute("SELECT vin, year, make, model, plate, status, renter_name, rented_date, duration_days, due_date FROM vehicles ORDER BY status ASC, make ASC").fetchall()
    conn.close()
    return rows

def get_vehicle_by_vin(vin_str):
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute("SELECT vin, year, make, model, plate, status, renter_name, rented_date, duration_days, due_date FROM vehicles WHERE UPPER(vin) = ?", (vin_str.strip().upper(),)).fetchone()
    logs = conn.execute("SELECT renter_name, rented_date, duration_days, due_date, returned_date FROM rental_logs WHERE UPPER(vin) = ? ORDER BY id DESC", (vin_str.strip().upper(),)).fetchall()
    conn.close()
    return row, logs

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
    models = [m.name.replace("models/", "") for m in client.models.list() if "gemini" in m.name.lower() and not any(x in m.name.lower() for x in ["audio", "tts", "embedding", "vision-001", "aqa", "imagen", "veo"])]
    models.sort(key=lambda x: (0 if "flash" in x else (1 if "lite" in x else 2), x))
    img_rgb = pil_img.copy().convert("RGB")
    img_rgb.thumbnail((1100, 1100))
    prompt = "Extract the 17-character Vehicle Identification Number (VIN) from this photo (windshield sticker, door jamb label, or barcode text). Also decode its standard year, make, and model if recognizable."
    for m_name in models:
        try:
            res = client.models.generate_content(model=m_name, contents=[img_rgb, prompt], config={"response_mime_type": "application/json", "response_schema": VinScanResult})
            if res and res.text:
                return json.loads(res.text)
        except Exception:
            continue
    raise Exception("Could not read VIN from image. Try clearer lighting or enter manually.")
st.title("🚗 FleetCommand AI • Rental Inventory & VIN Scanner")
st.caption("LIVE LOT AVAILABILITY • AI WINDSHIELD/DOOR VIN SCANNER • RENTAL DURATION TRACKER")

vehicles = get_all_vehicles()
total_cars = len(vehicles)
avail_cars = sum(1 for v in vehicles if v[5] == "Available")
rented_cars = sum(1 for v in vehicles if v[5] == "Rented")
util_pct = int((rented_cars / total_cars) * 100) if total_cars else 0

k1, k2, k3, k4 = st.columns(4)
k1.markdown(f"<div class='kpi-box'><div style='color:#94A3B8;font-size:13px;'>TOTAL FLEET</div><div style='font-size:28px;font-weight:bold;color:#38BDF8;'>{total_cars}</div></div>", unsafe_allow_html=True)
k2.markdown(f"<div class='kpi-box'><div style='color:#94A3B8;font-size:13px;'>AVAILABLE NOW</div><div style='font-size:28px;font-weight:bold;color:#10B981;'>{avail_cars}</div></div>", unsafe_allow_html=True)
k3.markdown(f"<div class='kpi-box'><div style='color:#94A3B8;font-size:13px;'>CURRENTLY RENTED</div><div style='font-size:28px;font-weight:bold;color:#F59E0B;'>{rented_cars}</div></div>", unsafe_allow_html=True)
k4.markdown(f"<div class='kpi-box'><div style='color:#94A3B8;font-size:13px;'>FLEET UTILIZATION</div><div style='font-size:28px;font-weight:bold;color:#E2E8F0;'>{util_pct}%</div></div>", unsafe_allow_html=True)

st.write("")
tab_scan, tab_fleet, tab_add = st.tabs(["📷 Scan / Lookup VIN", "📋 Live Fleet Inventory", "➕ Add Vehicle to Fleet"])

with tab_scan:
    col_cam, col_res = st.columns([1, 1.2])
    with col_cam:
        st.subheader("1. Scan VIN Sticker or Enter Manually")
        mode = st.radio("Input Method:", ["Upload VIN Photo", "Take Camera Photo", "Type / Paste VIN"], horizontal=True)
        if mode == "Upload VIN Photo":
            up = st.file_uploader("Upload windshield or door-jamb VIN photo", type=["jpg", "jpeg", "png", "heic", "webp"])
            if up and st.button("🔍 Scan VIN from Photo", use_container_width=True):
                with st.spinner("Reading 17-character VIN with Gemini Vision..."):
                    try:
                        res = extract_vin_from_image(Image.open(up))
                        st.session_state["active_vin"] = res.get("vin", "").upper()
                        st.session_state["decoded_info"] = res
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))
        elif mode == "Take Camera Photo":
            cam = st.camera_input("Point camera at VIN barcode/sticker")
            if cam and st.button("🔍 Scan Camera VIN", use_container_width=True):
                with st.spinner("Reading 17-character VIN..."):
                    try:
                        res = extract_vin_from_image(Image.open(cam))
                        st.session_state["active_vin"] = res.get("vin", "").upper()
                        st.session_state["decoded_info"] = res
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))

        vin_query = st.text_input("Active 17-Character VIN:", value=st.session_state.get("active_vin", "5YJ3E1EA7NF123456")).strip().upper()
        if vin_query != st.session_state.get("active_vin"):
            st.session_state["active_vin"] = vin_query

    with col_res:
        st.subheader("2. Vehicle Status & Rental Timeline")
        if vin_query:
            veh, logs = get_vehicle_by_vin(vin_query)
            if veh:
                v_vin, v_yr, v_mk, v_md, v_pl, v_st, v_renter, v_rdate, v_dur, v_due = veh
                st.markdown(f"### {v_yr} {v_mk} {v_md} • Plate: `{v_pl}`")
                st.caption(f"VIN: `{v_vin}`")
                if v_st == "Rented":
                    st.markdown(f"<div class='status-rented'><strong>🚨 CURRENTLY RENTED</strong><br><strong>Rented To:</strong> {v_renter}<br><strong>Rented On:</strong> {v_rdate}<br><strong>Rental Duration:</strong> {v_dur} Day(s) (Due back: <strong>{v_due}</strong>)</div>", unsafe_allow_html=True)
                    if st.button("✅ Check Vehicle In (Mark Returned)", use_container_width=True):
                        conn = sqlite3.connect(DB_PATH)
                        conn.execute("INSERT INTO rental_logs (vin, renter_name, rented_date, duration_days, due_date, returned_date) VALUES (?,?,?,?,?,?)", (v_vin, v_renter, v_rdate, v_dur, v_due, datetime.now().strftime("%Y-%m-%d %H:%M")))
                        conn.execute("UPDATE vehicles SET status='Available', renter_name='', rented_date='', duration_days=0, due_date='' WHERE vin=?", (v_vin,))
                        conn.commit()
                        conn.close()
                        st.success("Vehicle checked in and marked Available!")
                        time.sleep(0.5)
                        st.rerun()
                else:
                    st.markdown("<div class='status-avail'><strong>✅ AVAILABLE ON LOT</strong><br>Ready for immediate customer dispatch.</div>", unsafe_allow_html=True)
                    with st.form("checkout_form"):
                        st.markdown("**Check Out This Vehicle**")
                        renter = st.text_input("Customer / Renter Name", placeholder="e.g., Jordan Taylor")
                        c1, c2 = st.columns(2)
                        start_dt = c1.date_input("Rental Start Date", value=datetime.now())
                        days = c2.number_input("Rental Duration (Days)", min_value=1, max_value=90, value=3)
                        if st.form_submit_button("🚗 Confirm Rental Check-Out", use_container_width=True):
                            if not renter.strip():
                                st.warning("Enter the renter's name first.")
                            else:
                                conn = sqlite3.connect(DB_PATH)
                                conn.execute("UPDATE vehicles SET status='Rented', renter_name=?, rented_date=?, duration_days=?, due_date=? WHERE vin=?", (renter.strip(), start_dt.strftime("%Y-%m-%d"), int(days), (start_dt + timedelta(days=int(days))).strftime("%Y-%m-%d"), v_vin))
                                conn.commit()
                                conn.close()
                                st.success(f"Checked out to {renter} for {days} days!")
                                time.sleep(0.5)
                                st.rerun()
                if logs:
                    st.markdown("#### Past Rental History")
                    for lg in logs:
                        st.caption(f"• **{lg[0]}** — Rented `{lg[1]}` for **{lg[2]} days** (Returned: `{lg[4]}`)")
            else:
                st.warning(f"VIN `{vin_query}` is not in your fleet database yet. Switch to the **Add Vehicle to Fleet** tab to register it.")

with tab_fleet:
    st.subheader("All Fleet Vehicles")
    filter_st = st.selectbox("Filter by Status:", ["All Vehicles", "Available Only", "Rented Only"])
    for v in vehicles:
        v_vin, v_yr, v_mk, v_md, v_pl, v_st, v_renter, v_rdate, v_dur, v_due = v
        if (filter_st == "Available Only" and v_st != "Available") or (filter_st == "Rented Only" and v_st != "Rented"):
            continue
        badge = "🟢 AVAILABLE" if v_st == "Available" else f"🟠 RENTED ({v_dur}d • Due {v_due})"
        with st.expander(f"{badge} — {v_yr} {v_mk} {v_md} | Plate: {v_pl} | VIN: {v_vin}"):
            st.write(f"**VIN:** `{v_vin}`  |  **Plate:** `{v_pl}`  |  **Status:** `{v_st}`")
            if v_st == "Rented":
                st.write(f"**Renter:** {v_renter}  |  **Rented Date:** {v_rdate}  |  **Duration:** {v_dur} Days  |  **Due Date:** {v_due}")
            if st.button(f"Inspect / Manage {v_mk} {v_md}", key=f"btn_{v_vin}"):
                st.session_state["active_vin"] = v_vin
                st.info(f"Loaded {v_vin} into the Scan / Lookup VIN tab—click that tab to manage!")

with tab_add:
    st.subheader("Register New Car into Fleet")
    decoded = st.session_state.get("decoded_info", {})
    with st.form("add_car_form"):
        new_vin = st.text_input("17-Character VIN", value=decoded.get("vin", "")).strip().upper()
        c1, c2, c3, c4 = st.columns(4)
        new_yr = c1.text_input("Year", value=decoded.get("year", "2025"))
        new_mk = c2.text_input("Make", value=decoded.get("make", ""))
        new_md = c3.text_input("Model", value=decoded.get("model", ""))
        new_pl = c4.text_input("License Plate", placeholder="NC-1234")
        if st.form_submit_button("➕ Add Vehicle to Inventory", use_container_width=True):
            if len(new_vin) < 5 or not new_mk.strip():
                st.warning("Enter a valid VIN and Vehicle Make.")
            else:
                conn = sqlite3.connect(DB_PATH)
                conn.execute("INSERT OR REPLACE INTO vehicles VALUES (?,?,?,?,?,'Available','', '', 0, '')", (new_vin, new_yr.strip(), new_mk.strip(), new_md.strip(), new_pl.strip().upper()))
                conn.commit()
                conn.close()
                st.success(f"Added {new_yr} {new_mk} {new_md} ({new_vin}) to your fleet!")
                time.sleep(0.5)
                st.rerun()
