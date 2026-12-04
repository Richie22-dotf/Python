import flet as ft
from PIL import Image
from pillow_heif import register_heif_opener
from pydantic import BaseModel
from typing import List
import subprocess, json, base64, io, os

try:
    from google import genai
except ImportError:
    genai = None

register_heif_opener()

class CigarProfile(BaseModel):
    brand_and_line: str
    origin: str
    wrapper: str
    binder: str
    filler: str
    strength: str
    tasting_notes: List[str]
    spirits_pairing: str
    coffee_tea_pairing: str
    wine_beer_pairing: str
    sommelier_verdict: str

def query_gemini(contents, schema=None):
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key or not genai:
        raise Exception("Missing GEMINI_API_KEY in ~/.zshrc")
    client = genai.Client(api_key=key)
    models = [m.name.replace("models/", "") for m in client.models.list() if "gemini" in m.name.lower() and not any(x in m.name.lower() for x in ["audio", "tts", "embedding", "vision-001", "aqa", "imagen", "veo"])]
    models.sort(key=lambda x: (0 if "flash" in x else (1 if "lite" in x else 2), x))
    cfg = {"response_mime_type": "application/json", "response_schema": schema} if schema else None
    for m_name in models:
        try:
            res = client.models.generate_content(model=m_name, contents=contents, config=cfg)
            if res and res.text:
                return res.text
        except Exception:
            continue
    raise Exception("AI models temporarily busy.")

