import flet as ft
import socket, subprocess, re, time, os
from concurrent.futures import ThreadPoolExecutor

try:
    from google import genai
except ImportError:
    genai = None

HIGH_RISK_PORTS = {
    21: ("FTP", "High", "Disable plain-text FTP; migrate to SFTP/SSH."),
    22: ("SSH", "Medium", "Enforce SSH key-only auth and disable password login."),
    23: ("Telnet", "Critical", "Disable Telnet immediately; traffic is unencrypted."),
    80: ("HTTP Admin", "Medium", "Verify router/IoT admin panel uses strong credentials & HTTPS."),
    443: ("HTTPS Web", "Low", "Ensure firmware and TLS certificates are up to date."),
    445: ("SMB Share", "High", "Block SMB from untrusted devices; disable SMBv1."),
    554: ("RTSP Camera", "High", "Change default IP camera stream credentials & isolate on IoT VLAN."),
    3389: ("RDP", "Critical", "Disable external RDP; tunnel over WireGuard/Tailscale VPN."),
    5000: ("UPnP / AirPlay", "Medium", "Disable UPnP on router to prevent automatic port forwarding."),
    5900: ("VNC Remote", "Critical", "Tunnel VNC over SSH or disable unencrypted remote desktop."),
    8080: ("HTTP Proxy/Admin", "Medium", "Restrict local web management interfaces to admin devices.")
}

def get_local_prefix():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ".".join(ip.split(".")[:3])
    except Exception:
        return "192.168.1"

def wake_and_discover(prefix):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setblocking(False)
    for i in range(1, 255):
        try:
            sock.sendto(b"", (f"{prefix}.{i}", 9))
        except Exception:
            pass
    sock.close()
    time.sleep(0.35)
    hosts = {}
    try:
        arp_out = subprocess.check_output(["arp", "-na"], text=True)
        for line in arp_out.splitlines():
            m = re.search(r"\((\d+\.\d+\.\d+\.\d+)\)\s+at\s+([0-9a-fA-F:]+)", line)
            if m:
                ip, mac = m.group(1), m.group(2)
                if ip.startswith(prefix + ".") and not ip.endswith(".255") and mac != "(incomplete)":
                    hosts[ip] = f"Device ({mac.upper()})"
    except Exception:
        pass
    return hosts

def scan_host(item):
    ip, hostname = item
    def check_p(port):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.12)
                return port if s.connect_ex((ip, port)) == 0 else None
        except Exception:
            return None
    with ThreadPoolExecutor(max_workers=11) as pex:
        open_ports = [pt for pt in pex.map(check_p, HIGH_RISK_PORTS.keys()) if pt is not None]
    return {"ip": ip, "hostname": hostname, "ports": sorted(open_ports)}
