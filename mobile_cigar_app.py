import datetime
import json
import os
import re
import sqlite3
import time
import pandas as pd
import streamlit as st
from google import genai
from PIL import Image
from pillow_heif import register_heif_opener
from pydantic import BaseModel

try:
    import psycopg2
except Exception:
    psycopg2 = None

register_heif_opener()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HUMIDOR_DB_PATH = os.path.join(BASE_DIR, "fointein_humidor.db")

st.set_page_config(page_title="Fointein AI Cigar Sommelier", page_icon="🍂", layout="centered")

def get_humidor_secret(key: str) -> str:
    val = ""
    try:
        if key in st.secrets:
            val = str(st.secrets[key]).strip()
    except Exception:
        pass
    if not val:
        local_toml = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
        if os.path.exists(local_toml):
            try:
                import tomllib
                with open(local_toml, "rb") as f:
                    val = str(tomllib.load(f).get(key, "")).strip()
            except Exception:
                pass
    if not val:
        env_v = os.environ.get(key, "").strip()
        if key == "GEMINI_API_KEY" and not env_v.startswith("AIza"):
            env_v = ""
        val = env_v
    return val.strip().strip("'").strip('"')

RAW_H_DB = get_humidor_secret("DATABASE_URL")
m_h_uri = re.search(r"(postgres(?:ql)?://[^\s'\"]+)", RAW_H_DB)
HUMIDOR_PG_URL = m_h_uri.group(1) if m_h_uri else RAW_H_DB
USE_HUMIDOR_PG = bool(HUMIDOR_PG_URL and psycopg2 is not None)

def _ensure_humidor_schema(conn):
    c = conn.cursor()
    c.execute(
        '''
        CREATE TABLE IF NOT EXISTS fointein_humidor (
            cigar_name TEXT PRIMARY KEY,
            brand TEXT,
            origin TEXT,
            wrapper TEXT,
            binder TEXT,
            filler TEXT,
            strength INTEGER DEFAULT 50,
            strength_label TEXT DEFAULT 'Medium',
            notes TEXT DEFAULT '',
            pairing TEXT DEFAULT '',
            qty INTEGER DEFAULT 1,
            rating INTEGER DEFAULT 5,
            personal_notes TEXT DEFAULT '',
            price_range TEXT DEFAULT '',
            updated_at TEXT DEFAULT ''
        )
        '''
    )
    try:
        c.execute("ALTER TABLE fointein_humidor ADD COLUMN price_range TEXT DEFAULT ''")
    except Exception:
        pass
    conn.commit()

def get_humidor_conn():
    global USE_HUMIDOR_PG
    if USE_HUMIDOR_PG:
        try:
            conn = psycopg2.connect(HUMIDOR_PG_URL, sslmode="require", connect_timeout=8)
            _ensure_humidor_schema(conn)
            return conn
        except Exception:
            USE_HUMIDOR_PG = False
    conn = sqlite3.connect(HUMIDOR_DB_PATH, check_same_thread=False)
    _ensure_humidor_schema(conn)
    return conn

