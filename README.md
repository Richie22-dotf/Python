# 🎛️ Python Desktop Command Suite & AI Portfolio

A unified collection of custom macOS desktop security & telemetry utilities, cross-device Streamlit AI web apps, and iPadOS tools built in Python. Features active subnet vulnerability scanning, real-time hardware & network diagnostics, custom photo flip-clocks, and multimodal Google Gemini Vision applications.

---

## 🚀 Applications Included

### 1. Master Command Hub (`hub.py`)
* **What it does:** Central multi-process desktop launcher for your entire 6-application macOS command suite.
* **Key features:** Automatically inherits `GEMINI_API_KEY` from `~/.zshrc`, launches individual modules on demand, or deploys all 6 desktop systems simultaneously across a calculated 3x2 screen grid.

### 2. CyberGuard AI — Home Vulnerability & Recon Auditor (`cyber_guard.py`)
* **What it does:** Active home-network attack surface scanner, interactive remediation inspector, and AI Security Analyst console.
* **Key features:** Sweeps your local Wi-Fi subnet, probes 15 high-risk TCP ports (`Telnet`, `FTP`, `SMB`, `RTSP`, `RDP`, `VNC`, `UPnP/AirPlay`, `HTTP/HTTPS`), provides instant **Click-to-Inspect Remediation** playbooks per host, generates executive **Gemini SOC Analyst** threat briefings, and exports formatted **PDF Security Audit Reports** (`reportlab`).

### 3. Network Command & Speed Suite v2.1 (`scanner.py`)
* **What it does:** Real-time local network mapper and internet performance dashboard.
* **Key features:** Resolves readable device hostnames, maps IP and MAC addresses, identifies hardware manufacturers via OUI lookup, continuously monitors live internet ping (`8.8.8.8`), and runs multi-threaded Download/Upload speed tests (`speedtest-cli`).

### 4. Fointein AI Cigar Sommelier v2.0 (`mobile_cigar_app.py`)
* **What it does:** Cross-device multimodal cigar band scanner, digital humidor, and curated drink pairing studio deployed on Streamlit Cloud.
* **Key features:** Features a custom Cigar & Aged Rum SVG emblem, identifies cigar blends and tasting notes from photos or live camera, builds a **3-tier Sommelier Pairing Flight** (Spirits, Coffee/Tea, Wine/Craft Beer), includes an interactive **Pair My Drink** matcher, and generates shareable tasting cards.

### 5. 12 Esthetics AI • Beauty & Ethics Scanner (`beauty_scanner.py`)
* **What it does:** Multimodal skincare, haircare, and cosmetic ingredient & supply-chain ethics auditor deployed on Streamlit Cloud.
* **Key features:** Identifies main active and base ingredients from product labels, flags potential irritants, scores formulation cleanliness (`0–100`), audits cruelty-free status and high-risk supply chains (mica, palm oil, squalane), and saves audited items to a **Digital Vanity Shelf**.

### 6. AI Cigar Sommelier — macOS Desktop (`cigar_scanner.py`)
* **What it does:** Native macOS desktop cigar band scanner and digital humidor integrated into the Master Command Hub.
* **Key features:** Uses `google-genai` and `Pillow` (`HEIC`/`JPG`/`PNG`) to analyze cigar bands and catalog blends locally.

### 7. Luxury Photo Flip-Clock & Calendar (`clock.py`)
* **What it does:** Customizable macOS desktop flip-clock and desk calendar widget over personal photography.
* **Key features:** Translucent smoked-glass flip tiles, uniform `AM/PM` and seconds badge, gold-topped desk calendar leaf, one-click photo switcher, 4 corner positions, and brightness controls.

### 8. Global Market Streamer (`streamer.py`) & Mac System Commander (`commander.py`)
* **What they do:** Live financial market ticker (`BTC`, `ETH`, `SOL`, `TSLA`, `Gold`) and real-time macOS hardware telemetry (`CPU`, `RAM`, `Disk` via `psutil`).

---

## 🛠️ Mac Desktop Quick Start