def main(page: ft.Page):
    page.title = "Fointein AI Cigar Sommelier • Flet Material 3 Lounge"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#120B07"
    page.window.width = 1080
    page.window.height = 760
    page.padding = 22

    state = {"path": None, "cigar": "Medium-to-full bodied premium cigar"}
    status_lbl = ft.Text("Select a cigar photo to inspect the band, wrapper & 3-tier pairing flight.", color="#D6C7B2", size=13)
    progress = ft.ProgressBar(width=420, color="#D4AF37", bgcolor="#2A1B12", visible=False)
    img_preview = ft.Image(src="", width=260, height=210, fit="contain", visible=False, border_radius=12)
    placeholder_box = ft.Container(width=260, height=210, bgcolor="#1C110B", border=ft.Border.all(1, "#3E271A"), border_radius=12, alignment=ft.Alignment(0, 0), content=ft.Column([ft.Icon(ft.Icons.PHOTO_CAMERA_OUTLINED, color="#D4AF37", size=40), ft.Text("No Cigar Photo Loaded", color="#D6C7B2", size=13)], horizontal_alignment=ft.CrossAxisAlignment.CENTER, alignment=ft.MainAxisAlignment.CENTER, spacing=6))
    cigar_title = ft.Text("Awaiting Cigar Band Scan", size=20, weight=ft.FontWeight.BOLD, color="#D4AF37")
    cigar_meta = ft.Text("Country of Origin & Factory Heritage", size=13, color="#D6C7B2")
    strength_lbl = ft.Text("STRENGTH: PENDING", size=12, weight=ft.FontWeight.BOLD, color="#120B07")
    strength_badge = ft.Container(bgcolor="#D4AF37", border_radius=8, padding=ft.Padding.symmetric(horizontal=12, vertical=5), content=strength_lbl)
    wrapper_txt = ft.Text("—", size=13, weight=ft.FontWeight.BOLD, color="#F5E6CC")
    binder_txt = ft.Text("—", size=13, weight=ft.FontWeight.BOLD, color="#F5E6CC")
    filler_txt = ft.Text("—", size=13, weight=ft.FontWeight.BOLD, color="#F5E6CC")
    strength_card_txt = ft.Text("—", size=13, weight=ft.FontWeight.BOLD, color="#D4AF37")
    notes_row = ft.Row(wrap=True, spacing=6)
    spirits_txt = ft.Text("—", size=13, color="#F5E6CC")
    coffee_txt = ft.Text("—", size=13, color="#F5E6CC")
    wine_txt = ft.Text("—", size=13, color="#F5E6CC")
    verdict_txt = ft.Text("Upload a photo of any cigar band or wrapper leaf to unlock tobacco construction, strength, tasting notes, and pairings.", size=13, color="#E7D8C3")
    drink_input = ft.TextField(hint_text="e.g., Diplomatico Rum, Bourbon, Double Espresso...", bgcolor="#1C110B", border_color="#3E271A", focused_border_color="#D4AF37", color="#F5E6CC", expand=True, text_size=13)
    drink_result = ft.Text("Enter a drink from your bar or lounge to check pairing synergy.", size=13, color="#D6C7B2", selectable=True)

    def pick_photo(e):
        def worker():
            try:
                cmd = ["osascript", "-e", 'POSIX path of (choose file with prompt "Select Cigar Photo" of type {"public.image"})']
                fp = subprocess.check_output(cmd, text=True).strip()
                if not fp:
                    return
                state["path"] = fp
                im = Image.open(fp).convert("RGB")
                im.thumbnail((520, 420))
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=88)
                img_preview.src = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("utf-8")
                img_preview.visible = True
                placeholder_box.visible = False
                status_lbl.value = f"Loaded: {os.path.basename(fp)} • Ready to analyze."
                page.update()
            except Exception:
                pass
        page.run_thread(worker)

    def run_analysis(e):
        if not state["path"]:
            status_lbl.value = "Please pick a cigar photo first."
            page.update()
            return
        btn_analyze.disabled = True
        progress.visible = True
        status_lbl.value = "Master Sommelier inspecting band, wrapper leaf & crafting pairings..."
        page.update()
        def worker():
            try:
                im = Image.open(state["path"]).convert("RGB")
                im.thumbnail((1024, 1024))
                prompt = "Analyze this cigar photo as Master Cigar Sommelier for Fointein AI. Identify brand_and_line, origin (country/region), wrapper (leaf type & origin), binder (leaf origin), filler (tobacco blend), strength (Mild, Mild-Medium, Medium, Medium-Full, or Full), tasting_notes (4-5 notes), and curate a 3-tier pairing flight: spirits_pairing, coffee_tea_pairing, wine_beer_pairing, plus sommelier_verdict."
                data = json.loads(query_gemini([im, prompt], schema=CigarProfile))
                state["cigar"] = data.get("brand_and_line", "Premium Cigar")
                cigar_title.value = data.get("brand_and_line", "Identified Cigar")
                cigar_meta.value = f"Origin: {data.get('origin', 'Unknown')}"
                wrapper_txt.value = data.get("wrapper", "Unknown")
                binder_txt.value = data.get("binder", "Unknown")
                filler_txt.value = data.get("filler", "Unknown")
                st_val = data.get("strength", "Medium")
                strength_card_txt.value = st_val
                strength_lbl.value = f"STRENGTH: {st_val.upper()}"
                low_st = st_val.lower()
                if "full" in low_st:
                    strength_badge.bgcolor = "#EF4444"
                    strength_lbl.color = "#FFFFFF"
                elif "mild" in low_st:
                    strength_badge.bgcolor = "#10B981"
                    strength_lbl.color = "#090D16"
                else:
                    strength_badge.bgcolor = "#F59E0B"
                    strength_lbl.color = "#120B07"
                notes_row.controls = [ft.Container(bgcolor="#2A1B12", border=ft.Border.all(1, "#D4AF37"), border_radius=8, padding=ft.Padding.symmetric(horizontal=10, vertical=4), content=ft.Text(n, size=12, weight=ft.FontWeight.BOLD, color="#D4AF37")) for n in data.get("tasting_notes", [])]
                spirits_txt.value = data.get("spirits_pairing", "")
                coffee_txt.value = data.get("coffee_tea_pairing", "")
                wine_txt.value = data.get("wine_beer_pairing", "")
                verdict_txt.value = data.get("sommelier_verdict", "")
                status_lbl.value = "Sommelier analysis complete."
            except Exception as ex:
                status_lbl.value = f"Notice: {ex}"
            btn_analyze.disabled = False
            progress.visible = False
            page.update()
        page.run_thread(worker)

    def run_drink_match(e):
        drink = (drink_input.value or "").strip()
        if not drink:
            return
        btn_match.disabled = True
        drink_result.value = f"Evaluating synergy between {drink} and {state['cigar']}..."
        page.update()
        def worker():
            try:
                prompt = f"As Master Cigar Sommelier for Fointein AI, rate pairing '{drink}' with '{state['cigar']}' (1-10) and explain in 2 crisp sentences how the flavor profiles interact."
                drink_result.value = query_gemini([prompt]).strip()
            except Exception as ex:
                drink_result.value = f"Notice: {ex}"
            btn_match.disabled = False
            page.update()
        page.run_thread(worker)

    def pairing_tier(icon_name, title, body_ctrl):
        return ft.Container(expand=True, bgcolor="#1C110B", border=ft.Border.all(1, "#3E271A"), border_radius=12, padding=14, content=ft.Column([ft.Row([ft.Icon(icon_name, color="#D4AF37", size=18), ft.Text(title, size=13, weight=ft.FontWeight.BOLD, color="#D4AF37")], spacing=6), body_ctrl], spacing=6))

    btn_pick = ft.FilledButton("Select Cigar Photo", icon=ft.Icons.UPLOAD_FILE, bgcolor="#2A1B12", color="#D4AF37", on_click=pick_photo)
    btn_analyze = ft.FilledButton("Analyze Band & Pairings", icon=ft.Icons.AUTO_AWESOME, bgcolor="#D4AF37", color="#120B07", on_click=run_analysis)
    btn_match = ft.FilledButton("Match Drink", icon=ft.Icons.WINE_BAR, bgcolor="#D4AF37", color="#120B07", on_click=run_drink_match)
    header = ft.Row([ft.Row([ft.Icon(ft.Icons.WORKSPACE_PREMIUM, color="#D4AF37", size=34), ft.Column([ft.Text("FOINTEIN AI CIGAR SOMMELIER • FLET M3", size=22, weight=ft.FontWeight.BOLD, color="#D4AF37"), status_lbl], spacing=2)]), ft.Row([btn_pick, btn_analyze], spacing=10)], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
    lounge_crest = ft.Container(
        bgcolor="#24150D",
        border=ft.Border.all(1, "#D4AF37"),
        border_radius=12,
        padding=12,
        content=ft.Column([
            ft.Text("🥃   🍾   🍂   👑", size=26, text_align=ft.TextAlign.CENTER),
            ft.Text("PRIVATE HUMIDOR & SPIRITS LOUNGE", size=10, weight=ft.FontWeight.BOLD, color="#D4AF37", text_align=ft.TextAlign.CENTER),
        ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=4)
    )
    left_panel = ft.Container(width=300, bgcolor="#180F0A", border=ft.Border.all(1, "#3E271A"), border_radius=16, padding=16, content=ft.Column([lounge_crest, ft.Text("Cigar Band Preview", size=15, weight=ft.FontWeight.BOLD, color="#F5E6CC"), placeholder_box, img_preview, ft.Divider(color="#3E271A"), ft.Text("Pair My Drink", size=15, weight=ft.FontWeight.BOLD, color="#D4AF37"), drink_input, btn_match, ft.Container(bgcolor="#1C110B", border_radius=10, padding=10, content=drink_result)], spacing=10, scroll=ft.ScrollMode.AUTO))
    def leaf_card(label, val_ctrl):
        return ft.Container(expand=True, bgcolor="#1C110B", border=ft.Border.all(1, "#3E271A"), border_radius=10, padding=10, content=ft.Column([ft.Text(label, size=10, weight=ft.FontWeight.BOLD, color="#D4AF37"), val_ctrl], spacing=3))

    right_panel = ft.Container(
        expand=True, bgcolor="#180F0A", border=ft.Border.all(1, "#3E271A"), border_radius=16, padding=18,
        content=ft.Column([
            ft.Row([cigar_title, strength_badge], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            cigar_meta,
            ft.Row([
                leaf_card("WRAPPER LEAF", wrapper_txt),
                leaf_card("BINDER", binder_txt),
                leaf_card("FILLER BLEND", filler_txt),
            ], spacing=10),
            notes_row,
            ft.Divider(color="#3E271A"),
            ft.Text("3-Tier Sommelier Pairing Flight", size=15, weight=ft.FontWeight.BOLD, color="#F5E6CC"),
            ft.Row([
                pairing_tier(ft.Icons.LIQUOR, "AGED SPIRITS", spirits_txt),
                pairing_tier(ft.Icons.COFFEE, "COFFEE & TEA", coffee_txt),
                pairing_tier(ft.Icons.WINE_BAR, "WINE & CRAFT BEER", wine_txt),
            ], spacing=12),
            ft.Divider(color="#3E271A"),
            ft.Text("Master Sommelier Verdict", size=15, weight=ft.FontWeight.BOLD, color="#D4AF37"),
            ft.Container(bgcolor="#1C110B", border=ft.Border.all(1, "#3E271A"), border_radius=12, padding=14, content=verdict_txt)
        ], spacing=10, scroll=ft.ScrollMode.AUTO)
    )

    page.add(header, progress, ft.Row([left_panel, right_panel], expand=True, spacing=16))

ft.run(main)

