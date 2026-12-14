if __name__ == "__main__":
    import os, sys
    if not os.environ.get("ST_LAUNCHED"):
        os.environ["ST_LAUNCHED"] = "1"
        from streamlit.web import cli as c
        sys.argv = ["streamlit", "run", __file__, "--server.address", "127.0.0.1"]
        sys.exit(c.main())

import datetime
import os
import sqlite3
import tomllib
import uuid
import altair as alt
import pandas as pd
import streamlit as st
from google import genai

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "capacity_planner.db")

st.set_page_config(page_title="Unified Agile PI & Scrum Suite", page_icon="🚀", layout="wide")

def get_gemini_key() -> str:
    val = ""
    try:
        if "GEMINI_API_KEY" in st.secrets:
            val = str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    if not val:
        local_toml = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
        if os.path.exists(local_toml):
            try:
                with open(local_toml, "rb") as f:
                    val = str(tomllib.load(f).get("GEMINI_API_KEY", "")).strip()
            except Exception:
                pass
    if not val:
        env_v = os.environ.get("GEMINI_API_KEY", "").strip()
        if env_v.startswith("AIza"):
            val = env_v
    return val.strip().strip("'").strip('"')

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS sprints (
            sprint_id INTEGER PRIMARY KEY AUTOINCREMENT,
            pi_name TEXT NOT NULL,
            sprint_code TEXT UNIQUE NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            base_sprint_hrs REAL DEFAULT 80.0
        )
        """
    )
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS federal_holidays (
            holiday_date TEXT PRIMARY KEY,
            holiday_name TEXT NOT NULL,
            hours REAL DEFAULT 8.0
        )
        """
    )
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS allocations (
            alloc_id INTEGER PRIMARY KEY AUTOINCREMENT,
            member_name TEXT NOT NULL,
            role TEXT DEFAULT 'Engineer',
            sprint TEXT NOT NULL,
            weekly_base_hrs REAL DEFAULT 80.0,
            pto_hrs REAL DEFAULT 0.0,
            meeting_overhead_pct REAL DEFAULT 15.0,
            project_name TEXT NOT NULL,
            allocated_hrs REAL DEFAULT 0.0,
            updated_at TEXT DEFAULT ''
        )
        """
    )
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS sprint_notes (
            note_id INTEGER PRIMARY KEY AUTOINCREMENT,
            sprint TEXT NOT NULL,
            note_type TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT DEFAULT ''
        )
        """
    )
    conn.commit()
    return conn

def compute_capacity_engine(raw_df: pd.DataFrame, holiday_hrs_in_sprint: float, extra_pto_sim: float = 0.0, scope_multiplier: float = 1.0):
    if raw_df.empty:
        return pd.DataFrame(), pd.DataFrame(), {"total_net": 0.0, "total_alloc": 0.0, "remaining": 0.0, "team_util_pct": 0.0}

    df = raw_df.copy()
    df["effective_allocated_hrs"] = (df["allocated_hrs"] * scope_multiplier).round(2)

    grouped = []
    for (member, role, sprint), grp in df.groupby(["member_name", "role", "sprint"], as_index=False):
        base_hrs = float(grp["weekly_base_hrs"].iloc[0])
        fed_holiday_hrs = float(holiday_hrs_in_sprint)
        personal_pto_hrs = float(grp["pto_hrs"].iloc[0]) + float(extra_pto_sim)
        overhead_pct = float(grp["meeting_overhead_pct"].iloc[0])

        available_after_leave = max(0.0, base_hrs - fed_holiday_hrs - personal_pto_hrs)
        overhead_hrs = round(available_after_leave * (overhead_pct / 100.0), 2)
        net_capacity_hrs = round(max(0.0, available_after_leave - overhead_hrs), 2)
        allocated_total = round(float(grp["effective_allocated_hrs"].sum()), 2)
        remaining_hrs = round(net_capacity_hrs - allocated_total, 2)
        util_pct = round((allocated_total / net_capacity_hrs * 100.0), 1) if net_capacity_hrs > 0 else (100.0 if allocated_total > 0 else 0.0)

        status = "🔴 Overallocated" if util_pct > 100.0 else ("🟢 Optimal" if util_pct >= 80.0 else "🟡 Available Bandwidth")
        grouped.append({
            "Member": member, "Role": role, "Sprint": sprint,
            "Base Hrs": base_hrs, "Holiday Hrs": fed_holiday_hrs, "Personal PTO": personal_pto_hrs,
            "Overhead Hrs": overhead_hrs, "Net Capacity": net_capacity_hrs,
            "Allocated Hrs": allocated_total, "Remaining Hrs": remaining_hrs,
            "Utilization %": util_pct, "Status": status,
        })

    indiv_df = pd.DataFrame(grouped).sort_values(by="Utilization %", ascending=False)
    total_net = round(float(indiv_df["Net Capacity"].sum()), 1)
    total_alloc = round(float(indiv_df["Allocated Hrs"].sum()), 1)
    remaining = round(total_net - total_alloc, 1)
    team_util_pct = round((total_alloc / total_net * 100.0), 1) if total_net > 0 else 0.0
    return df, indiv_df, {"total_net": total_net, "total_alloc": total_alloc, "remaining": remaining, "team_util_pct": team_util_pct}

