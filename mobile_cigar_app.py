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
            wrapper_color TEXT DEFAULT '',
            shape_vitola TEXT DEFAULT '',
            updated_at TEXT DEFAULT ''
        )
        """
    )
    if USE_HUMIDOR_PG:
        for col_name in ["price_range", "wrapper_color", "shape_vitola"]:
            c.execute(f"ALTER TABLE fointein_humidor ADD COLUMN IF NOT EXISTS {col_name} TEXT DEFAULT ''")
    else:
        existing_cols = {row[1] for row in c.execute("PRAGMA table_info(fointein_humidor)").fetchall()}
        for col_name in ["price_range", "wrapper_color", "shape_vitola"]:
            if col_name not in existing_cols:
                c.execute(f"ALTER TABLE fointein_humidor ADD COLUMN {col_name} TEXT DEFAULT ''")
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
    "INCH Nicaragua No. 60": {"price_range": "$12 – $15 / stick", "wrapper_color": "Colorado Rosado", "shape_vitola": "Gordo (6.25 × 60)", "brand": "E.P. Carrillo", "origin": "Nicaragua", "wrapper": "Nicaraguan Habano", "binder": "Nicaraguan", "filler": "Nicaraguan", "strength": 85, "strength_label": "Medium-Full to Full", "notes": "Bold black pepper, dark espresso, rich leather, and toasted cedar.", "pairing": "Barrel-Proof Bourbon or Double Espresso", "qty": 2, "rating": 5, "personal_notes": ""},
    "New World by AJ Fernandez": {"price_range": "$10 – $13 / stick", "wrapper_color": "Dark Oscuro", "shape_vitola": "Box-Pressed Toro (6.5 × 55)", "brand": "AJ Fernandez", "origin": "Nicaragua", "wrapper": "Nicaraguan Oscuro", "binder": "Nicaraguan Jalapa", "filler": "Nicaraguan", "strength": 88, "strength_label": "Full-Bodied", "notes": "Dark cocoa, roasted coffee beans, rich earth, and signature AJ pepper.", "pairing": "Single Malt Scotch or Espresso", "qty": 3, "rating": 5, "personal_notes": ""},
    "Ashton VSG Sorcerer": {"price_range": "$16 – $20 / stick", "wrapper_color": "Colorado Maduro", "shape_vitola": "Churchill (7 × 49)", "brand": "Ashton", "origin": "Dominican Republic", "wrapper": "Ecuadorian Sumatra", "binder": "Dominican", "filler": "Dominican", "strength": 90, "strength_label": "Full-Bodied", "notes": "Rich cedar, espresso, dark chocolate, warm leather, and bold spice.", "pairing": "XO Cognac, Tawny Port, or Neat Bourbon", "qty": 1, "rating": 5, "personal_notes": ""},
    "Drew Estate Undercrown Maduro": {"price_range": "$10 – $13 / stick", "wrapper_color": "Maduro", "shape_vitola": "Gran Toro (6 × 52)", "brand": "Drew Estate", "origin": "Nicaragua", "wrapper": "Mexican San Andres Maduro", "binder": "Connecticut Habano", "filler": "Brazilian & Nicaraguan", "strength": 78, "strength_label": "Medium-Full", "notes": "Velvety dark chocolate, sweet espresso, earth, cream, and black pepper.", "pairing": "Porter Beer, Bourbon, or Cappuccino", "qty": 4, "rating": 4, "personal_notes": ""},
    "Ashton Classic Magnum": {"price_range": "$13 – $16 / stick", "wrapper_color": "Golden Claro", "shape_vitola": "Toro (6 × 50)", "brand": "Ashton", "origin": "Dominican Republic", "wrapper": "Connecticut Shade", "binder": "Dominican", "filler": "Dominican", "strength": 35, "strength_label": "Mild to Medium", "notes": "Silky buttered toast, vanilla bean, light cedar, and creamy cashew.", "pairing": "Morning Latte or Chardonnay", "qty": 2, "rating": 4, "personal_notes": ""},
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
        str(info.get("wrapper_color", "Colorado")),
        str(info.get("shape_vitola", "Toro")),
        now,
    )
    if USE_HUMIDOR_PG:
        c.execute(
            """
            INSERT INTO fointein_humidor (
                cigar_name, brand, origin, wrapper, binder, filler, strength,
                strength_label, notes, pairing, qty, rating, personal_notes, price_range, wrapper_color, shape_vitola, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT(cigar_name) DO UPDATE SET
                brand=EXCLUDED.brand, origin=EXCLUDED.origin, wrapper=EXCLUDED.wrapper,
                binder=EXCLUDED.binder, filler=EXCLUDED.filler, strength=EXCLUDED.strength,
                strength_label=EXCLUDED.strength_label, notes=EXCLUDED.notes, pairing=EXCLUDED.pairing,
                qty=EXCLUDED.qty, rating=EXCLUDED.rating, personal_notes=EXCLUDED.personal_notes,
                price_range=EXCLUDED.price_range, wrapper_color=EXCLUDED.wrapper_color, shape_vitola=EXCLUDED.shape_vitola, updated_at=EXCLUDED.updated_at
            """,
            params,
        )
    else:
        c.execute(
            """
            INSERT INTO fointein_humidor (
                cigar_name, brand, origin, wrapper, binder, filler, strength,
                strength_label, notes, pairing, qty, rating, personal_notes, price_range, wrapper_color, shape_vitola, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cigar_name) DO UPDATE SET
                brand=excluded.brand, origin=excluded.origin, wrapper=excluded.wrapper,
                binder=excluded.binder, filler=excluded.filler, strength=excluded.strength,
                strength_label=excluded.strength_label, notes=excluded.notes, pairing=excluded.pairing,
                qty=excluded.qty, rating=excluded.rating, personal_notes=excluded.personal_notes,
                price_range=excluded.price_range, wrapper_color=excluded.wrapper_color, shape_vitola=excluded.shape_vitola, updated_at=excluded.updated_at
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
    c.execute("SELECT cigar_name, brand, origin, wrapper, binder, filler, strength, strength_label, notes, pairing, qty, rating, personal_notes, price_range, wrapper_color, shape_vitola FROM fointein_humidor ORDER BY updated_at DESC")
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
            "qty": r[10], "rating": r[11], "personal_notes": r[12] or "", "price_range": r[13] or "N/A", "wrapper_color": r[14] or "Colorado", "shape_vitola": r[15] or "Toro",
        }
    return db_dict
