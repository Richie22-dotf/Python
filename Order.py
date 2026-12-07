import datetime
from zoneinfo import ZoneInfo
import os
import re
import subprocess
import traceback
import flet as ft
from docx import Document
from docx.shared import Inches, Pt
from google import genai

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
ORDER_TYPES = ["WARNORD", "PLANORD", "OPORD", "TASKORD", "FRAGORD"]

DOCTRINE_GUIDANCE = {
    "WARNORD": "WARNORD: Issued early to maximize subordinate preparation time. Specify initial timeline, movement/recon guidance, and earliest time of move.",
    "PLANORD": "PLANORD: Directs subordinate units to begin planning ahead of a formal OPORD. Focuses on mission parameters and planning timeline.",
    "OPORD": "OPORD: Complete 5-paragraph directive (ATP 5-0 / FM 6-0) issued to execute a coordinated mission.",
    "TASKORD": "TASKORD: Directs specific assigned tasks and reporting requirements to subordinate elements.",
    "FRAGORD": "FRAGORD: Abbreviated change to an existing OPORD. Only include changed sections; mark unchanged paragraphs as NO CHANGE.",
}

OFFLINE_HTML_TEMPLATE = (
    '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">'
    '<title>Mission Command Order</title>'
    '<style>body{font-family:"Courier New",monospace;padding:36px;max-width:850px;'
    'margin:auto;line-height:1.5}.toolbar{margin-bottom:20px}'
    '@media print{.toolbar{display:none}}button{padding:8px 14px;margin-right:8px;cursor:pointer}</style>'
    '</head><body><div class="toolbar"><button onclick="window.print()">Print / Save PDF</button></div>'
    '<pre style="white-space:pre-wrap;font-family:inherit">{order_text}</pre></body></html>'
)

def now_dtg() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%d%H%MZ%b%y").upper()