STARTER_CIGARS = {
    "INCH Nicaragua No. 60": {"price_range": "$12 – $15 / stick", "brand": "E.P. Carrillo", "origin": "Nicaragua", "wrapper": "Nicaraguan Habano", "binder": "Nicaraguan", "filler": "Nicaraguan", "strength": 85, "strength_label": "Medium-Full to Full", "notes": "Bold black pepper, dark espresso, rich leather, and toasted cedar.", "pairing": "Barrel-Proof Bourbon or Double Espresso", "qty": 2, "rating": 5, "personal_notes": ""},
    "New World by AJ Fernandez": {"price_range": "$10 – $13 / stick", "brand": "AJ Fernandez", "origin": "Nicaragua", "wrapper": "Nicaraguan Oscuro", "binder": "Nicaraguan Jalapa", "filler": "Nicaraguan", "strength": 88, "strength_label": "Full-Bodied", "notes": "Dark cocoa, roasted coffee beans, rich earth, and signature AJ pepper.", "pairing": "Single Malt Scotch or Espresso", "qty": 3, "rating": 5, "personal_notes": ""},
    "Ashton VSG Sorcerer": {"price_range": "$16 – $20 / stick", "brand": "Ashton", "origin": "Dominican Republic", "wrapper": "Ecuadorian Sumatra", "binder": "Dominican", "filler": "Dominican", "strength": 90, "strength_label": "Full-Bodied", "notes": "Rich cedar, espresso, dark chocolate, warm leather, and bold spice.", "pairing": "XO Cognac, Tawny Port, or Neat Bourbon", "qty": 1, "rating": 5, "personal_notes": ""},
    "Drew Estate Undercrown Maduro": {"price_range": "$10 – $13 / stick", "brand": "Drew Estate", "origin": "Nicaragua", "wrapper": "Mexican San Andres Maduro", "binder": "Connecticut Habano", "filler": "Brazilian & Nicaraguan", "strength": 78, "strength_label": "Medium-Full", "notes": "Velvety dark chocolate, sweet espresso, earth, cream, and black pepper.", "pairing": "Porter Beer, Bourbon, or Cappuccino", "qty": 4, "rating": 4, "personal_notes": ""},
    "Ashton Classic Magnum": {"price_range": "$13 – $16 / stick", "brand": "Ashton", "origin": "Dominican Republic", "wrapper": "Connecticut Shade", "binder": "Dominican", "filler": "Dominican", "strength": 35, "strength_label": "Mild to Medium", "notes": "Silky buttered toast, vanilla bean, light cedar, and creamy cashew.", "pairing": "Morning Latte or Chardonnay", "qty": 2, "rating": 4, "personal_notes": ""},
}

def upsert_humidor_cigar(cigar_name: str, info: dict):
    conn = get_humidor_conn()
    c = conn.cursor()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    params = (
        cigar_name.strip(),
        str(info.get("brand", "")),
        str(info.get("origin", "")),
        str(info.get("wrapper", "")),
        str(info.get("binder", "")),
        str(info.get("filler", "")),
        int(info.get("strength", 50) or 50),
        str(info.get("strength_label", "Medium")),
        str(info.get("notes", "")),
        str(info.get("pairing", "")),
        int(info.get("qty", 1) if info.get("qty") is not None else 1),
        int(info.get("rating", 5) or 5),
        str(info.get("personal_notes", "")),
        str(info.get("price_range", "N/A")),
        now,
    )
    if USE_HUMIDOR_PG:
        c.execute(
            """
            INSERT INTO fointein_humidor (
                cigar_name, brand, origin, wrapper, binder, filler, strength,
                strength_label, notes, pairing, qty, rating, personal_notes, price_range, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT(cigar_name) DO UPDATE SET
                brand=EXCLUDED.brand, origin=EXCLUDED.origin, wrapper=EXCLUDED.wrapper,
                binder=EXCLUDED.binder, filler=EXCLUDED.filler, strength=EXCLUDED.strength,
                strength_label=EXCLUDED.strength_label, notes=EXCLUDED.notes, pairing=EXCLUDED.pairing,
                qty=EXCLUDED.qty, rating=EXCLUDED.rating, personal_notes=EXCLUDED.personal_notes, price_range=EXCLUDED.price_range,
                updated_at=EXCLUDED.updated_at
            """,
            params,
        )
    else:
        c.execute(
            """
            INSERT INTO fointein_humidor (
                cigar_name, brand, origin, wrapper, binder, filler, strength,
                strength_label, notes, pairing, qty, rating, personal_notes, price_range, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cigar_name) DO UPDATE SET
                brand=excluded.brand, origin=excluded.origin, wrapper=excluded.wrapper,
                binder=excluded.binder, filler=excluded.filler, strength=excluded.strength,
                strength_label=excluded.strength_label, notes=excluded.notes, pairing=excluded.pairing,
                qty=excluded.qty, rating=excluded.rating, personal_notes=excluded.personal_notes, price_range=excluded.price_range,
                updated_at=excluded.updated_at
            """,
            params,
        )
    conn.commit()
    conn.close()

def delete_humidor_cigar(cigar_name: str):
    conn = get_humidor_conn()
    c = conn.cursor()
    if USE_HUMIDOR_PG:
        c.execute("DELETE FROM fointein_humidor WHERE cigar_name = %s", (cigar_name,))
    else:
        c.execute("DELETE FROM fointein_humidor WHERE cigar_name = ?", (cigar_name,))
    conn.commit()
    conn.close()