def next_workday(d: datetime.date, end_limit: datetime.date, holidays: set[datetime.date], step: int = 1) -> datetime.date:
    cur = d
    while cur.weekday() >= 5 or cur in holidays:
        cur += datetime.timedelta(days=step)
        if (step > 0 and cur > end_limit) or (step < 0 and cur < end_limit):
            return d
    return cur

def generate_sprint_ceremonies(sprint_row: pd.Series, holidays_map: dict[datetime.date, str], cfg: dict) -> list[dict]:
    s_start = datetime.date.fromisoformat(str(sprint_row["start_date"]))
    s_end = datetime.date.fromisoformat(str(sprint_row["end_date"]))
    sp_code = str(sprint_row["sprint_code"])
    holidays_set = set(holidays_map.keys())

    workdays = []
    cur = s_start
    while cur <= s_end:
        if cur.weekday() < 5 and cur not in holidays_set:
            workdays.append(cur)
        cur += datetime.timedelta(days=1)

    events = []
    def add_ev(ev_date: datetime.date, name: str, start_t: datetime.time, dur_mins: int, agenda: str, note: str = ""):
        dt_s = datetime.datetime.combine(ev_date, start_t)
        dt_e = dt_s + datetime.timedelta(minutes=dur_mins)
        events.append({
            "Sprint": sp_code, "Date": ev_date.strftime("%Y-%m-%d"), "Day": ev_date.strftime("%a"),
            "Ceremony": name, "Start": dt_s.strftime("%I:%M %p"), "End": dt_e.strftime("%I:%M %p"),
            "Duration (min)": dur_mins, "Scheduling Note": note or "Standard cadence",
            "dt_start": dt_s, "dt_end": dt_e, "agenda": agenda,
        })

    plan_day = next_workday(s_start, s_end, holidays_set, step=1)
    add_ev(plan_day, f"Sprint Planning — {sp_code}", cfg["plan_time"], cfg["plan_dur"], "Review Sprint Goal, capacity, and commit sprint backlog.", f"Auto-shifted ({holidays_map[s_start]})" if plan_day != s_start else "Sprint Day 1 (Wed)")

    for wd in workdays:
        if cfg["skip_dsu_on_planning"] and wd == plan_day:
            continue
        add_ev(wd, f"Daily Stand-Up (DSU) — {sp_code}", cfg["dsu_time"], cfg["dsu_dur"], "15-min sync on Sprint Goal progress and blockers.", "Weekday sync (Holidays skipped)")

    ref1_t = s_start + datetime.timedelta(days=5)
    ref1_d = next_workday(ref1_t, s_end, holidays_set, step=1)
    add_ev(ref1_d, f"Backlog Refinement #1 — {sp_code}", cfg["ref_time"], cfg["ref_dur"], "Clarify acceptance criteria and estimate upcoming stories.", f"Auto-shifted ({holidays_map[ref1_t]})" if ref1_d != ref1_t else "Week 1 Refinement (Mon)")

    ref2_t = s_start + datetime.timedelta(days=8)
    ref2_d = next_workday(ref2_t, s_end, holidays_set, step=1)
    add_ev(ref2_d, f"Backlog Refinement #2 — {sp_code}", cfg["ref_time"], cfg["ref_dur"], "Final readiness check on next sprint's top stories.", f"Auto-shifted ({holidays_map[ref2_t]})" if ref2_d != ref2_t else "Week 2 Refinement (Thu)")

    end_d = next_workday(s_end, s_start, holidays_set, step=-1)
    end_note = f"Auto-shifted ({holidays_map[s_end]})" if end_d != s_end else "Final Sprint Day (Tue)"
    add_ev(end_d, f"Sprint Review / Demo — {sp_code}", cfg["rev_time"], cfg["rev_dur"], "Demo completed increment to stakeholders.", end_note)
    add_ev(end_d, f"Sprint Retrospective — {sp_code}", cfg["retro_time"], cfg["retro_dur"], "Inspect team workflows and commit to improvements.", end_note)

    events.sort(key=lambda x: x["dt_start"])
    return events