CSS_BLOCK = "\n".join([
    "<style>",
    ".stApp { background: radial-gradient(circle at top center, #26140B 0%, #140A05 65%, #0D0603 100%); color: #F5E6CC; }",
    "h1, h2, h3 { color: #E2BE68 !important; font-family: Georgia, serif !important; letter-spacing: 0.4px; }",
    ".hero-banner { background: linear-gradient(135deg, rgba(46,27,16,0.92), rgba(26,14,8,0.95)); border: 1px solid rgba(212,175,55,0.45); border-radius: 16px; padding: 16px 20px; margin-bottom: 14px; box-shadow: 0 10px 28px rgba(0,0,0,0.45); }",
    ".hero-sub { color: #C4A984; font-size: 0.76rem; letter-spacing: 1.8px; text-transform: uppercase; margin-top: 4px; }",
    ".kpi-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 10px 0 16px 0; }",
    ".kpi-tile { background: rgba(38,22,13,0.85); border: 1px solid rgba(212,175,55,0.3); border-radius: 12px; padding: 12px 10px; text-align: center; }",
    ".kpi-val { color: #E2BE68; font-family: Georgia, serif; font-size: 1.5rem; font-weight: 700; line-height: 1.1; }",
    ".kpi-lbl { color: #B89F82; font-size: 0.7rem; letter-spacing: 1.1px; text-transform: uppercase; margin-top: 4px; }",
    ".cigar-card { background: linear-gradient(160deg, rgba(44,26,16,0.94) 0%, rgba(25,14,8,0.98) 100%); border: 1px solid rgba(212,175,55,0.55); border-radius: 16px; padding: 22px; margin-top: 14px; box-shadow: 0 12px 30px rgba(0,0,0,0.5); }",
    ".card-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; flex-wrap: wrap; }",
    ".price-pill { background: rgba(212,175,55,0.16); border: 1px solid #D4AF37; color: #F3D58D; padding: 5px 12px; border-radius: 999px; font-size: 0.82rem; font-weight: 700; white-space: nowrap; }",
    ".leaf-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 14px 0; }",
    ".leaf-box { background: rgba(18,9,5,0.65); border: 1px solid rgba(212,175,55,0.22); border-radius: 10px; padding: 10px; }",
    ".gold-label { color: #D4AF37; font-weight: 700; letter-spacing: 1.1px; font-size: 0.72rem; text-transform: uppercase; display: block; margin-bottom: 3px; }",
    ".leaf-val { color: #F5E6CC; font-size: 0.88rem; font-weight: 500; }",
    ".strength-track { width: 100%; height: 9px; background: rgba(15,8,4,0.85); border-radius: 999px; border: 1px solid rgba(212,175,55,0.25); overflow: hidden; margin-top: 5px; }",
    ".strength-fill { height: 100%; background: linear-gradient(90deg, #C89D54 0%, #D96B27 55%, #B91C1C 100%); border-radius: 999px; }",
    ".pairing-banner { background: rgba(212,175,55,0.1); border-left: 3px solid #D4AF37; padding: 10px 14px; border-radius: 0 10px 10px 0; margin-top: 12px; }",
    "button[data-testid='stBaseButton-primary'], button[data-testid='stBaseButton-secondary'], div.stButton > button, div.stDownloadButton > button { background: linear-gradient(135deg, #E2BE68 0%, #B88B2E 100%) !important; color: #140A05 !important; border: 1px solid #F5E6CC !important; font-weight: 700 !important; border-radius: 10px !important; }",
    "div[data-baseweb='tab-list'] { gap: 8px; background-color: rgba(26,14,8,0.8); padding: 6px; border-radius: 12px; border: 1px solid rgba(212,175,55,0.25); }",
    "button[data-baseweb='tab'] { border-radius: 8px !important; color: #C4A984 !important; font-weight: 600 !important; }",
    "button[data-baseweb='tab'][aria-selected='true'] { background-color: rgba(212,175,55,0.2) !important; color: #F3D58D !important; }",
    "</style>",
])
st.markdown(CSS_BLOCK, unsafe_allow_html=True)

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
    wrapper_color: str
    shape_vitola: str