1. **Clone the repository:**
   git clone https://github.com && cd Python

2. **Install required dependencies:**
   python3 -m pip install pillow pillow-heif google-genai pydantic yfinance psutil requests streamlit speedtest-cli reportlab

3. **Set your Google Gemini API key:**
   export GEMINI_API_KEY="your_api_key_here"

4. **Launch the 6-System Master Command Hub:**
   python3 hub.py

### Mission Command Order Suite (`Order.py` & `mission_orders.html`)
A dual-mode (100% air-gapped offline + Gemini 2.5 Flash AI Co-Pilot) military operations order generator built in Python (Flet Material 3) and standalone HTML5, engineered to enforce **ATP 5-0 / FM 6-0** 5-paragraph doctrinal compliance.

* **Multi-Format Doctrinal Support:** Generates **WARNORD**, **PLANORD**, **OPORD**, **TASKORD**, and **FRAGORD** directives with dynamic doctrinal guidance and a one-click `FRAGORD "No Change"` template.
* **Automated 5 Ws & Doctrinal Audit Engine:** Enforces full **5 Ws** (*Who, What, When, Where, Why*) across both **Paragraph 2 (Mission)** and **Paragraph 3c (Tasks to Subordinate Units)**, alongside a 7-point compliance check (Zulu DTG validation, Commander's Intent sub-elements, PACE communications plan, and authentication blocks).
* **Gemini 2.5 Flash Co-Pilot:** Expands rough commander/staff scratchpad notes into structured 5-paragraph orders while keeping offline mode 100% network-independent for OPSEC-sensitive environments.
* **Multi-Format Staffing Exports:** Outputs formatted **Microsoft Word (`.docx`)** files with standard military margins and typography, plain-text message traffic (`.txt`), and zero-dependency print/PDF-ready **HTML** files.
* **Master Command Hub Integration:** Wired directly into `hub_flet.py` alongside `CyberGuard AI`, `CloudGuard AI`, and `J.A.R.V.I.S.`.

### ABOSI CAR RENTALS • Cloud Fleet Command & Analytics (`fleet_manager.py`)
A full-stack, mobile-ready fleet inventory, rental tracking, and receipt generation platform built with **Python**, **Streamlit**, **Supabase PostgreSQL**, **SQLite**, **Altair**, **Google Gemini 2.5 Flash**, and the **NHTSA vPIC API**.

* **Dual-Engine Cloud & Local Persistence:** Connects to **Supabase PostgreSQL** (`psycopg2` over IPv4 Session Pooler) for real-time cross-device sync between iPhone and desktop, with automatic fallback to local **SQLite (`fleet_inventory.db`)** and one-click CSV backup exports.
* **iPhone Camera & Batch HEIC VIN Scanner:** Supports live mobile camera capture (`st.camera_input`) and multi-photo `.HEIC`/`.JPG`/`.PNG` uploads (`pillow-heif`), pairing **Gemini 2.5 Flash Vision** with the official **NHTSA vPIC Vehicle API** to decode and auto-save 17-character VINs.
* **Interactive Altair Visual Telemetry:** Displays executive KPIs (Total Fleet, Utilization %, Daily Run Rate, Open Contract Value) alongside interactive **Altair** donut and stacked bar charts breaking down fleet status, make distribution, and daily revenue potential.
* **Seamless Search, Check-In/Out & Printable Receipts:** Instant filtering across full or partial VINs, license plates, makes/models, and active renters, plus automated return-date calculations and print/PDF-ready **ABOSI CAR RENTALS** customer rental receipts.

### 🥂 Fointein AI Cigar Sommelier & Digital Humidor (`mobile_cigar_app.py` & `fointein_flet.py`)
A cross-platform AI cigar recognition, tasting journal, and cloud-synced digital humidor built with **Python**, **Streamlit**, **Flet**, **Supabase PostgreSQL**, **SQLite**, **Pillow / pillow-heif**, and **Google Gemini 2.5 Flash Vision**.

* **Multimodal Cigar Band & Wrapper Telemetry:** Extracts brand, blend, origin, **Shape / Vitola**, **Wrapper Color**, wrapper/binder/filler leaves, body strength (`0–100`), tasting notes, lounge pairings, and **Est. Retail Price** directly from camera snaps or `.HEIC` uploads.
* **Persistent Cloud & Local Digital Humidor:** Dual-engine **Supabase PostgreSQL** + **SQLite (`fointein_humidor.db`)** inventory tracking stick counts (`+1` / `-1 Smoked`), **1–5 Star Ratings**, personal lounge notes, and one-click CSV ledger export.
* **AI Sommelier "Pick From My Humidor" Engine:** Recommends the ideal in-stock cigar from your personal collection based on your drink pairing and available smoke window.

### 📊 Agile PI & Sprint Capacity Command (`capacity_planner.py`)
A SAFe Program Increment (PI) and 2-week sprint capacity planning platform built with **Python**, **Streamlit**, **SQLite3**, and **Altair**, modeled around a single-source-of-truth calculation engine.

* **Single-Source-of-Truth Calculation Engine:** One deterministic Python rollup engine feeds both the **Team Executive Dashboard** and the **Individual Capacity Breakdown**, guaranteeing identical utilization, bandwidth, and overload metrics across all views.
* **4-PI × 6-Sprint (Wed → Tue) Agile Cadence:** Generates and edits 24 two-week sprints across 4 Program Increments (`FY27`+), cutting cleanly across calendar year boundaries with an interactive `st.data_editor` schedule manager.
* **Separated US Federal Holidays & Personal PTO:** Automatically computes observed US Federal Holidays per sprint window and deducts them independently from Personal PTO and ceremony overhead, complete with live **What-If PTO & Scope Simulation** sliders and CSV exports.

### 📅 Agile Scrum Ceremony Auto-Scheduler (`scrum_scheduler.py`)
A holiday-aware Scrum ceremony generator and RFC-5545 `.ics` calendar invite builder built with **Python**, **Streamlit**, and **SQLite3**, directly integrated with the `FY27` 4-PI × 6-Sprint (Wed → Tue) cadence.

* **Holiday-Aware Ceremony Mapping:** Automatically schedules Sprint Planning (Day 1 Wed), Daily Stand-Ups (weekdays), Backlog Refinement (Week 1 Mon & Week 2 Thu), Sprint Review, and Sprint Retrospective while shifting events around US Federal Holidays.
* **Single-Sprint & Full-PI Generation:** Generates schedules for either an active 2-week sprint or an entire 6-sprint Program Increment in one click.
* **RFC-5545 `.ics` & `.CSV` Exports:** Outputs universal `.ics` calendar bundles (Outlook, Apple Calendar, Google Calendar) with custom timezones, Teams/Zoom links, and attendee lists.

### 🧠 Local AI Second Brain & Hybrid RAG Knowledge Vault (`second_brain.py`)
A local-first personal knowledge vault and Retrieval-Augmented Generation (RAG) engine built with **Python**, **Streamlit**, **SQLite3 (`FTS5`)**, **NumPy**, **`pypdf`**, **`python-docx`**, and **Google Gemini (`gemini-embedding-001` + `gemini-3.5-flash-lite`)**.

* **Hybrid Search Engine (Vector + Keyword):** Combines 50-chunk batched semantic vector cosine similarity (`gemini-embedding-001` embeddings stored in `second_brain.db`) with **SQLite FTS5** BM25 full-text search and core-token `AND` ranking for high-precision retrieval.
* **Sentence-Boundary Chunking & Neighbor Stitching:** Splits PDFs, Word documents (`.docx`), Markdown/text files, and notes cleanly at sentence boundaries and stitches adjacent chunks (`cidx - 1`, `cidx + 1`) so multi-step procedures are never cut off.
* **Grounded Citations & Transparent RAG Audit:** Synthesizes structured answers strictly from retrieved passages with `[Source: Title, Chunk #X]` citations and expandable chunk-level similarity scorecards.