def init_and_load_humidor() -> dict:
    conn = get_humidor_conn()
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS fointein_humidor (
            cigar_name TEXT PRIMARY KEY,
            brand TEXT,
            origin TEXT,
            wrapper TEXT,
            binder TEXT,
            filler TEXT,
            strength INTEGER DEFAULT 50,
            strength_label TEXT DEFAULT 'Medium',
            notes TEXT DEFAULT '',
            pairing TEXT DEFAULT '',
            qty INTEGER DEFAULT 1,
            rating INTEGER DEFAULT 5,
            personal_notes TEXT DEFAULT '',
            price_range TEXT DEFAULT '',
            updated_at TEXT DEFAULT ''
        )
        """
    )
    conn.commit()
    c.execute("SELECT cigar_name, brand, origin, wrapper, binder, filler, strength, strength_label, notes, pairing, qty, rating, personal_notes, price_range FROM fointein_humidor ORDER BY updated_at DESC")
    rows = c.fetchall()
    conn.close()
    if not rows:
        for cname, cinfo in STARTER_CIGARS.items():
            upsert_humidor_cigar(cname, cinfo)
        return dict(STARTER_CIGARS)
    db_dict = {}
    for r in rows:
        db_dict[r[0]] = {
            "brand": r[1], "origin": r[2], "wrapper": r[3], "binder": r[4], "filler": r[5],
            "strength": r[6], "strength_label": r[7], "notes": r[8], "pairing": r[9],
            "qty": r[10], "rating": r[11], "personal_notes": r[12] or "", "price_range": r[13] or "N/A",
        }
    return db_dict
st.markdown("""
    <style>
    .stApp { background-color: #1C110A; color: #F5E6CC; }
    h1, h2, h3 { color: #D4AF37 !important; font-family: Georgia, serif; }
    .cigar-card {
        background-color: #2A1A10;
        border: 1px solid #D4AF37;
        border-radius: 12px;
        padding: 20px;
        margin-top: 15px;
    }
    .gold-label { color: #D4AF37; font-weight: bold; letter-spacing: 1px; font-size: 0.85em; }
    button[data-testid="stBaseButton-primary"],
    button[data-testid="stBaseButton-secondary"],
    div.stButton > button {
        background-color: #D4AF37 !important;
        color: #1C110A !important;
        border: 1px solid #F5E6CC !important;
        font-weight: bold !important;
        border-radius: 8px !important;
    }
    </style>
""", unsafe_allow_html=True)

class CigarProfile(BaseModel):
    cigar_name: str
    brand: str
    origin: str
    wrapper: str
    binder: str
    filler: str
    strength: int
    strength_label: str
    notes: str
    pairing: str
    price_range: str

if "cigar_db" not in st.session_state:
    st.session_state.cigar_db = init_and_load_humidor()

st.markdown('<div style="display:flex;align-items:center;gap:14px;margin-bottom:4px;"><svg width="58" height="58" viewBox="0 0 64 64" fill="none" xmlns="http://w3.org"><rect width="64" height="64" rx="14" fill="#2A1A10" stroke="#D4AF37" stroke-width="2"/><path d="M12 24H34L31 50H15L12 24Z" stroke="#F5E6CC" stroke-width="2" stroke-linejoin="round"/><path d="M13.5 35H32.5L31 49H15L13.5 35Z" fill="#B85D19"/><rect x="18" y="38" width="7" height="7" rx="1" transform="rotate(12 18 38)" fill="#F5E6CC" fill-opacity="0.35"/><g transform="rotate(-28 45 40)"><rect x="28" y="36" width="30" height="8" rx="3" fill="#6E3B1E" stroke="#D4AF37" stroke-width="1.2"/><rect x="37" y="36" width="6" height="8" fill="#D4AF37"/><path d="M56 36.5H58C59.1 36.5 59.1 43.5 58 43.5H56V36.5Z" fill="#FF6B35"/></g><path d="M53 26C51 22 55 19 53 15" stroke="#D4AF37" stroke-width="1.6" stroke-linecap="round"/><path d="M57 24C55.5 21 58.5 18 57 14" stroke="#F5E6CC" stroke-opacity="0.7" stroke-width="1.4" stroke-linecap="round"/></svg><h1 style="margin:0;color:#D4AF37;font-family:Georgia,serif;font-size:2.1rem;">Fointein AI Cigar Sommelier</h1></div>', unsafe_allow_html=True)
st.caption("LIVE AI BAND VISION • WRAPPER TELEMETRY • DIGITAL HUMIDOR")

api_key = get_humidor_secret("GEMINI_API_KEY")

tab_scan, tab_humidor = st.tabs(["📸 Scan Cigar Band", "🗄️ Digital Humidor"])

with tab_scan:
    input_mode = st.radio("Choose Input Method:", ["Upload Photo", "Live Camera"], horizontal=True)
    img_file = st.camera_input("Snap Cigar Band") if input_mode == "Live Camera" else st.file_uploader("Upload Cigar Photo", type=["png", "jpg", "jpeg", "heic", "webp"])

    if img_file is not None:
        pil_img = Image.open(img_file)
        st.image(pil_img, caption="Uploaded Cigar", use_container_width=True)

        if st.button("✨ Identify Cigar with AI Vision", use_container_width=True):
            if not api_key:
                st.error("Missing GEMINI_API_KEY. Add it in Streamlit App Secrets.")
            else:
                with st.spinner("AI Sommelier examining band and wrapper..."):
                    try:
                        client = genai.Client(api_key=api_key)
                        img_rgb = pil_img.copy().convert("RGB")
                        img_rgb.thumbnail((800, 800))

                        live_models = [
                            m.name.replace("models/", "") for m in client.models.list()
                            if "gemini" in m.name.lower()
                            and not any(x in m.name.lower() for x in ["audio", "tts", "embedding", "vision-001", "aqa", "imagen", "veo"])
        ]
                        live_models.sort(key=lambda x: (0 if "flash" in x else (1 if "lite" in x else 2), x))

                        res = None
                        tried_log = []
                        for m_name in live_models:
                            for attempt in range(2):
                                try:
                                    res = client.models.generate_content(
                                        model=m_name,
                                        contents=[img_rgb, "Identify this exact cigar from its band and wrapper. Provide accurate sommelier details."],
                                        config={"response_mime_type": "application/json", "response_schema": CigarProfile},
                                    )
                                    if res and res.text:
                                        break
                                except Exception as inner_e:
                                    err_str = str(inner_e)
                                    tried_log.append(f"{m_name}: {err_str[:60]}")
                                    if "503" in err_str:
                                        time.sleep(2)
                                        continue
                                    break
                            if res and res.text:
                                break

                        if not res or not res.text:
                            raise Exception(f"Tried models: {tried_log[:4]}")

                        data = json.loads(res.text)
                        name = data["cigar_name"]
                        existing_entry = st.session_state.cigar_db.get(name, {})
                        data["qty"] = int(existing_entry.get("qty", 0)) + 1
                        data["rating"] = int(existing_entry.get("rating", 5))
                        data["personal_notes"] = existing_entry.get("personal_notes", "")
                        upsert_humidor_cigar(name, data)
                        st.session_state.cigar_db[name] = data
                        st.session_state.selected_cigar = name
                        st.success(f"✅ Matched & Saved to Humidor: {name} (In Stock: {data['qty']}) — Tap 'Digital Humidor' above!")
                    except Exception as e:
                        st.error(f"Scan error: {e}")

with tab_humidor:
    total_sticks = sum(int(v.get("qty", 1)) for v in st.session_state.cigar_db.values())
    st.caption(f"🗄️ Storage: {'🟢 Cloud PostgreSQL Sync' if USE_HUMIDOR_PG else '🟡 Local SQLite (fointein_humidor.db)'} • Total Sticks in Humidor: **{total_sticks}**")

    names = list(st.session_state.cigar_db.keys())
    if not names:
        st.info("Your humidor is empty! Scan a cigar band in the tab next door to add your first stick.")
    else:
        default_idx = names.index(st.session_state.selected_cigar) if "selected_cigar" in st.session_state and st.session_state.selected_cigar in names else 0
        selected = st.selectbox("Select or Browse Humidor:", names, index=default_idx)
        info = st.session_state.cigar_db[selected]

        st.markdown(f"""
        <div class="cigar-card">
            <h2>{selected} ({int(info.get('qty', 1))} in stock • {'⭐' * int(info.get('rating', 5))})</h2>
            <p style="color:#B89F82;"><strong>{info['brand']}</strong> • Origin: {info['origin']}</p>
            <hr style="border-color:#3D2618;">
            <p><span class="gold-label">WRAPPER:</span> {info['wrapper']}</p>
            <p><span class="gold-label">BINDER:</span> {info['binder']}</p>
            <p><span class="gold-label">FILLER:</span> {info['filler']}</p>
            <p><span class="gold-label">STRENGTH:</span> {info['strength_label']} ({info['strength']}/100)</p>
            <p><span class="gold-label">TASTING NOTES:</span> <em>{info['notes']}</em></p>
            <p><span class="gold-label">LOUNGE PAIRING:</span> {info['pairing']}</p>
            <p><span class="gold-label">EST. RETAIL PRICE:</span> {info.get('price_range', 'N/A')}</p>
        </div>
        """, unsafe_allow_html=True)
        st.progress(max(1, min(100, int(info["strength"]))))

        q1, q2, q3 = st.columns([1, 1, 1])
        with q1:
            if st.button("➕ Add Stick (+1)", use_container_width=True):
                info["qty"] = int(info.get("qty", 1)) + 1
                upsert_humidor_cigar(selected, info)
                st.rerun()
        with q2:
            if st.button("🔥 Smoked One (-1)", use_container_width=True):
                info["qty"] = max(0, int(info.get("qty", 1)) - 1)
                upsert_humidor_cigar(selected, info)
                st.rerun()
        with q3:
            if st.button("🗑️ Remove Cigar", use_container_width=True):
                delete_humidor_cigar(selected)
                del st.session_state.cigar_db[selected]
                st.rerun()

        with st.form("humidor_journal_form"):
            new_rating = st.slider("Personal Rating (Stars)", 1, 5, int(info.get("rating", 5) or 5))
            new_pnotes = st.text_input("Personal Tasting & Lounge Notes", value=info.get("personal_notes", ""), placeholder="e.g., Paired with Woodford Double Oaked — great draw...")
            if st.form_submit_button("💾 Save Rating & Journal Notes", use_container_width=True):
                info["rating"] = new_rating
                info["personal_notes"] = new_pnotes
                upsert_humidor_cigar(selected, info)
                st.success(f"Saved {new_rating}⭐ rating & journal notes for {selected}!")

        st.divider()
        st.markdown("### 🥃 AI Sommelier: Pick From My Humidor")
        s1, s2 = st.columns(2)
        drink_choice = s1.selectbox("What are you drinking?", ["Bourbon / Rye", "Single Malt Scotch", "Espresso / Coffee", "Tawny Port / Rum", "Sparkling Water / Neat"])
        time_choice = s2.selectbox("Available Smoke Time:", ["30–45 mins", "45–75 mins", "90+ mins"])
        if st.button("✨ Recommend Best Stick From My Inventory", use_container_width=True):
            in_stock = {k: v for k, v in st.session_state.cigar_db.items() if int(v.get("qty", 1)) > 0}
            if not in_stock:
                st.warning("Your humidor currently has 0 sticks in stock! Add or scan a cigar first.")
            elif not api_key:
                st.error("Missing GEMINI_API_KEY.")
            else:
                with st.spinner("Sommelier checking your humidor inventory..."):
                    client = genai.Client(api_key=api_key)
                    inv_summary = json.dumps({k: {"brand": v["brand"], "wrapper": v["wrapper"], "strength": v["strength_label"], "notes": v["notes"], "qty": v["qty"], "rating": v["rating"]} for k, v in in_stock.items()})
                    prompt = f"You are a master cigar sommelier. Pick the single best cigar from the user's current in-stock humidor for a {time_choice} session paired with {drink_choice}. Explain why in 3 concise bullet points.\n\nIn-Stock Humidor:\n{inv_summary}"
                    rec = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
                    st.markdown(f"<div class='cigar-card'>{rec.text}</div>", unsafe_allow_html=True)

        humidor_rows = [
            {"Cigar": k, "Brand": v["brand"], "Origin": v["origin"], "Wrapper": v["wrapper"], "Est_Price": v.get("price_range", "N/A"), "Strength": v["strength_label"], "Qty": v.get("qty", 1), "Rating": f"{v.get('rating', 5)}/5", "Notes": v.get("personal_notes", "")}
            for k, v in st.session_state.cigar_db.items()
        ]
        st.download_button("⬇️ Export Humidor Inventory (.CSV)", data=pd.DataFrame(humidor_rows).to_csv(index=False).encode("utf-8"), file_name="fointein_humidor.csv", mime="text/csv", use_container_width=True)