if "cigar_db" not in st.session_state:
    st.session_state.cigar_db = init_and_load_humidor()

def render_cigar_card(title: str, info: dict):
    strength_val = max(5, min(100, int(info.get("strength", 50) or 50)))
    price_txt = info.get("price_range") or "Est. N/A"
    qty_val = int(info.get("qty", 1))
    stars_txt = "⭐" * int(info.get("rating", 5) or 5)
    card_parts = [
        "<div class='cigar-card'>",
        "<div class='card-top'><div>",
        f"<h2 style='margin:0;font-size:1.6rem;'>{title}</h2>",
        f"<div style='color:#C4A984;font-size:0.88rem;margin-top:2px;'><strong>{info.get('brand', '')}</strong> • Origin: {info.get('origin', '')} • {qty_val} in stock • {stars_txt}</div>",
        f"</div><span class='price-pill'>💵 {price_txt}</span></div>",
        "<div class='leaf-grid'>",
        f"<div class='leaf-box'><span class='gold-label'>Shape / Vitola</span><span class='leaf-val'>{info.get('shape_vitola', 'Toro')}</span></div>",
        f"<div class='leaf-box'><span class='gold-label'>Wrapper Color</span><span class='leaf-val'>{info.get('wrapper_color', 'Colorado')}</span></div>",
        f"<div class='leaf-box'><span class='gold-label'>Wrapper Leaf</span><span class='leaf-val'>{info.get('wrapper', 'N/A')}</span></div>",
        f"<div class='leaf-box'><span class='gold-label'>Binder</span><span class='leaf-val'>{info.get('binder', 'N/A')}</span></div>",
        f"<div class='leaf-box'><span class='gold-label'>Filler</span><span class='leaf-val'>{info.get('filler', 'N/A')}</span></div>",
        f"<div class='leaf-box'><span class='gold-label'>Origin</span><span class='leaf-val'>{info.get('origin', 'N/A')}</span></div>",
        "</div>",
        "<div style='margin:12px 0 14px 0;'>",
        f"<div style='display:flex;justify-content:space-between;font-size:0.8rem;'><span class='gold-label' style='margin:0;'>Body & Strength</span><span style='color:#F3D58D;font-weight:600;'>{info.get('strength_label', 'Medium')} ({strength_val}/100)</span></div>",
        f"<div class='strength-track'><div class='strength-fill' style='width:{strength_val}%;'></div></div>",
        "</div>",
        f"<div style='margin-top:10px;'><span class='gold-label'>Sommelier Tasting Notes</span><p style='margin:2px 0 0 0;color:#F5E6CC;font-style:italic;line-height:1.45;'>“{info.get('notes', '')}”</p></div>",
        f"<div class='pairing-banner'><span class='gold-label'>Recommended Lounge Pairing</span><span style='color:#F5E6CC;font-size:0.92rem;font-weight:600;'>🥃 {info.get('pairing', '')}</span></div>",
        "</div>",
    ]
    st.markdown("".join(card_parts), unsafe_allow_html=True)

