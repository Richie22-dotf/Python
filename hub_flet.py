import flet as ft
import subprocess, time, os

try:
    import psutil
except ImportError:
    psutil = None

BASE_DIR = "/Users/richardlung/Documents/Python"
PY = "/usr/local/bin/python3"

SYSTEMS = [
    ("Mission Command Orders", "ATP 5-0 / FM 6-0 WARNORD, OPORD, TASKORD & FRAGORD Suite", "Order.py", ft.Icons.MILITARY_TECH, "#22C55E", "desktop"),
    ("CyberGuard AI (Flet M3)", "1s ARP Subnet & Port Vulnerability Auditor", "cyber_guard_flet.py", ft.Icons.SHIELD, "#38BDF8", "desktop"),
    ("J.A.R.V.I.S. v2.1", "Native Gemini Audio Voice Desk Console", "jarvis_desk.py", ft.Icons.MIC, "#10B981", "desktop"),
    ("Network Command v2.1", "Live Packet Sniffer & Speed Diagnostics", "scanner.py", ft.Icons.RADAR, "#F59E0B", "desktop"),
    ("Global Market Streamer v2.0", "Live Sparklines, 24h Deltas & Price Alerts", "streamer.py", ft.Icons.SHOW_CHART, "#A855F7", "desktop"),
    ("Fointein Sommelier v2.0", "AI Cigar Band Vision & 3-Tier Pairing Flight", "fointein_flet.py", ft.Icons.WORKSPACE_PREMIUM, "#D4AF37", "desktop"),
    ("CloudGuard AI", "DevSecOps IaC, Dockerfile & Diagram Auditor", "cloud_auditor.py", ft.Icons.CLOUD_DONE, "#06B6D4", "streamlit"),
    ("Mac System Commander", "Process Monitor & Cache Purge Utility", "commander.py", ft.Icons.MEMORY, "#EC4899", "desktop"),
    ("Luxury Photo Flip-Clock", "Full-Screen macOS Desk Clock & Gallery", "clock.py", ft.Icons.ACCESS_TIME, "#94A3B8", "desktop"),
]
def main(page: ft.Page):
    page.title = "Master Command Hub • Flet Material 3 Edition"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#090D16"
    page.window.width = 960
    page.window.height = 740
    page.padding = 22

    status_lbl = ft.Text("All 8 command modules standing by.", color="#94A3B8", size=13)
    cpu_txt = ft.Text("--%", size=22, weight=ft.FontWeight.BOLD, color="#38BDF8")
    ram_txt = ft.Text("--%", size=22, weight=ft.FontWeight.BOLD, color="#10B981")
    clock_txt = ft.Text(time.strftime("%I:%M:%S %p"), size=22, weight=ft.FontWeight.BOLD, color="#F8FAFC")

    def launch_module(title, script, mode):
        path = os.path.join(BASE_DIR, script)
        if not os.path.exists(path):
            status_lbl.value = f"Missing file: {script}"
            status_lbl.color = "#EF4444"
            page.update()
            return
        env = os.environ.copy()
        if mode == "streamlit":
            subprocess.Popen([PY, "-m", "streamlit", "run", path], env=env)
        else:
            subprocess.Popen([PY, path], env=env)
        status_lbl.value = f"Launched {title} ({script})"
        status_lbl.color = "#10B981"
        page.update()

    def deploy_all(e):
        desktop_apps = [s for s in SYSTEMS if s[5] == "desktop" and s[2] != "clock.py"]
        for title, _, script, _, mode in [(x[0], x[1], x[2], x[3], x[5]) for x in desktop_apps]:
            path = os.path.join(BASE_DIR, script)
            if os.path.exists(path):
                subprocess.Popen([PY, path], env=os.environ.copy())
        status_lbl.value = f"Deployed all {len(desktop_apps)} desktop command consoles!"
        status_lbl.color = "#38BDF8"
        page.update()

    def telemetry_loop():
        while True:
            try:
                clock_txt.value = time.strftime("%I:%M:%S %p")
                if psutil:
                    cpu_txt.value = f"{psutil.cpu_percent(interval=None):.0f}%"
                    ram_txt.value = f"{psutil.virtual_memory().percent:.0f}%"
                page.update()
            except Exception:
                break
            time.sleep(1.5)

    def build_card(item):
        title, desc, script, icon_name, accent, mode = item
        badge_txt = "WEB APP" if mode == "streamlit" else "NATIVE"
        return ft.Container(
            bgcolor="#111827",
            border=ft.Border.all(1, "#1F2937"),
            border_radius=14,
            padding=16,
            ink=True,
            on_click=lambda e, t=title, s=script, m=mode: launch_module(t, s, m),
            content=ft.Row([
                ft.Row([
                    ft.Container(
                        bgcolor="#1E293B",
                        border_radius=10,
                        padding=10,
                        content=ft.Icon(icon_name, color=accent, size=24)
                    ),
                    ft.Column([
                        ft.Text(title, size=16, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                        ft.Text(desc, size=12, color="#94A3B8")
                    ], spacing=2)
                ], spacing=12),
                ft.Row([
                    ft.Container(
                        bgcolor="#1E293B",
                        border_radius=6,
                        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                        content=ft.Text(badge_txt, size=10, weight=ft.FontWeight.BOLD, color=accent)
                    ),
                    ft.Icon(ft.Icons.PLAY_ARROW_ROUNDED, color="#38BDF8", size=24)
                ], spacing=8)
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
        )

    def stat_box(label, ctrl):
        return ft.Container(
            expand=True,
            bgcolor="#111827",
            border=ft.Border.all(1, "#1F2937"),
            border_radius=12,
            padding=12,
            content=ft.Column([
                ft.Text(label, size=10, weight=ft.FontWeight.BOLD, color="#94A3B8"),
                ctrl
            ], spacing=2)
        )

    header = ft.Row([
        ft.Row([
            ft.Icon(ft.Icons.HUB, color="#38BDF8", size=34),
            ft.Column([
                ft.Text("MASTER COMMAND HUB • FLET M3", size=22, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                status_lbl
            ], spacing=2)
        ]),
        ft.FilledButton("Deploy Desktop Suite", icon=ft.Icons.ROCKET_LAUNCH, bgcolor="#0284C7", color="#FFFFFF", on_click=deploy_all)
    ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

    telemetry_row = ft.Row([
        stat_box("MACBOOK CPU LOAD", cpu_txt),
        stat_box("MEMORY UTILIZATION", ram_txt),
        stat_box("LOCAL SYSTEM TIME", clock_txt),
    ], spacing=14)

    grid = ft.ListView(
        controls=[build_card(s) for s in SYSTEMS],
        expand=True,
        spacing=10,
        padding=4
    )

    page.add(header, telemetry_row, grid)
    page.run_thread(telemetry_loop)

ft.run(main)
