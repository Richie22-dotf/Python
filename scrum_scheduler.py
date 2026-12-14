if __name__=="__main__":
    import os, sys
    if not os.environ.get("ST_LAUNCHED"):
        os.environ["ST_LAUNCHED"]="1"
        from streamlit.web import cli as c
        sys.argv=["streamlit","run",__file__,"--server.address","127.0.0.1"]
        sys.exit(c.main())

import datetime
import os
import sqlite3
import uuid
import pandas as pd
import streamlit as st

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "capacity_planner.db")

st.set_page_config(page_title="Agile Scrum Ceremony Auto-Scheduler", page_icon="📅", layout="wide")

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute(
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
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS federal_holidays (
            holiday_date TEXT PRIMARY KEY,
            holiday_name TEXT NOT NULL,
            hours REAL DEFAULT 8.0
        )
        """
    )
    conn.commit()
    return conn

def ensure_cadence():
    conn = get_conn()
    if conn.execute("SELECT COUNT(*) FROM sprints").fetchone()[0] == 0:
        cur = datetime.date(2026, 12, 16)
        for pi_idx in range(1, 5):
            pi_name = f"FY27 • PI {pi_idx}"
            for sp_idx in range(1, 7):
                s_end = cur + datetime.timedelta(days=13)
                code = f"FY27 PI{pi_idx}-S{sp_idx} ({cur.strftime('%b %d')}–{s_end.strftime('%b %d')})"
                conn.execute(
                    "INSERT OR IGNORE INTO sprints (pi_name, sprint_code, start_date, end_date, base_sprint_hrs) VALUES (?, ?, ?, ?, 80.0)",
                    (pi_name, code, cur.strftime("%Y-%m-%d"), s_end.strftime("%Y-%m-%d")),
                )
                cur = s_end + datetime.timedelta(days=1)
        conn.commit()
    conn.close()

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

    # Build all sprint workdays (Mon-Fri excluding Federal Holidays)
    workdays = []
    cur = s_start
    while cur <= s_end:
        if cur.weekday() < 5 and cur not in holidays_set:
            workdays.append(cur)
        cur += datetime.timedelta(days=1)

    events = []

    def add_event(ev_date: datetime.date, name: str, start_t: datetime.time, dur_mins: int, agenda: str, note: str = ""):
        dt_start = datetime.datetime.combine(ev_date, start_t)
        dt_end = dt_start + datetime.timedelta(minutes=dur_mins)
        events.append({
            "Sprint": sp_code,
            "Date": ev_date.strftime("%Y-%m-%d"),
            "Day": ev_date.strftime("%a"),
            "Ceremony": name,
            "Start": dt_start.strftime("%I:%M %p"),
            "End": dt_end.strftime("%I:%M %p"),
            "Duration (min)": dur_mins,
            "Scheduling Note": note or "Standard cadence",
            "dt_start": dt_start,
            "dt_end": dt_end,
            "agenda": agenda,
        })

    # 1. Sprint Planning (Day 1 Wed, shifts forward if holiday)
    plan_day = next_workday(s_start, s_end, holidays_set, step=1)
    plan_note = f"Auto-shifted from {s_start} ({holidays_map[s_start]})" if plan_day != s_start else "Sprint Day 1 (Wed)"
    add_event(
        plan_day,
        f"Sprint Planning — {sp_code}",
        cfg["plan_time"],
        cfg["plan_dur"],
        "Review Sprint Goal, capacity availability, top-ranked backlog items, and commit sprint backlog.",
        plan_note,
    )

    # 2. Daily Stand-Up (DSU) across all non-holiday sprint workdays
    for wd in workdays:
        if cfg["skip_dsu_on_planning"] and wd == plan_day:
            continue
        add_event(
            wd,
            f"Daily Stand-Up (DSU) — {sp_code}",
            cfg["dsu_time"],
            cfg["dsu_dur"],
            "15-min sync: Progress toward Sprint Goal, today's plan, and active blockers.",
            "Weekday sync (Holidays auto-skipped)",
        )

    # 3. Backlog Refinement (Sprint Day 5 = Monday & Sprint Day 8 = Thursday, holiday-shifted)
    ref1_target = s_start + datetime.timedelta(days=5)  # Monday of Week 1
    ref1_day = next_workday(ref1_target, s_end, holidays_set, step=1)
    ref1_note = f"Auto-shifted from {ref1_target} ({holidays_map[ref1_target]})" if ref1_day != ref1_target else "Week 1 Refinement (Mon)"
    add_event(
        ref1_day,
        f"Backlog Refinement #1 — {sp_code}",
        cfg["ref_time"],
        cfg["ref_dur"],
        "Clarify acceptance criteria, split stories, and estimate upcoming sprint candidates.",
        ref1_note,
    )

    ref2_target = s_start + datetime.timedelta(days=8)  # Thursday of Week 2
    ref2_day = next_workday(ref2_target, s_end, holidays_set, step=1)
    ref2_note = f"Auto-shifted from {ref2_target} ({holidays_map[ref2_target]})" if ref2_day != ref2_target else "Week 2 Refinement (Thu)"
    add_event(
        ref2_day,
        f"Backlog Refinement #2 — {sp_code}",
        cfg["ref_time"],
        cfg["ref_dur"],
        "Final readiness check on next sprint's top priority stories and dependencies.",
        ref2_note,
    )

    # 4. Sprint Review & Sprint Retrospective (Final Tuesday, shifts back to Monday if holiday)
    end_day = next_workday(s_end, s_start, holidays_set, step=-1)
    end_note = f"Auto-shifted from {s_end} ({holidays_map[s_end]})" if end_day != s_end else "Final Sprint Day (Tue)"
    add_event(
        end_day,
        f"Sprint Review / Demo — {sp_code}",
        cfg["rev_time"],
        cfg["rev_dur"],
        "Demonstrate completed increment to stakeholders and gather feedback.",
        end_note,
    )
    add_event(
        end_day,
        f"Sprint Retrospective — {sp_code}",
        cfg["retro_time"],
        cfg["retro_dur"],
        "Inspect team workflows, celebrate wins, and commit to 1–2 actionable improvements.",
        end_note,
    )

    events.sort(key=lambda x: x["dt_start"])
    return events

def build_ics_calendar(events: list[dict], tz_id: str, meeting_url: str, attendees_raw: str) -> str:
    attendees = [e.strip() for e in attendees_raw.split(",") if "@" in e]
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Agile Scrum Ceremony Auto-Scheduler//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for ev in events:
        dt_s = ev["dt_start"].strftime("%Y%m%dT%H%M%S")
        dt_e = ev["dt_end"].strftime("%Y%m%dT%H%M%S")
        desc = ev["agenda"]
        if meeting_url.strip():
            desc += f"\\nMeeting Link: {meeting_url.strip()}"
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uuid.uuid4()}@scrum-auto-scheduler",
            f"DTSTAMP:{now_utc}",
            f"DTSTART;TZID={tz_id}:{dt_s}",
            f"DTEND;TZID={tz_id}:{dt_e}",
            f"SUMMARY:{ev['Ceremony']}",
            f"DESCRIPTION:{desc}",
        ])
        if meeting_url.strip():
            lines.append(f"LOCATION:{meeting_url.strip()}")
        for att in attendees:
            lines.append(f"ATTENDEE;CN={att};RSVP=TRUE:mailto:{att}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
ensure_cadence()
conn = get_conn()
sprints_df = pd.read_sql_query("SELECT * FROM sprints ORDER BY start_date ASC", conn)
hol_df = pd.read_sql_query("SELECT * FROM federal_holidays ORDER BY holiday_date ASC", conn)
conn.close()

holidays_map = {datetime.date.fromisoformat(r["holiday_date"]): r["holiday_name"] for _, r in hol_df.iterrows()}

st.title("📅 Agile Scrum Ceremony Auto-Scheduler")
st.caption("Holiday-Aware 2-Week Sprint Ceremony Generator (Wed → Tue) • One-Click Outlook / Apple / Google `.ics` Export")

with st.sidebar:
    st.header("🗓️ Target Scope")
    pi_list = sprints_df["pi_name"].drop_duplicates().tolist()
    selected_pi = st.selectbox("Program Increment (PI)", pi_list)
    pi_sprints = sprints_df[sprints_df["pi_name"] == selected_pi]
    scope_mode = st.radio("Generate Schedule For:", ["Single 2-Week Sprint", "Entire 6-Sprint PI"], horizontal=False)
    selected_sprint = st.selectbox("Select 2-Week Sprint", pi_sprints["sprint_code"].tolist(), disabled=(scope_mode == "Entire 6-Sprint PI"))

    st.divider()
    st.header("🔗 Invite & Timezone")
    tz_id = st.selectbox("Timezone", ["America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "UTC"])
    meeting_url = st.text_input("Teams / Zoom Link", placeholder="https://microsoft.com...")
    attendees_raw = st.text_area("Team Emails (comma-separated)", placeholder="jordan@team.com, maya@team.com", height=70)

with st.expander("⚙️ Customize Ceremony Times & Durations", expanded=False):
    c1, c2, c3 = st.columns(3)
    dsu_time = c1.time_input("Daily Stand-Up (DSU) Time", value=datetime.time(9, 0))
    dsu_dur = c1.number_input("DSU Duration (min)", 10, 30, 15, step=5)
    skip_dsu_plan = c1.checkbox("Skip DSU on Sprint Planning Day", value=True)

    plan_time = c2.time_input("Sprint Planning Time (Wed)", value=datetime.time(9, 30))
    plan_dur = c2.number_input("Planning Duration (min)", 30, 240, 120, step=15)
    ref_time = c2.time_input("Backlog Refinement Time (Mon & Thu)", value=datetime.time(13, 0))
    ref_dur = c2.number_input("Refinement Duration (min)", 30, 120, 60, step=15)

    rev_time = c3.time_input("Sprint Review Time (Final Tue)", value=datetime.time(10, 0))
    rev_dur = c3.number_input("Review Duration (min)", 30, 120, 60, step=15)
    retro_time = c3.time_input("Sprint Retro Time (Final Tue)", value=datetime.time(14, 0))
    retro_dur = c3.number_input("Retro Duration (min)", 30, 120, 60, step=15)

cfg = {
    "dsu_time": dsu_time, "dsu_dur": int(dsu_dur), "skip_dsu_on_planning": skip_dsu_plan,
    "plan_time": plan_time, "plan_dur": int(plan_dur),
    "ref_time": ref_time, "ref_dur": int(ref_dur),
    "rev_time": rev_time, "rev_dur": int(rev_dur),
    "retro_time": retro_time, "retro_dur": int(retro_dur),
}

target_df = pi_sprints if scope_mode == "Entire 6-Sprint PI" else pi_sprints[pi_sprints["sprint_code"] == selected_sprint]
all_events = []
for _, s_row in target_df.iterrows():
    all_events.extend(generate_sprint_ceremonies(s_row, holidays_map, cfg))

events_df = pd.DataFrame(all_events)
shifted_count = sum(1 for e in all_events if "Auto-shifted" in e["Scheduling Note"])

k1, k2, k3, k4 = st.columns(4)
k1.metric("Ceremonies Scheduled", len(events_df))
k2.metric("Sprints Covered", len(target_df))
k3.metric("Total Ceremony Hrs", f"{round(events_df['Duration (min)'].sum() / 60.0, 1)} hrs")
k4.metric("Holiday Auto-Shifts", shifted_count)

if shifted_count > 0:
    st.info(f"🛡️ **Smart Holiday Protection Active:** {shifted_count} ceremony(s) automatically shifted around US Federal Holidays so no invites land on a holiday!")

st.markdown("### 📋 Generated Scrum Ceremony Schedule")
display_cols = ["Sprint", "Date", "Day", "Ceremony", "Start", "End", "Duration (min)", "Scheduling Note"]
st.dataframe(events_df[display_cols], use_container_width=True, hide_index=True)

ics_data = build_ics_calendar(all_events, tz_id, meeting_url, attendees_raw)
dl_name = f"{selected_pi.lower().replace(' ', '_').replace('•', '')}_scrum_ceremonies.ics" if scope_mode == "Entire 6-Sprint PI" else "sprint_scrum_ceremonies.ics"

b1, b2 = st.columns(2)
b1.download_button(
    "📅 Download .ICS Calendar Invites (Outlook / Apple / Google)",
    data=ics_data.encode("utf-8"),
    file_name=dl_name,
    mime="text/calendar",
    type="primary",
    use_container_width=True,
)
b2.download_button(
    "⬇️ Export Schedule Table (.CSV)",
    data=events_df[display_cols].to_csv(index=False).encode("utf-8"),
    file_name="scrum_ceremony_schedule.csv",
    mime="text/csv",
    use_container_width=True,
)