HERO_HTML = "".join([
    "<div class='hero-banner'><div style='display:flex;align-items:center;gap:14px;'>",
    "<svg width='56' height='56' viewBox='0 0 64 64' fill='none' xmlns='http://w3.org'>",
    "<rect width='64' height='64' rx='14' fill='#1C0F08' stroke='#D4AF37' stroke-width='2'/>",
    "<path d='M12 24H34L31 50H15L12 24Z' stroke='#F5E6CC' stroke-width='2' stroke-linejoin='round'/>",
    "<path d='M13.5 35H32.5L31 49H15L13.5 35Z' fill='#B85D19'/>",
    "<rect x='18' y='38' width='7' height='7' rx='1' transform='rotate(12 18 38)' fill='#F5E6CC' fill-opacity='0.35'/>",
    "<g transform='rotate(-28 45 40)'><rect x='28' y='36' width='30' height='8' rx='3' fill='#6E3B1E' stroke='#D4AF37' stroke-width='1.2'/>",
    "<rect x='37' y='36' width='6' height='8' fill='#D4AF37'/><path d='M56 36.5H58C59.1 36.5 59.1 43.5 58 43.5H56V36.5Z' fill='#FF6B35'/></g>",
    "<path d='M53 26C51 22 55 19 53 15' stroke='#D4AF37' stroke-width='1.6' stroke-linecap='round'/>",
    "<path d='M57 24C55.5 21 58.5 18 57 14' stroke='#F5E6CC' stroke-opacity='0.7' stroke-width='1.4' stroke-linecap='round'/></svg>",
    "<div><h1 style='margin:0;font-size:1.95rem;'>Fointein AI Cigar Sommelier</h1>",
    "<div class='hero-sub'>Live AI Band Vision • Wrapper Telemetry • Digital Humidor</div></div></div></div>",
])
st.markdown(HERO_HTML, unsafe_allow_html=True)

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
                with st.spinner("AI Sommelier examining band, wrapper, and retail pricing..."):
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
                                        contents=[img_rgb, "Identify this exact cigar from its band and wrapper. Provide accurate sommelier details and typical US retail single-stick price_range (e.g. '$12 - $16 / stick'), wrapper_color (e.g. 'Colorado Maduro', 'Claro', 'Oscuro'), and shape_vitola (e.g. 'Robusto (5 x 50)', 'Toro (6 x 52)', 'Torpedo')."],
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
                        st.success(f"✅ Matched & Saved to Humidor: {name} (In Stock: {data['qty']})")
                        render_cigar_card(name, data)
                    except Exception as e:
                        st.error(f"Scan error: {e}")

with tab_humidor:
    total_sticks = sum(int(v.get("qty", 1)) for v in st.session_state.cigar_db.values())
    unique_blends = len(st.session_state.cigar_db)
    sync_label = "Cloud Sync" if USE_HUMIDOR_PG else "Local DB"
    kpi_html = "".join([
        "<div class='kpi-grid'>",
        f"<div class='kpi-tile'><div class='kpi-val'>{total_sticks}</div><div class='kpi-lbl'>Total Sticks</div></div>",
        f"<div class='kpi-tile'><div class='kpi-val'>{unique_blends}</div><div class='kpi-lbl'>Unique Blends</div></div>",
        f"<div class='kpi-tile'><div class='kpi-val'>{'🟢' if USE_HUMIDOR_PG else '🟡'} {sync_label}</div><div class='kpi-lbl'>Database Status</div></div>",
        "</div>",
    ])
    st.markdown(kpi_html, unsafe_allow_html=True)

    names = list(st.session_state.cigar_db.keys())
    if not names:
        st.info("Your humidor is empty! Scan a cigar band in the tab next door to add your first stick.")
    else:
        default_idx = names.index(st.session_state.selected_cigar) if "selected_cigar" in st.session_state and st.session_state.selected_cigar in names else 0
        selected = st.selectbox("Select or Browse Humidor:", names, index=default_idx)
        info = st.session_state.cigar_db[selected]
        render_cigar_card(selected, info)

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
                    rec = client.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt)
                    st.markdown(f"<div class='cigar-card'>{rec.text}</div>", unsafe_allow_html=True)

        st.markdown("### 📋 Full Humidor Ledger")
        humidor_rows = [
            {"Cigar": k, "Brand": v["brand"], "Origin": v["origin"], "Shape": v.get("shape_vitola", "Toro"), "Color": v.get("wrapper_color", "Colorado"), "Wrapper": v["wrapper"], "Est_Price": v.get("price_range", "N/A"), "Strength": v["strength_label"], "Qty": v.get("qty", 1), "Rating": f"{v.get('rating', 5)}/5", "Notes": v.get("personal_notes", "")}
            for k, v in st.session_state.cigar_db.items()
        ]
        st.dataframe(pd.DataFrame(humidor_rows), use_container_width=True, hide_index=True)
        st.download_button("⬇️ Export Humidor Inventory (.CSV)", data=pd.DataFrame(humidor_rows).to_csv(index=False).encode("utf-8"), file_name="fointein_humidor.csv", mime="text/csv", use_container_width=True)