def main(page: ft.Page):
    try:
        page.title = "Mission Command Order Suite (Offline + Gemini AI)"
        page.theme_mode = ft.ThemeMode.DARK
        page.padding = 20
        page.scroll = ft.ScrollMode.AUTO

        selected_type = ft.Dropdown(label="Order Type", value="WARNORD", width=180, options=[ft.dropdown.Option(t) for t in ORDER_TYPES])
        classification = ft.Dropdown(
            label="Classification",
            value="UNCLASSIFIED // FOR TRAINING USE ONLY",
            width=310,
            options=[
                ft.dropdown.Option("UNCLASSIFIED // FOR TRAINING USE ONLY"),
                ft.dropdown.Option("UNCLASSIFIED"),
                ft.dropdown.Option("CUI // CONTROLLED UNCLASSIFIED"),
            ],
        )
        order_num = ft.TextField(label="Order No.", value="01-26", width=130)
        dtg = ft.TextField(label="DTG", value=now_dtg(), width=170)
        hq = ft.TextField(label="Issuing HQ", value="1ST JOINT CYBER OPERATIONS DETACHMENT", expand=True)
        op_name = ft.TextField(label="Operation / Exercise", value="EX CYBER VANGUARD", expand=True)

        refs = ft.TextField(label="References", value="a. Higher HQ OPORD 26-04\nb. Unit Tactical SOP", multiline=True, min_lines=2)
        tz = ft.TextField(label="Time Zone", value="ZULU (Z) / LOCAL (R)")
        task_org = ft.TextField(label="Task Organization", value="- HQ Element\n- Alpha Team (Defense / IR)\n- Bravo Team (Network & Threat Hunt)", multiline=True, min_lines=2)

        sit_area = ft.TextField(label="1a. Area of Interest / Ops", value="Assigned network enclave, garrison CP, and training range.", multiline=True, min_lines=2)
        sit_enemy = ft.TextField(label="1b. Threat / Adversary", value="Adversary reconnaissance and credential-harvesting cells active within sector.", multiline=True, min_lines=2)
        sit_friendly = ft.TextField(label="1c. Friendly Forces", value="Higher HQ conducts theater defensive ops; adjacent units maintain perimeter and COMSEC.", multiline=True, min_lines=2)
        sit_attach = ft.TextField(label="1d. Attachments / Detachments", value="None unless specified in Task Organization.", multiline=True, min_lines=2)

        mission = ft.TextField(label="2. MISSION (Who, What, When, Where, Why)", value="1st Joint Cyber Operations Detachment conducts defensive network hardening and threat hunting NLT 080800ZDEC26 within Sector Alpha in order to preserve C2 continuity.", multiline=True, min_lines=2)
        cmd_intent = ft.TextField(label="3a. Commander's Intent (Purpose, Key Tasks, End State)", value="Purpose: Deny adversary lateral movement.\nKey Tasks: (1) Validate telemetry; (2) Remediate exposures; (3) Maintain 24/7 watch.\nEnd State: Enclaves hardened and continuous C2 established.", multiline=True, min_lines=3)
        conops = ft.TextField(label="3b. Concept of Operations", value="Phase I (Prep): Conduct PCC/PCIs and verify comms.\nPhase II (Execution): Deploy teams and execute defensive sweep.\nPhase III (Consolidation): Submit AAR and transition to steady-state watch.", multiline=True, min_lines=3)
        sub_tasks = ft.TextField(label="3c. Tasks to Subordinate Units (5 Ws: Who, What, When, Where, Why)", value="(1) Alpha Team (Who) hardens boundary firewalls (What) NLT 081200ZDEC26 (When) at Enclave A (Where) in order to block unauthorized external access (Why).\n(2) Bravo Team (Who) conducts active endpoint threat hunting (What) beginning 080800ZDEC26 (When) across Sector Alpha workstations (Where) in order to detect and eradicate adversary persistence (Why).", multiline=True, min_lines=3)
        coord_inst = ft.TextField(label="3d. Coordinating Instructions (Timeline, CCIR, Risk)", value="- Earliest Time of Move: 080600ZDEC26.\n- CCIR: Confirmed intrusion or loss of primary C2.\n- Risk: Obtain CDR approval prior to isolating production nodes.", multiline=True, min_lines=2)
        sustainment = ft.TextField(label="4. SUSTAINMENT (Logistics, Personnel, HSS)", value="a. Logistics: Class I/III/IX via HQ S-4.\nb. Personnel: Daily PERSTAT due NLT 1800L.\nc. HSS: Role 1 aid station at Bldg 104.", multiline=True, min_lines=2)
        command_field = ft.TextField(label="5a. Command (Location & Succession)", value="1. Location of CDR: Main CP (Bldg 100).\n2. Succession: Detachment CDR, OIC Alpha, OIC Bravo.", multiline=True, min_lines=2)
        signal_field = ft.TextField(label="5b. Signal (PACE Plan & Acknowledge)", value="1. PACE: P-Encrypted Chat; A-VoIP; C-SATCOM; E-HF/Runner.\n2. Acknowledge receipt immediately.", multiline=True, min_lines=2)
        cdr_sig = ft.TextField(label="Commander Signature", value="J. DOE, MAJ, USAF/USA, Commanding", expand=True)
        auth_block = ft.TextField(label="Authentication / Distro", value="S-3 / Operations Officer | Distro: A", expand=True)

        rough_notes = ft.TextField(label="Gemini AI Scratchpad (Paste rough notes to auto-draft full doctrinal order)", multiline=True, min_lines=3)
        api_key_input = ft.TextField(label="Gemini API Key (leave blank if set in environment)", value=GEMINI_API_KEY, password=True, can_reveal_password=True)
        doctrine_banner = ft.Text(DOCTRINE_GUIDANCE["WARNORD"], color=ft.Colors.CYAN_300, size=13)
        preview_box = ft.TextField(label="Formatted Military Order Preview", multiline=True, min_lines=26, text_style=ft.TextStyle(font_family="Courier New", size=13))
        status_text = ft.Text("", color=ft.Colors.GREEN_300)
        audit_output = ft.Container(
            visible=False,
            bgcolor=ft.Colors.BLUE_GREY_900,
            border_radius=8,
            padding=12,
            content=ft.Text("", size=13, selectable=True),
        )
        def build_order_text() -> str:
            cls = classification.value or "UNCLASSIFIED"
            num = order_num.value.strip() or "01-26"
            return (
                f"{cls}\n\nCopy ___ of ___ Copies\n{hq.value.strip().upper()}\nDTG: {dtg.value.strip()}\n"
                f"Message Reference No.: {num}\n\n{selected_type.value} {num} ({op_name.value.strip().upper()})\n\n"
                f"References:\n{refs.value.strip()}\n\nTime Zone Used Throughout the Order: {tz.value.strip()}\n\n"
                f"Task Organization:\n{task_org.value.strip()}\n\n1. SITUATION.\n"
                f"   a. Area of Interest / Operations.\n{sit_area.value.strip()}\n"
                f"   b. Enemy / Threat Forces.\n{sit_enemy.value.strip()}\n"
                f"   c. Friendly Forces.\n{sit_friendly.value.strip()}\n"
                f"   d. Attachments and Detachments.\n{sit_attach.value.strip()}\n\n"
                f"2. MISSION.\n{mission.value.strip()}\n\n3. EXECUTION.\n"
                f"   a. Commander's Intent.\n{cmd_intent.value.strip()}\n"
                f"   b. Concept of Operations.\n{conops.value.strip()}\n"
                f"   c. Tasks to Subordinate Units.\n{sub_tasks.value.strip()}\n"
                f"   d. Coordinating Instructions.\n{coord_inst.value.strip()}\n\n"
                f"4. SUSTAINMENT.\n{sustainment.value.strip()}\n\n5. COMMAND AND SIGNAL.\n"
                f"   a. Command.\n{command_field.value.strip()}\n"
                f"   b. Signal.\n{signal_field.value.strip()}\n\n"
                f"ACKNOWLEDGE:\n\n{cdr_sig.value.strip()}\n\nOFFICIAL:\n{auth_block.value.strip()}\n\n{cls}"
            )

        def refresh_preview(e=None):
            doctrine_banner.value = DOCTRINE_GUIDANCE.get(selected_type.value, "")
            preview_box.value = build_order_text()
            page.update()

        def parse_and_load_order(raw_text: str):
            def extract_block(start_pat, end_pats):
                m_start = re.search(start_pat, raw_text, re.MULTILINE)
                if not m_start:
                    return None
                sub = raw_text[m_start.end():]
                end_idx = len(sub)
                for ep in end_pats:
                    m_end = re.search(ep, sub, re.MULTILINE)
                    if m_end and m_end.start() < end_idx:
                        end_idx = m_end.start()
                return sub[:end_idx].strip()

            lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
            for i, line in enumerate(lines):
                if line.startswith("Copy ") and i + 1 < len(lines):
                    hq.value = lines[i + 1]
                if line.startswith("DTG:"):
                    dtg.value = line.replace("DTG:", "").strip()
                m_hdr = re.match(r"^(WARNORD|PLANORD|OPORD|TASKORD|FRAGORD)\s+([^\s(]+)(?:\s*\(([^)]+)\))?", line)
                if m_hdr:
                    selected_type.value = m_hdr.group(1)
                    order_num.value = m_hdr.group(2)
                    if m_hdr.group(3):
                        op_name.value = m_hdr.group(3)

            mapping = [
                (refs, r"^References:\s*", [r"^Time Zone Used Throughout"]),
                (tz, r"^Time Zone Used Throughout the Order:\s*", [r"^Task Organization:"]),
                (task_org, r"^Task Organization:\s*", [r"^1\.\s*SITUATION\."]),
                (sit_area, r"^\s*a\.\s*Area of Interest / Operations\.\s*", [r"^\s*b\.\s*Enemy"]),
                (sit_enemy, r"^\s*b\.\s*Enemy / Threat Forces\.\s*", [r"^\s*c\.\s*Friendly"]),
                (sit_friendly, r"^\s*c\.\s*Friendly Forces\.\s*", [r"^\s*d\.\s*Attachments"]),
                (sit_attach, r"^\s*d\.\s*Attachments and Detachments\.\s*", [r"^2\.\s*MISSION\."]),
                (mission, r"^2\.\s*MISSION\.\s*", [r"^3\.\s*EXECUTION\."]),
                (cmd_intent, r"^\s*a\.\s*Commander's Intent\.\s*", [r"^\s*b\.\s*Concept of Operations"]),
                (conops, r"^\s*b\.\s*Concept of Operations\.\s*", [r"^\s*c\.\s*Tasks to Subordinate"]),
                (sub_tasks, r"^\s*c\.\s*Tasks to Subordinate Units\.\s*", [r"^\s*d\.\s*Coordinating Instructions"]),
                (coord_inst, r"^\s*d\.\s*Coordinating Instructions\.\s*", [r"^4\.\s*SUSTAINMENT\."]),
                (sustainment, r"^4\.\s*SUSTAINMENT\.\s*", [r"^5\.\s*COMMAND AND SIGNAL\."]),
                (command_field, r"^\s*a\.\s*Command\.\s*", [r"^\s*b\.\s*Signal\."]),
                (signal_field, r"^\s*b\.\s*Signal\.\s*", [r"^ACKNOWLEDGE:"]),
                (cdr_sig, r"^ACKNOWLEDGE:\s*", [r"^OFFICIAL:"]),
                (auth_block, r"^OFFICIAL:\s*", [r"^(UNCLASSIFIED|CUI)"]),
            ]
            for ctrl, s_pat, e_pats in mapping:
                val = extract_block(s_pat, e_pats)
                if val is not None:
                    ctrl.value = val

            doctrine_banner.value = DOCTRINE_GUIDANCE.get(selected_type.value, "")
            preview_box.value = raw_text.strip()

        def load_saved_order(e):
            try:
                import tkinter as tk
                from tkinter import filedialog
                root = tk.Tk()
                root.withdraw()
                root.attributes("-topmost", True)
                file_path = filedialog.askopenfilename(
                    title="Select a saved Mission Command Order (.txt)",
                    initialdir=os.path.dirname(os.path.abspath(__file__)),
                    filetypes=[("Text Orders", "*.txt"), ("All Files", "*.*")],
                )
                root.destroy()
                if not file_path:
                    return
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read()
                parse_and_load_order(content)
                status_text.value = f"Loaded {os.path.basename(file_path)}! Click 'FRAGORD No-Change' to issue a fragmentary update."
                status_text.color = ft.Colors.GREEN_300
            except Exception as ex:
                status_text.value = f"Load error: {ex}"
                status_text.color = ft.Colors.RED_300
            page.update()

        def apply_fragord(e):
            selected_type.value = "FRAGORD"
            for field in [sit_area, sit_enemy, sit_friendly, sit_attach, sustainment, command_field]:
                field.value = "NO CHANGE."
            signal_field.value = "NO CHANGE. Acknowledge receipt."
            refresh_preview()
            status_text.value = "Applied FRAGORD 'NO CHANGE' template."
            status_text.color = ft.Colors.GREEN_300
            page.update()

        def run_doctrinal_audit(e):
            text = preview_box.value
            upper_text = text.upper()
            checks = [
                ("DTG Present (Z/L)", "DTG:" in upper_text and any(z in upper_text for z in ["Z", "L"])),
                ("5 Paragraphs (1-5)", all(p in upper_text for p in ["1. SITUATION", "2. MISSION", "3. EXECUTION", "4. SUSTAINMENT", "5. COMMAND AND SIGNAL"])),
                ("Para 2 Mission 5 Ws (Why / 'in order to')", "IN ORDER TO" in mission.value.upper() or "TO " in mission.value.upper()),
                ("Para 3c Subordinate Tasks 5 Ws (When & Why)", ("IN ORDER TO" in sub_tasks.value.upper() and any(t in sub_tasks.value.upper() for t in ["NLT", "NET", "Z", "L"])) or ("NO CHANGE" in upper_text and selected_type.value == "FRAGORD")),
                ("Commander's Intent (Purpose / Key Tasks / End State)", all(k in upper_text for k in ["PURPOSE", "KEY TASKS", "END STATE"]) or ("NO CHANGE" in upper_text and selected_type.value == "FRAGORD")),
                ("PACE Communications Plan", "PACE" in upper_text or ("NO CHANGE" in upper_text and selected_type.value == "FRAGORD")),
                ("Acknowledgment & Signature Block", "ACKNOWLEDGE" in upper_text and len(cdr_sig.value.strip()) > 3),
            ]
            lines = [f"DOCTRINAL AUDIT ({selected_type.value} {order_num.value.strip()}):"]
            passed = 0
            for label, ok in checks:
                if ok:
                    passed += 1
                    lines.append(f"  [PASS] {label}")
                else:
                    lines.append(f"  [FLAG] Missing or incomplete: {label}")
            lines.append(f"Score: {passed}/{len(checks)} ATP 5-0 / FM 6-0 checks passed.")
            audit_output.content.value = "\n".join(lines)
            audit_output.visible = True
            page.update()

        def export_all_formats(e):
            base_dir = os.path.dirname(os.path.abspath(__file__))
            os.makedirs(base_dir, exist_ok=True)
            stem = f"{selected_type.value}_{order_num.value.strip()}"
            txt_path = os.path.join(base_dir, f"{stem}.txt")
            html_path = os.path.join(base_dir, "mission_orders.html")
            docx_path = os.path.join(base_dir, f"{stem}.docx")
            text = preview_box.value

            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(text)
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(OFFLINE_HTML_TEMPLATE.replace("{order_text}", text))

            doc = Document()
            for section in doc.sections:
                section.top_margin = Inches(0.8)
                section.bottom_margin = Inches(0.8)
                section.left_margin = Inches(0.85)
                section.right_margin = Inches(0.85)
            for line in text.splitlines():
                p = doc.add_paragraph()
                p.paragraph_format.space_after = Pt(2)
                run = p.add_run(line)
                run.font.name = "Courier New"
                run.font.size = Pt(10.5)
                if any(line.startswith(h) for h in ["1. SITUATION", "2. MISSION", "3. EXECUTION", "4. SUSTAINMENT", "5. COMMAND", "UNCLASSIFIED", "CUI", selected_type.value]):
                    run.bold = True
            doc.save(docx_path)

            status_text.value = f"Exported .DOCX, .TXT, and Offline .HTML to {base_dir}/ ({stem}.docx)"
            status_text.color = ft.Colors.GREEN_300
            page.update()

        def generate_with_gemini(e):
            key = api_key_input.value.strip()
            if not key or not rough_notes.value.strip():
                status_text.value = "Enter both a Gemini API Key and rough notes first."
                status_text.color = ft.Colors.AMBER_300
                page.update()
                return
            status_text.value = "Drafting order with Gemini..."
            status_text.color = ft.Colors.CYAN_300
            page.update()
            try:
                client = genai.Client(api_key=key)
                prompt = (
                    f"Draft an unclassified training {selected_type.value} strictly following ATP 5-0 / FM 6-0 5-paragraph format "
                    f"(DTG {dtg.value}, HQ {hq.value}, Operation {op_name.value}, Task Org, 1. Situation, 2. Mission with 5 Ws, "
                    f"3. Execution with Commander's Intent [Purpose, Key Tasks, End State] AND every task in 3c. Tasks to Subordinate Units written with full 5 Ws [Who, What, When, Where, and Why using 'in order to'], 4. Sustainment, 5. Command & Signal with PACE). "
                    f"If FRAGORD, mark unchanged paragraphs as NO CHANGE.\n\nNotes:\n{rough_notes.value.strip()}"
                )
                resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
                preview_box.value = resp.text.strip()
                status_text.value = "Gemini draft complete! Run Doctrinal Audit or Export .DOCX/.TXT/.HTML."
                status_text.color = ft.Colors.GREEN_300
            except Exception as ex:
                status_text.value = f"Gemini error: {ex}"
                status_text.color = ft.Colors.RED_300
            page.update()

        for ctrl in [selected_type, classification, order_num, dtg, hq, op_name, refs, tz, task_org, sit_area, sit_enemy, sit_friendly, sit_attach, mission, cmd_intent, conops, sub_tasks, coord_inst, sustainment, command_field, signal_field, cdr_sig, auth_block]:
            ctrl.on_change = refresh_preview

        left_col = ft.Column(expand=True, controls=[
            ft.Text("1. Offline Structured Builder (ATP 5-0 / FM 6-0)", size=18, weight=ft.FontWeight.BOLD),
            doctrine_banner,
            ft.Row([selected_type, classification, order_num, dtg], wrap=True),
            ft.Row([hq, op_name]),
            ft.Row([refs, tz]),
            task_org,
            ft.Divider(),
            ft.Row([sit_area, sit_enemy]),
            ft.Row([sit_friendly, sit_attach]),
            mission, cmd_intent, conops, sub_tasks, coord_inst, sustainment,
            ft.Row([command_field, signal_field]),
            ft.Row([cdr_sig, auth_block]),
        ])

        # --- ZULU / LOCAL DTG & H-HOUR TIMELINE CALCULATOR ---
        local_tz = ZoneInfo("America/New_York")
        default_local_str = datetime.datetime.now(local_tz).strftime("%Y-%m-%d %H:%M")
        local_time_in = ft.TextField(label="Local Time (YYYY-MM-DD HH:MM)", value=default_local_str, width=210)
        zulu_dtg_in = ft.TextField(label="Zulu DTG (DDHHMMZMONYY)", value=now_dtg(), width=195)
        calc_status = ft.Text("Timezone: America/New_York (EST/EDT) <-> UTC (Z)", size=12, color=ft.Colors.CYAN_200)

        def local_to_zulu(e=None):
            try:
                naive = datetime.datetime.strptime(local_time_in.value.strip(), "%Y-%m-%d %H:%M")
                aware_local = naive.replace(tzinfo=local_tz)
                aware_utc = aware_local.astimezone(datetime.timezone.utc)
                zulu_dtg_in.value = aware_utc.strftime("%d%H%MZ%b%y").upper()
                calc_status.value = f"{aware_local.strftime('%Y-%m-%d %H:%M %Z')}  ==>  {zulu_dtg_in.value}"
                calc_status.color = ft.Colors.GREEN_300
            except Exception as ex:
                calc_status.value = f"Format error (use YYYY-MM-DD HH:MM): {ex}"
                calc_status.color = ft.Colors.AMBER_300
            page.update()

        def zulu_to_local(e=None):
            try:
                s = zulu_dtg_in.value.strip().upper().replace("Z", "")
                dt_utc = datetime.datetime.strptime(s, "%d%H%M%b%y").replace(tzinfo=datetime.timezone.utc)
                dt_loc = dt_utc.astimezone(local_tz)
                local_time_in.value = dt_loc.strftime("%Y-%m-%d %H:%M")
                calc_status.value = f"{zulu_dtg_in.value.strip().upper()}  ==>  {dt_loc.strftime('%Y-%m-%d %H:%M %Z')}"
                calc_status.color = ft.Colors.GREEN_300
            except Exception as ex:
                calc_status.value = f"DTG format error (use DDHHMMZMONYY): {ex}"
                calc_status.color = ft.Colors.AMBER_300
            page.update()

        def apply_dtg_to_order(e):
            dtg.value = zulu_dtg_in.value.strip().upper()
            refresh_preview()
            status_text.value = f"Updated Order DTG to {dtg.value}"
            status_text.color = ft.Colors.GREEN_300
            page.update()

        def insert_hh_timeline(e):
            try:
                s = zulu_dtg_in.value.strip().upper().replace("Z", "")
                h_utc = datetime.datetime.strptime(s, "%d%H%M%b%y").replace(tzinfo=datetime.timezone.utc)
                milestones = [
                    (-24, "Issue WARNORD / Initiate Troop Leading Procedures"),
                    (-12, "Complete OPORD Brief & Subordinate Backbriefs"),
                    (-4,  "Conduct PCC/PCIs & PACE Communications Check"),
                    (-1,  "Earliest Time of Move / Positioning Complete"),
                    (0,   "H-HOUR: Commence Primary Mission Execution"),
                    (4,   "Submit Initial SITREP / AAR Roll-Up to HQ"),
                ]
                lines = ["\n- Synchronized Mission Timeline (Zulu / Local):"]
                for offset, label in milestones:
                    t_u = h_utc + datetime.timedelta(hours=offset)
                    t_l = t_u.astimezone(local_tz)
                    tag = f"H{offset:+d}h" if offset != 0 else "H-HOUR"
                    lines.append(f"  * {tag:<6} | {t_u.strftime('%d%H%MZ%b%y').upper()} ({t_l.strftime('%H:%M %Z')}): {label}")
                coord_inst.value = coord_inst.value.rstrip() + "\n" + "\n".join(lines)
                refresh_preview()
                status_text.value = "Inserted H-Hour backward-planning timeline into Para 3d!"
                status_text.color = ft.Colors.GREEN_300
            except Exception as ex:
                status_text.value = f"Enter valid H-Hour Zulu DTG first: {ex}"
                status_text.color = ft.Colors.AMBER_300
            page.update()

        dtg_calc_card = ft.Container(
            bgcolor=ft.Colors.BLUE_GREY_900,
            border_radius=8,
            padding=12,
            content=ft.Column([
                ft.Text("Zulu / Local DTG & H-Hour Timeline Calculator", weight=ft.FontWeight.BOLD, size=14, color=ft.Colors.CYAN_300),
                ft.Row([local_time_in, zulu_dtg_in], wrap=True),
                calc_status,
                ft.Row([
                    ft.OutlinedButton("Local -> Zulu", on_click=local_to_zulu),
                    ft.OutlinedButton("Zulu -> Local", on_click=zulu_to_local),
                    ft.OutlinedButton("Set Order DTG", on_click=apply_dtg_to_order),
                    ft.OutlinedButton("Insert H-Hour Timeline (Para 3d)", icon=ft.Icons.SCHEDULE, on_click=insert_hh_timeline),
                ], wrap=True),
            ], spacing=8),
        )

        right_col = ft.Column(expand=True, controls=[
            ft.Text("2. Gemini AI Co-Pilot, Audit & Export", size=18, weight=ft.FontWeight.BOLD),
            dtg_calc_card,
            api_key_input,
            rough_notes,
            ft.Row([
                ft.Button("Draft with Gemini AI", icon=ft.Icons.AUTO_AWESOME, on_click=generate_with_gemini),
                ft.OutlinedButton("Doctrinal Audit", icon=ft.Icons.FACT_CHECK, on_click=run_doctrinal_audit),
                ft.OutlinedButton("Load Saved Order (.TXT)", icon=ft.Icons.FOLDER_OPEN, on_click=load_saved_order),
                ft.OutlinedButton("FRAGORD No-Change", on_click=apply_fragord),
                ft.OutlinedButton("Export .DOCX / .TXT / .HTML", icon=ft.Icons.SAVE, on_click=export_all_formats),
            ], wrap=True),
            status_text,
            audit_output,
            preview_box,
        ])

        page.add(ft.Row([left_col, right_col], vertical_alignment=ft.CrossAxisAlignment.START, spacing=24))
        refresh_preview()
    except Exception:
        page.add(ft.Text(traceback.format_exc(), color=ft.Colors.RED_300, selectable=True))

if __name__ == "__main__":
    ft.run(main)