def build_ics_calendar(events: list[dict], tz_id: str, meeting_url: str, attendees_raw: str) -> str:
    attendees = [e.strip() for e in attendees_raw.split(",") if "@" in e]
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Unified Agile Suite//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH"]
    for ev in events:
        desc = ev["agenda"] + (f"\\nLink: {meeting_url.strip()}" if meeting_url.strip() else "")
        lines.extend([
            "BEGIN:VEVENT", f"UID:{uuid.uuid4()}@unified-agile-suite", f"DTSTAMP:{now_utc}",
            f"DTSTART;TZID={tz_id}:{ev['dt_start'].strftime('%Y%m%dT%H%M%S')}",
            f"DTEND;TZID={tz_id}:{ev['dt_end'].strftime('%Y%m%dT%H%M%S')}",
            f"SUMMARY:{ev['Ceremony']}", f"DESCRIPTION:{desc}",
        ])
        if meeting_url.strip():
            lines.append(f"LOCATION:{meeting_url.strip()}")
        for att in attendees:
            lines.append(f"ATTENDEE;CN={att};RSVP=TRUE:mailto:{att}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"

def _obs_dt(d: datetime.date) -> datetime.date:
    return d - datetime.timedelta(days=1) if d.weekday() == 5 else (d + datetime.timedelta(days=1) if d.weekday() == 6 else d)

def _nth_wd(y: int, m: int, wd: int, n: int) -> datetime.date:
    f = datetime.date(y, m, 1)
    return f + datetime.timedelta(days=(wd - f.weekday() + 7) % 7 + (n - 1) * 7)

def _last_wd(y: int, m: int, wd: int) -> datetime.date:
    nxt = datetime.date(y + 1, 1, 1) if m == 12 else datetime.date(y, m + 1, 1)
    ld = nxt - datetime.timedelta(days=1)
    return ld - datetime.timedelta(days=(ld.weekday() - wd + 7) % 7)

def ensure_seeded_suite():
    conn = get_conn()
    if conn.execute("SELECT COUNT(*) FROM sprints").fetchone()[0] == 0:
        cur = datetime.date(2026, 12, 16)
        for pi_idx in range(1, 5):
            pi_name = f"FY27 • PI {pi_idx}"
            for sp_idx in range(1, 7):
                s_end = cur + datetime.timedelta(days=13)
                code = f"FY27 PI{pi_idx}-S{sp_idx} ({cur.strftime('%b %d')}–{s_end.strftime('%b %d')})"
                conn.execute("INSERT OR IGNORE INTO sprints (pi_name, sprint_code, start_date, end_date, base_sprint_hrs) VALUES (?, ?, ?, ?, 80.0)", (pi_name, code, cur.strftime("%Y-%m-%d"), s_end.strftime("%Y-%m-%d")))
                cur = s_end + datetime.timedelta(days=1)
    if conn.execute("SELECT COUNT(*) FROM federal_holidays").fetchone()[0] == 0:
        years_to_load = (2026, 2027, 2028)
        for y in years_to_load:
            hols = [
                (_obs_dt(datetime.date(y, 1, 1)), "New Year's Day"),
                (_nth_wd(y, 1, 0, 3), "Martin Luther King Jr. Day"),
                (_nth_wd(y, 2, 0, 3), "Washington's Birthday / Presidents' Day"),
                (_last_wd(y, 5, 0), "Memorial Day"),
                (_obs_dt(datetime.date(y, 6, 19)), "Juneteenth National Independence Day"),
                (_obs_dt(datetime.date(y, 7, 4)), "Independence Day"),
                (_nth_wd(y, 9, 0, 1), "Labor Day"),
                (_nth_wd(y, 10, 0, 2), "Columbus Day / Indigenous Peoples' Day"),
                (_obs_dt(datetime.date(y, 11, 11)), "Veterans Day"),
                (_nth_wd(y, 11, 3, 4), "Thanksgiving Day"),
                (_obs_dt(datetime.date(y, 12, 25)), "Christmas Day"),
            ]
            for hd, hn in hols:
                if hd.weekday() < 5:
                    conn.execute("INSERT OR IGNORE INTO federal_holidays (holiday_date, holiday_name, hours) VALUES (?, ?, 8.0)", (hd.strftime("%Y-%m-%d"), hn))
    if conn.execute("SELECT COUNT(*) FROM allocations").fetchone()[0] == 0:
        sp1 = conn.execute("SELECT sprint_code FROM sprints ORDER BY start_date ASC LIMIT 1").fetchone()[0]
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        sample = [
            ("Jordan Vance", "Tech Lead", sp1, 80.0, 0.0, 20.0, "Core Platform API", 40.0, now),
            ("Jordan Vance", "Tech Lead", sp1, 80.0, 0.0, 20.0, "PI Planning & Architecture", 16.0, now),
            ("Maya Lin", "Senior Engineer", sp1, 80.0, 8.0, 15.0, "Core Platform API", 36.0, now),
            ("Maya Lin", "Senior Engineer", sp1, 80.0, 8.0, 15.0, "Telemetry Pipeline", 16.0, now),
            ("Devon Brooks", "Data Engineer", sp1, 80.0, 0.0, 10.0, "Telemetry Pipeline", 52.0, now),
            ("Elena Rostova", "Product Analyst", sp1, 80.0, 8.0, 15.0, "Executive Dashboard", 32.0, now),
        ]
        conn.executemany("INSERT INTO allocations (member_name, role, sprint, weekly_base_hrs, pto_hrs, meeting_overhead_pct, project_name, allocated_hrs, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", sample)
    conn.commit()
    conn.close()

ensure_seeded_suite()
conn = get_conn()
sprints_df = pd.read_sql_query("SELECT * FROM sprints ORDER BY start_date ASC", conn)
raw_df = pd.read_sql_query("SELECT * FROM allocations ORDER BY member_name, alloc_id", conn)
hol_df = pd.read_sql_query("SELECT * FROM federal_holidays ORDER BY holiday_date ASC", conn)
notes_df = pd.read_sql_query("SELECT * FROM sprint_notes ORDER BY note_id DESC", conn)
conn.close()

holidays_map = {datetime.date.fromisoformat(r["holiday_date"]): r["holiday_name"] for _, r in hol_df.iterrows()}

st.title("🚀 Unified Agile PI & Scrum Command Suite")
st.caption("Single-Source Capacity Engine • Holiday-Aware Scrum Auto-Scheduler • AI Sprint Review & Retro Briefer")

with st.sidebar:
    st.header("🗓️ Active PI & Sprint")
    pi_list = sprints_df["pi_name"].drop_duplicates().tolist()
    selected_pi = st.selectbox("Program Increment (PI)", pi_list)
    pi_sprints = sprints_df[sprints_df["pi_name"] == selected_pi]
    active_sprint = st.selectbox("2-Week Sprint (Wed → Tue)", pi_sprints["sprint_code"].tolist())
    sp_meta = pi_sprints[pi_sprints["sprint_code"] == active_sprint].iloc[0]
    st.info(f"**Window:** {sp_meta['start_date']} (Wed) → {sp_meta['end_date']} (Tue)\n\n**Base Sprint:** {sp_meta['base_sprint_hrs']} hrs")

    st.divider()
    st.header("🎛️ Capacity What-If")
    sim_pto = st.slider("Extra Personal PTO / Member", 0.0, 24.0, 0.0, step=4.0)
    sim_scope = st.slider("Scope Multiplier", 0.8, 1.4, 1.0, step=0.05)

sprint_hol_df = hol_df[(hol_df["holiday_date"] >= sp_meta["start_date"]) & (hol_df["holiday_date"] <= sp_meta["end_date"])]
hol_hrs_total = float(sprint_hol_df["hours"].sum()) if not sprint_hol_df.empty else 0.0

if not sprint_hol_df.empty:
    hol_names = ", ".join(f"{r['holiday_name']} ({r['holiday_date']})" for _, r in sprint_hol_df.iterrows())
    st.warning(f"🇺🇸 **Federal Holidays in {active_sprint}:** {hol_names} — Automatically deducted (**{hol_hrs_total} hrs**) from capacity & skipped in Scrum invites.")
else:
    st.success(f"📅 **0 Federal Holidays** in {active_sprint} ({sp_meta['start_date']} → {sp_meta['end_date']}).")

sprint_raw = raw_df[raw_df["sprint"] == active_sprint] if not raw_df.empty else raw_df
alloc_df, indiv_df, kpis = compute_capacity_engine(sprint_raw, holiday_hrs_in_sprint=hol_hrs_total, extra_pto_sim=sim_pto, scope_multiplier=sim_scope)

k1, k2, k3, k4 = st.columns(4)
k1.metric("Net Team Capacity", f"{kpis['total_net']} hrs")
k2.metric("Allocated Work", f"{kpis['total_alloc']} hrs")
k3.metric("Remaining Buffer", f"{kpis['remaining']} hrs")
k4.metric("Team Utilization", f"{kpis['team_util_pct']}%")

tab_cap, tab_scrum, tab_ai = st.tabs([
    "📊 Capacity & Roster Rollover",
    "📅 Scrum Ceremony Auto-Scheduler (.ICS)",
    "🤖 AI Sprint Review & Retro Briefer",
])

with tab_cap:
    if indiv_df.empty:
        st.info(f"No team allocations logged for **{active_sprint}** yet.")
        prior_sprints = [s for s in sprints_df["sprint_code"].tolist() if s in raw_df["sprint"].unique() and s != active_sprint]
        if prior_sprints:
            src_sp = st.selectbox("Copy Roster & Baseline Allocations From:", prior_sprints)
            if st.button("📋 Copy Prior Sprint Roster Into Active Sprint", type="primary"):
                conn = get_conn()
                now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
                rows_to_copy = raw_df[raw_df["sprint"] == src_sp]
                for _, r in rows_to_copy.iterrows():
                    conn.execute(
                        "INSERT INTO allocations (member_name, role, sprint, weekly_base_hrs, pto_hrs, meeting_overhead_pct, project_name, allocated_hrs, updated_at) VALUES (?, ?, ?, ?, 0.0, ?, ?, ?, ?)",
                        (r["member_name"], r["role"], active_sprint, float(sp_meta["base_sprint_hrs"]), r["meeting_overhead_pct"], r["project_name"], r["allocated_hrs"], now),
                    )
                conn.commit()
                conn.close()
                st.success(f"Copied {len(rows_to_copy)} allocations from {src_sp} into {active_sprint} (Personal PTO reset to 0h)!")
                st.rerun()
    else:
        c1, c2 = st.columns([1.4, 1])
        with c1:
            bar = alt.Chart(indiv_df).mark_bar(cornerRadiusTopRight=6, cornerRadiusBottomRight=6).encode(
                x=alt.X("Utilization %:Q", scale=alt.Scale(domain=[0, max(120, float(indiv_df["Utilization %"].max()) + 10)])),
                y=alt.Y("Member:N", sort="-x"),
                color=alt.Color("Status:N", scale=alt.Scale(domain=["🔴 Overallocated", "🟢 Optimal", "🟡 Available Bandwidth"], range=["#DC2626", "#16A34A", "#D97706"])),
                tooltip=["Member", "Role", "Base Hrs", "Holiday Hrs", "Personal PTO", "Net Capacity", "Allocated Hrs", "Remaining Hrs", "Utilization %"],
            ).properties(height=260)
            st.altair_chart(bar, use_container_width=True)
        with c2:
            proj_df = alloc_df.groupby("project_name", as_index=False)["effective_allocated_hrs"].sum()
            donut = alt.Chart(proj_df).mark_arc(innerRadius=50).encode(
                theta="effective_allocated_hrs:Q", color="project_name:N", tooltip=["project_name", "effective_allocated_hrs"]
            ).properties(height=260)
            st.altair_chart(donut, use_container_width=True)

        st.dataframe(indiv_df, use_container_width=True, hide_index=True)

        sel_m = st.selectbox("Inspect Individual Breakdown:", indiv_df["Member"].tolist())
        m_tasks = alloc_df[alloc_df["member_name"] == sel_m][["project_name", "effective_allocated_hrs"]]
        st.dataframe(m_tasks.rename(columns={"project_name": "Workstream", "effective_allocated_hrs": "Allocated Hrs"}), use_container_width=True, hide_index=True)

    with st.expander("➕ Add / Update Member Allocation or Personal PTO"):
        with st.form("unified_alloc_form"):
            f1, f2, f3, f4 = st.columns(4)
            m_name = f1.text_input("Member Name*")
            m_role = f2.text_input("Role", value="Engineer")
            m_pto = f3.number_input("Personal PTO (Hrs)", 0.0, 80.0, 0.0, step=4.0)
            m_ovh = f4.number_input("Overhead %", 0.0, 50.0, 15.0, step=5.0)
            f5, f6 = st.columns([2, 1])
            m_proj = f5.text_input("Workstream*")
            m_hrs = f6.number_input("Allocated Hrs*", 0.5, 100.0, 16.0, step=1.0)
            if st.form_submit_button("💾 Save Allocation", type="primary"):
                if m_name.strip() and m_proj.strip():
                    conn = get_conn()
                    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
                    conn.execute("UPDATE allocations SET role=?, pto_hrs=?, meeting_overhead_pct=? WHERE member_name=? AND sprint=?", (m_role.strip(), m_pto, m_ovh, m_name.strip(), active_sprint))
                    conn.execute("INSERT INTO allocations (member_name, role, sprint, weekly_base_hrs, pto_hrs, meeting_overhead_pct, project_name, allocated_hrs, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (m_name.strip(), m_role.strip(), active_sprint, float(sp_meta["base_sprint_hrs"]), m_pto, m_ovh, m_proj.strip(), m_hrs, now))
                    conn.commit()
                    conn.close()
                    st.rerun()

with tab_scrum:
    sc1, sc2, sc3 = st.columns(3)
    scope_mode = sc1.radio("Schedule Scope", ["Active 2-Week Sprint", "Entire 6-Sprint PI"], horizontal=True)
    tz_id = sc2.selectbox("Timezone", ["America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "UTC"])
    meeting_url = sc3.text_input("Teams / Zoom Link", placeholder="https://microsoft.com...")
    attendees_raw = st.text_input("Attendee Emails (comma-separated)", placeholder="jordan@team.com, maya@team.com")

    cfg = {
        "dsu_time": datetime.time(9, 0), "dsu_dur": 15, "skip_dsu_on_planning": True,
        "plan_time": datetime.time(9, 30), "plan_dur": 120,
        "ref_time": datetime.time(13, 0), "ref_dur": 60,
        "rev_time": datetime.time(10, 0), "rev_dur": 60,
        "retro_time": datetime.time(14, 0), "retro_dur": 60,
    }
    target_df = pi_sprints if scope_mode == "Entire 6-Sprint PI" else pi_sprints[pi_sprints["sprint_code"] == active_sprint]
    all_events = []
    for _, s_row in target_df.iterrows():
        all_events.extend(generate_sprint_ceremonies(s_row, holidays_map, cfg))

    ev_df = pd.DataFrame(all_events)
    cols = ["Sprint", "Date", "Day", "Ceremony", "Start", "End", "Duration (min)", "Scheduling Note"]
    st.dataframe(ev_df[cols], use_container_width=True, hide_index=True)

    ics_bytes = build_ics_calendar(all_events, tz_id, meeting_url, attendees_raw).encode("utf-8")
    st.download_button("📅 Download .ICS Calendar Invites (Outlook / Apple / Google)", data=ics_bytes, file_name="agile_scrum_ceremonies.ics", mime="text/calendar", type="primary", use_container_width=True)

with tab_ai:
    n_left, n_right = st.columns([1, 1.3])
    with n_left:
        st.markdown(f"#### Log Ceremony Notes ({active_sprint})")
        with st.form("log_note_form"):
            n_type = st.selectbox("Ceremony / Note Type", ["Daily Stand-Up / Blocker", "Sprint Review / Demo Highlight", "Sprint Retrospective Action", "Backlog Refinement Decision"])
            n_text = st.text_area("Quick Bullet Notes*", height=140, placeholder="e.g., Completed Core API v2 endpoints; blocked on QA sandbox credentials...")
            if st.form_submit_button("💾 Save Sprint Note", type="primary", use_container_width=True):
                if n_text.strip():
                    conn = get_conn()
                    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
                    conn.execute("INSERT INTO sprint_notes (sprint, note_type, content, created_at) VALUES (?, ?, ?, ?)", (active_sprint, n_type, n_text.strip(), now))
                    conn.commit()
                    conn.close()
                    st.rerun()

    with n_right:
        st.markdown("#### Saved Sprint Log & Executive AI Briefer")