def main(page: ft.Page):
    page.title = "CyberGuard AI • Flet Material 3 Edition"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#090D16"
    page.window.width = 1040
    page.window.height = 720
    page.padding = 20

    discovered_hosts = []
    kpi_hosts = ft.Text("0", size=28, weight=ft.FontWeight.BOLD, color="#38BDF8")
    kpi_ports = ft.Text("0", size=28, weight=ft.FontWeight.BOLD, color="#F59E0B")
    kpi_crit = ft.Text("0", size=28, weight=ft.FontWeight.BOLD, color="#EF4444")
    status_text = ft.Text("Ready to audit local subnet.", color="#94A3B8", size=13)
    progress_bar = ft.ProgressBar(width=400, color="#38BDF8", bgcolor="#1E293B", visible=False)
    hosts_list = ft.ListView(expand=True, spacing=10, padding=5)
    inspector_title = ft.Text("Select a Discovered Host", size=18, weight=ft.FontWeight.BOLD, color="#38BDF8")
    inspector_body = ft.Column([ft.Text("Click any host card on the left to inspect open TCP ports and remediation playbooks.", color="#94A3B8")], scroll=ft.ScrollMode.AUTO, expand=True, spacing=8)
    ai_output = ft.Text("Run a subnet scan, then click [AI SOC Briefing] for an executive threat assessment.", color="#CBD5E1", size=13, selectable=True)

    def inspect_host(host):
        inspector_title.value = f"{host['ip']} • {host['hostname']}"
        inspector_body.controls.clear()
        if not host["ports"]:
            inspector_body.controls.append(ft.Container(bgcolor="#064E3B", border_radius=10, padding=12, content=ft.Text("No high-risk TCP ports exposed on this device.", color="#6EE7B7", size=13)))
        for p in host["ports"]:
            svc, sev, fix = HIGH_RISK_PORTS.get(p, ("Service", "Medium", "Review firewall rules."))
            sev_color = "#EF4444" if sev == "Critical" else ("#F59E0B" if sev == "High" else "#38BDF8")
            inspector_body.controls.append(ft.Container(bgcolor="#131C2E", border=ft.Border.all(1, "#1E293B"), border_radius=10, padding=12, content=ft.Column([ft.Row([ft.Text(f"Port {p}/TCP • {svc}", weight=ft.FontWeight.BOLD, size=14, color="#F8FAFC"), ft.Container(bgcolor=sev_color, border_radius=6, padding=ft.Padding.symmetric(horizontal=8, vertical=2), content=ft.Text(sev.upper(), size=11, weight=ft.FontWeight.BOLD, color="#090D16"))], alignment=ft.MainAxisAlignment.SPACE_BETWEEN), ft.Text(f"Remediation: {fix}", size=12, color="#CBD5E1")], spacing=4)))
        page.update()

    def build_host_card(host):
        has_crit = any(HIGH_RISK_PORTS[p][1] == "Critical" for p in host["ports"])
        accent = "#EF4444" if has_crit else ("#F59E0B" if host["ports"] else "#10B981")
        port_chips = [ft.Container(bgcolor="#1E293B", border_radius=6, padding=ft.Padding.symmetric(horizontal=8, vertical=3), content=ft.Text(f"{p} ({HIGH_RISK_PORTS[p][0]})", size=11, color="#38BDF8")) for p in host["ports"]] or [ft.Text("0 high-risk ports open", size=11, color="#6EE7B7")]
        return ft.Container(bgcolor="#111827", border=ft.Border.all(1, "#1F2937"), border_radius=12, padding=14, ink=True, on_click=lambda e, h=host: inspect_host(h), content=ft.Column([ft.Row([ft.Row([ft.Icon(ft.Icons.ROUTER, color=accent, size=20), ft.Column([ft.Text(host["ip"], weight=ft.FontWeight.BOLD, size=15, color="#F8FAFC"), ft.Text(host["hostname"], size=12, color="#94A3B8")], spacing=1)]), ft.Icon(ft.Icons.CHEVRON_RIGHT, color="#64748B")], alignment=ft.MainAxisAlignment.SPACE_BETWEEN), ft.Row(port_chips, wrap=True, spacing=6)], spacing=8))

    def start_scan(e):
        btn_scan.disabled = True
        progress_bar.visible = True
        hosts_list.controls.clear()
        discovered_hosts.clear()
        prefix = get_local_prefix()
        status_text.value = f"Sweeping {prefix}.1 – {prefix}.254..."
        page.update()
        def worker():
            t0 = time.time()
            host_map = wake_and_discover(prefix) or {f"{prefix}.1": "Gateway Router"}
            sorted_items = sorted(host_map.items(), key=lambda x: int(x[0].split(".")[-1]))
            with ThreadPoolExecutor(max_workers=25) as ex:
                for res in ex.map(scan_host, sorted_items):
                    if res:
                        discovered_hosts.append(res)
                        hosts_list.controls.append(build_host_card(res))
            kpi_hosts.value = str(len(discovered_hosts))
            kpi_ports.value = str(sum(len(h["ports"]) for h in discovered_hosts))
            kpi_crit.value = str(sum(1 for h in discovered_hosts for p in h["ports"] if HIGH_RISK_PORTS[p][1] == "Critical"))
            elapsed = round(time.time() - t0, 1)
            btn_scan.disabled = False
            progress_bar.visible = False
            status_text.value = f"Scan complete in {elapsed}s • {len(discovered_hosts)} live devices discovered."
            page.update()
        page.run_thread(worker)

    def run_ai_briefing(e):
        if not discovered_hosts:
            ai_output.value = "Run a subnet scan first so Gemini has live findings to analyze."
            page.update()
            return
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if not api_key or genai is None:
            ai_output.value = "Missing GEMINI_API_KEY in ~/.zshrc."
            page.update()
            return
        btn_ai.disabled = True
        ai_output.value = "Generating executive SOC analyst briefing..."
        page.update()
        def worker():
            try:
                client = genai.Client(api_key=api_key)
                models = [m.name.replace("models/", "") for m in client.models.list() if "gemini" in m.name.lower() and not any(x in m.name.lower() for x in ["audio", "tts", "embedding", "vision-001", "aqa", "imagen", "veo"])]
                models.sort(key=lambda x: (0 if "flash" in x else (1 if "lite" in x else 2), x))
                summary_data = "\n".join([f"- {h['ip']} ({h['hostname']}): ports {h['ports']}" for h in discovered_hosts])
                prompt = f"You are a Senior SOC Analyst. Provide a concise 4-bullet executive risk assessment and top remediation priority for these subnet findings:\n{summary_data}"
                ans = ""
                for m_name in models:
                    try:
                        res = client.models.generate_content(model=m_name, contents=prompt)
                        if res and res.text:
                            ans = res.text.strip()
                            break
                    except Exception:
                        continue
                ai_output.value = ans or "Models temporarily busy."
            except Exception as ex:
                ai_output.value = f"AI Error: {ex}"
            btn_ai.disabled = False
            page.update()
        page.run_thread(worker)

    def kpi_card(title, val_ctrl):
        return ft.Container(expand=True, bgcolor="#111827", border=ft.Border.all(1, "#1F2937"), border_radius=12, padding=14, content=ft.Column([ft.Text(title, size=11, weight=ft.FontWeight.BOLD, color="#94A3B8"), val_ctrl], spacing=4))

    btn_scan = ft.FilledButton("Scan Local Subnet", icon=ft.Icons.RADAR, bgcolor="#0284C7", color="#FFFFFF", on_click=start_scan)
    btn_ai = ft.FilledButton("AI SOC Briefing", icon=ft.Icons.AUTO_AWESOME, bgcolor="#1E293B", color="#38BDF8", on_click=run_ai_briefing)
    header = ft.Row([ft.Row([ft.Icon(ft.Icons.SHIELD, color="#38BDF8", size=32), ft.Column([ft.Text("CyberGuard AI • Flet Material 3", size=22, weight=ft.FontWeight.BOLD, color="#F8FAFC"), status_text], spacing=2)]), ft.Row([btn_scan, btn_ai], spacing=10)], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
    kpi_row = ft.Row([kpi_card("EXPOSED HOSTS", kpi_hosts), kpi_card("OPEN TCP PORTS", kpi_ports), kpi_card("CRITICAL FINDINGS", kpi_crit)], spacing=14)
    main_split = ft.Row([ft.Container(expand=1, bgcolor="#0D1320", border=ft.Border.all(1, "#1E293B"), border_radius=14, padding=14, content=ft.Column([ft.Text("Discovered Network Hosts", size=16, weight=ft.FontWeight.BOLD, color="#F8FAFC"), hosts_list], expand=True)), ft.Container(expand=1, bgcolor="#0D1320", border=ft.Border.all(1, "#1E293B"), border_radius=14, padding=14, content=ft.Column([inspector_title, ft.Divider(color="#1E293B"), inspector_body, ft.Divider(color="#1E293B"), ft.Text("Gemini SOC Analyst Briefing", size=14, weight=ft.FontWeight.BOLD, color="#38BDF8"), ft.Container(bgcolor="#111827", border_radius=8, padding=10, content=ai_output)], expand=True, spacing=8))], expand=True, spacing=14)
    page.add(header, progress_bar, kpi_row, main_split)

ft.run(main)
