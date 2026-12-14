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
import altair as alt
import pandas as pd
import streamlit as st

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "capacity_planner.db")

st.set_page_config(page_title="Agile PI & Sprint Capacity Command", page_icon="📊", layout="wide")

# --- 1. US FEDERAL HOLIDAY ENGINE (OBSERVED WEEKDAY DATES) ---
def _observed_date(d: datetime.date) -> datetime.date:
    if d.weekday() == 5:  # Saturday -> Friday
        return d - datetime.timedelta(days=1)
    if d.weekday() == 6:  # Sunday -> Monday
        return d + datetime.timedelta(days=1)
    return d

def _nth_weekday(year: int, month: int, weekday: int, n: int) -> datetime.date:
    first = datetime.date(year, month, 1)
    offset = (weekday - first.weekday() + 7) % 7
    return first + datetime.timedelta(days=offset + (n - 1) * 7)

def _last_weekday(year: int, month: int, weekday: int) -> datetime.date:
    nxt = datetime.date(year + 1, 1, 1) if month == 12 else datetime.date(year, month + 1, 1)
    last_day = nxt - datetime.timedelta(days=1)
    offset = (last_day.weekday() - weekday + 7) % 7
    return last_day - datetime.timedelta(days=offset)

def get_us_federal_holidays(year: int) -> list[tuple[datetime.date, str]]:
    raw = [
        (_observed_date(datetime.date(year, 1, 1)), "New Year's Day"),
        (_nth_weekday(year, 1, 0, 3), "Martin Luther King Jr. Day"),
        (_nth_weekday(year, 2, 0, 3), "Washington's Birthday / Presidents' Day"),
        (_last_weekday(year, 5, 0), "Memorial Day"),
        (_observed_date(datetime.date(year, 6, 19)), "Juneteenth National Independence Day"),
        (_observed_date(datetime.date(year, 7, 4)), "Independence Day"),
        (_nth_weekday(year, 9, 0, 1), "Labor Day"),
        (_nth_weekday(year, 10, 0, 2), "Columbus Day / Indigenous Peoples' Day"),
        (_observed_date(datetime.date(year, 11, 11)), "Veterans Day"),
        (_nth_weekday(year, 11, 3, 4), "Thanksgiving Day"),
        (_observed_date(datetime.date(year, 12, 25)), "Christmas Day"),
    ]
    return raw

# --- 2. SQLITE3 PERSISTENCE & 4-PI x 6-SPRINT (WED -> TUE) CADENCE ---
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
    # Migrate legacy 40h sample data if old schema existed without sprints table
    conn.commit()
    return conn

def generate_pi_cadence(anchor_wednesday: datetime.date, cycle_label: str = "FY26"):
    """Generates 4 PIs x 6 two-week sprints (24 sprints = 336 days), every sprint Wed -> Tue."""
    conn = get_conn()
    cur = anchor_wednesday
    for pi_idx in range(1, 5):
        pi_name = f"{cycle_label} • PI {pi_idx}"
        for sp_idx in range(1, 7):
            s_start = cur
            s_end = cur + datetime.timedelta(days=13)  # Wed -> Tue (14 calendar days, 10 workdays)
            code = f"{cycle_label} PI{pi_idx}-S{sp_idx} ({s_start.strftime('%b %d')}–{s_end.strftime('%b %d')})"
            conn.execute(
                """
                INSERT OR IGNORE INTO sprints (pi_name, sprint_code, start_date, end_date, base_sprint_hrs)
                VALUES (?, ?, ?, ?, 80.0)
                """,
                (pi_name, code, s_start.strftime("%Y-%m-%d"), s_end.strftime("%Y-%m-%d")),
            )
            cur = s_end + datetime.timedelta(days=1)  # Next Wednesday
    conn.commit()
    conn.close()

def sync_federal_holidays_for_years(years: list[int]):
    conn = get_conn()
    for y in years:
        for h_date, h_name in get_us_federal_holidays(y):
            if h_date.weekday() < 5:
                conn.execute(
                    "INSERT OR IGNORE INTO federal_holidays (holiday_date, holiday_name, hours) VALUES (?, ?, 8.0)",
                    (h_date.strftime("%Y-%m-%d"), h_name),
                )
    conn.commit()
    conn.close()

def seed_if_empty():
    conn = get_conn()
    sp_count = conn.execute("SELECT COUNT(*) FROM sprints").fetchone()[0]
    conn.close()
    if sp_count == 0:
        # Wed Dec 31, 2025 -> Tue Dec 15, 2026 gives an exact even 24-sprint (4 PIs x 6 sprints) Wed-Tue year!
        generate_pi_cadence(datetime.date(2026, 12, 16), "FY27")
        sync_federal_holidays_for_years([2026, 2027, 2028])

    conn = get_conn()
    first_sprint = conn.execute("SELECT sprint_code FROM sprints ORDER BY start_date ASC LIMIT 1").fetchone()[0]
    # Check if allocations has valid sprint_code rows
    valid_allocs = conn.execute("SELECT COUNT(*) FROM allocations WHERE sprint IN (SELECT sprint_code FROM sprints)").fetchone()[0]
    if valid_allocs == 0:
        conn.execute("DELETE FROM allocations")
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        sample = [
            ("Jordan Vance", "Tech Lead", first_sprint, 80.0, 0.0, 20.0, "Core Platform API", 40.0, now),
            ("Jordan Vance", "Tech Lead", first_sprint, 80.0, 0.0, 20.0, "PI Planning & Architecture", 16.0, now),
            ("Maya Lin", "Senior Engineer", first_sprint, 80.0, 8.0, 15.0, "Core Platform API", 36.0, now),
            ("Maya Lin", "Senior Engineer", first_sprint, 80.0, 8.0, 15.0, "Telemetry Pipeline", 16.0, now),
            ("Devon Brooks", "Data Engineer", first_sprint, 80.0, 0.0, 10.0, "Telemetry Pipeline", 52.0, now),
            ("Devon Brooks", "Data Engineer", first_sprint, 80.0, 0.0, 10.0, "Data Warehouse Sync", 16.0, now),
            ("Elena Rostova", "Product Analyst", first_sprint, 80.0, 8.0, 15.0, "Executive Dashboard", 32.0, now),
            ("Elena Rostova", "Product Analyst", first_sprint, 80.0, 8.0, 15.0, "Stakeholder UAT", 12.0, now),
        ]
        conn.executemany(
            "INSERT INTO allocations (member_name, role, sprint, weekly_base_hrs, pto_hrs, meeting_overhead_pct, project_name, allocated_hrs, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            sample,
        )
        conn.commit()
    conn.close()

# --- 3. SINGLE-SOURCE-OF-TRUTH CAPACITY ENGINE (SEPARATE HOLIDAYS + PTO) ---
def get_sprint_holidays(start_str: str, end_str: str) -> pd.DataFrame:
    conn = get_conn()
    df = pd.read_sql_query(
        "SELECT holiday_date AS Date, holiday_name AS Holiday, hours AS Hours FROM federal_holidays WHERE holiday_date >= ? AND holiday_date <= ? ORDER BY holiday_date",
        conn,
        params=(start_str, end_str),
    )
    conn.close()
    return df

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

        if util_pct > 100.0:
            status = "🔴 Overallocated"
        elif util_pct >= 80.0:
            status = "🟢 Optimal"
        else:
            status = "🟡 Available Bandwidth"

        grouped.append({
            "Member": member,
            "Role": role,
            "Sprint": sprint,
            "Sprint Base Hrs": base_hrs,
            "Federal Holiday Hrs": fed_holiday_hrs,
            "Personal PTO Hrs": personal_pto_hrs,
            "Ceremony/Overhead Hrs": overhead_hrs,
            "Net Capacity": net_capacity_hrs,
            "Allocated Hrs": allocated_total,
            "Remaining Hrs": remaining_hrs,
            "Utilization %": util_pct,
            "Status": status,
        })

    indiv_df = pd.DataFrame(grouped).sort_values(by="Utilization %", ascending=False)
    total_net = round(float(indiv_df["Net Capacity"].sum()), 1)
    total_alloc = round(float(indiv_df["Allocated Hrs"].sum()), 1)
    remaining = round(total_net - total_alloc, 1)
    team_util_pct = round((total_alloc / total_net * 100.0), 1) if total_net > 0 else 0.0
    return df, indiv_df, {"total_net": total_net, "total_alloc": total_alloc, "remaining": remaining, "team_util_pct": team_util_pct}

seed_if_empty()
conn = get_conn()
sprints_df = pd.read_sql_query("SELECT * FROM sprints ORDER BY start_date ASC", conn)
raw_df = pd.read_sql_query("SELECT * FROM allocations ORDER BY member_name, alloc_id", conn)
holidays_df = pd.read_sql_query("SELECT * FROM federal_holidays ORDER BY holiday_date ASC", conn)
conn.close()

st.title("📊 Agile PI & Sprint Capacity Command")
st.caption("4 PIs × 6 Two-Week Sprints (Wed → Tue Cadence) • Separate Federal Holidays & Personal PTO • Single Calculation Engine")

with st.sidebar:
    st.header("🗓️ PI & Sprint Selector")
    pi_list = sprints_df["pi_name"].drop_duplicates().tolist()
    selected_pi = st.selectbox("Program Increment (PI)", pi_list)
    pi_sprints = sprints_df[sprints_df["pi_name"] == selected_pi]
    active_sprint = st.selectbox("2-Week Sprint (Wed → Tue)", pi_sprints["sprint_code"].tolist())

    sp_meta = pi_sprints[pi_sprints["sprint_code"] == active_sprint].iloc[0]
    st.info(f"**Dates:** {sp_meta['start_date']} (Wed) → {sp_meta['end_date']} (Tue)\n\n**Base Capacity:** {sp_meta['base_sprint_hrs']} hrs")

    st.divider()
    st.header("🎛️ What-If Simulator")
    sim_pto = st.slider("Extra Personal PTO / Member (Hrs)", 0.0, 24.0, 0.0, step=4.0)
    sim_scope = st.slider("Sprint Scope Multiplier", 0.8, 1.4, 1.0, step=0.05)

sprint_hol_df = get_sprint_holidays(sp_meta["start_date"], sp_meta["end_date"])
hol_hrs_total = float(sprint_hol_df["Hours"].sum()) if not sprint_hol_df.empty else 0.0

if not sprint_hol_df.empty:
    hol_names = ", ".join(f"{r['Holiday']} ({r['Date']}, {r['Hours']}h)" for _, r in sprint_hol_df.iterrows())
    st.warning(f"🇺🇸 **Federal Holidays in {active_sprint}:** {hol_names} — Automatically deducted (**{hol_hrs_total} hrs**) before PTO & ceremonies.")
else:
    st.success(f"📅 **0 Federal Holidays** in {active_sprint} ({sp_meta['start_date']} → {sp_meta['end_date']}).")

sprint_raw = raw_df[raw_df["sprint"] == active_sprint] if not raw_df.empty else raw_df
alloc_df, indiv_df, kpis = compute_capacity_engine(sprint_raw, holiday_hrs_in_sprint=hol_hrs_total, extra_pto_sim=sim_pto, scope_multiplier=sim_scope)

k1, k2, k3, k4 = st.columns(4)
k1.metric("Net Team Capacity", f"{kpis['total_net']} hrs")
k2.metric("Total Allocated", f"{kpis['total_alloc']} hrs")
k3.metric("Remaining Bandwidth", f"{kpis['remaining']} hrs")
k4.metric("Team Utilization", f"{kpis['team_util_pct']}%")

tab_team, tab_indiv, tab_manage, tab_cal = st.tabs([
    "🏢 Team Executive Dashboard",
    "👤 Individual Capacity Breakdown",
    "➕ Manage Allocations & PTO",
    "🗓️ Editable Sprint & Holiday Calendar",
])

with tab_team:
    if indiv_df.empty:
        st.info("No team allocations logged for this sprint yet. Add them in 'Manage Allocations & PTO'.")
    else:
        c1, c2 = st.columns([1.4, 1])
        with c1:
            st.markdown("#### Utilization by Team Member (%)")
            bar = alt.Chart(indiv_df).mark_bar(cornerRadiusTopRight=6, cornerRadiusBottomRight=6).encode(
                x=alt.X("Utilization %:Q", scale=alt.Scale(domain=[0, max(120, float(indiv_df["Utilization %"].max()) + 10)])),
                y=alt.Y("Member:N", sort="-x"),
                color=alt.Color("Status:N", scale=alt.Scale(
                    domain=["🔴 Overallocated", "🟢 Optimal", "🟡 Available Bandwidth"],
                    range=["#DC2626", "#16A34A", "#D97706"]
                )),
                tooltip=["Member", "Role", "Sprint Base Hrs", "Federal Holiday Hrs", "Personal PTO Hrs", "Net Capacity", "Allocated Hrs", "Remaining Hrs", "Utilization %"],
            ).properties(height=280)
            st.altair_chart(bar, use_container_width=True)

        with c2:
            st.markdown("#### Hours by Project Stream")
            proj_df = alloc_df.groupby("project_name", as_index=False)["effective_allocated_hrs"].sum()
            donut = alt.Chart(proj_df).mark_arc(innerRadius=55).encode(
                theta="effective_allocated_hrs:Q",
                color=alt.Color("project_name:N", legend=alt.Legend(title="Project")),
                tooltip=["project_name", "effective_allocated_hrs"],
            ).properties(height=280)
            st.altair_chart(donut, use_container_width=True)

        st.markdown("#### Unified Team Rollup (Federal Holidays & PTO Separated)")
        st.dataframe(indiv_df, use_container_width=True, hide_index=True)
        st.download_button("⬇️ Export Sprint Capacity Report (.CSV)", data=indiv_df.to_csv(index=False).encode("utf-8"), file_name="sprint_capacity_report.csv", mime="text/csv")

with tab_indiv:
    if indiv_df.empty:
        st.info("No members found for this sprint.")
    else:
        chosen_member = st.selectbox("Select Team Member", indiv_df["Member"].tolist())
        m_row = indiv_df[indiv_df["Member"] == chosen_member].iloc[0]
        m_tasks = alloc_df[alloc_df["member_name"] == chosen_member][["alloc_id", "project_name", "effective_allocated_hrs"]]

        ic1, ic2, ic3, ic4, ic5 = st.columns(5)
        ic1.metric("Sprint Base", f"{m_row['Sprint Base Hrs']} hrs")
        ic2.metric("Federal Holidays", f"-{m_row['Federal Holiday Hrs']} hrs")
        ic3.metric("Personal PTO", f"-{m_row['Personal PTO Hrs']} hrs")
        ic4.metric("Net Capacity", f"{m_row['Net Capacity']} hrs", delta=f"-{m_row['Ceremony/Overhead Hrs']}h ceremonies", delta_color="off")
        ic5.metric("Allocated / Left", f"{m_row['Allocated Hrs']}h", delta=f"{m_row['Remaining Hrs']}h left", delta_color="off")

        st.markdown(f"#### Workstream Breakdown for **{chosen_member}** ({m_row['Role']}) — {m_row['Status']}")
        st.dataframe(m_tasks.rename(columns={"alloc_id": "ID", "project_name": "Project / Workstream", "effective_allocated_hrs": "Allocated Hrs"}), use_container_width=True, hide_index=True)

with tab_manage:
    with st.form("add_allocation_form"):
        st.markdown(f"#### Add Workstream & Personal PTO for **{active_sprint}**")
        f1, f2, f3 = st.columns(3)
        m_name = f1.text_input("Team Member Name*", placeholder="e.g., Jordan Vance")
        m_role = f2.text_input("Role", value="Engineer")
        m_base = f3.number_input("2-Week Base Hrs", 20.0, 120.0, float(sp_meta["base_sprint_hrs"]), step=4.0)

        f4, f5, f6, f7 = st.columns(4)
        m_pto = f4.number_input("Personal PTO Hrs (Separate from Holidays)", 0.0, 80.0, 0.0, step=4.0)
        m_ovh = f5.number_input("Agile Ceremonies / Overhead %", 0.0, 50.0, 15.0, step=5.0)
        m_proj = f6.text_input("Project / Workstream*", placeholder="e.g., Core Platform API")
        m_hrs = f7.number_input("Allocated Hrs*", 0.5, 100.0, 16.0, step=1.0)

        if st.form_submit_button("💾 Save Allocation & PTO", type="primary", use_container_width=True):
            if not m_name.strip() or not m_proj.strip():
                st.error("Provide both Team Member Name and Project / Workstream.")
            else:
                conn = get_conn()
                now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
                conn.execute(
                    "UPDATE allocations SET role=?, weekly_base_hrs=?, pto_hrs=?, meeting_overhead_pct=? WHERE member_name=? AND sprint=?",
                    (m_role.strip(), m_base, m_pto, m_ovh, m_name.strip(), active_sprint),
                )
                conn.execute(
                    "INSERT INTO allocations (member_name, role, sprint, weekly_base_hrs, pto_hrs, meeting_overhead_pct, project_name, allocated_hrs, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (m_name.strip(), m_role.strip(), active_sprint, m_base, m_pto, m_ovh, m_proj.strip(), m_hrs, now),
                )
                conn.commit()
                conn.close()
                st.success(f"Saved {m_hrs}h on {m_proj} for {m_name}!")
                st.rerun()

    if not alloc_df.empty:
        del_map = {f"#{r['alloc_id']} • {r['member_name']} — {r['project_name']} ({r['allocated_hrs']}h)": int(r["alloc_id"]) for _, r in alloc_df.iterrows()}
        pick_del = st.selectbox("Remove Allocation Entry", list(del_map.keys()))
        if st.button("🗑️ Delete Selected Entry"):
            conn = get_conn()
            conn.execute("DELETE FROM allocations WHERE alloc_id = ?", (del_map[pick_del],))
            conn.commit()
            conn.close()
            st.rerun()

with tab_cal:
    st.markdown("### 🗓️ Edit 2-Week Sprints (4 PIs × 6 Sprints, Wed → Tue)")
    st.caption("Edit sprint labels, start/end dates, or base hours directly in the table below and click Save Changes.")
    edited_sprints = st.data_editor(
        sprints_df[["sprint_id", "pi_name", "sprint_code", "start_date", "end_date", "base_sprint_hrs"]],
        use_container_width=True,
        hide_index=True,
        disabled=["sprint_id"],
        key="sprint_editor",
    )
    if st.button("💾 Save Sprint Schedule Edits", type="primary"):
        conn = get_conn()
        for _, row in edited_sprints.iterrows():
            old_code = sprints_df[sprints_df["sprint_id"] == row["sprint_id"]]["sprint_code"].iloc[0]
            new_code = str(row["sprint_code"]).strip()
            conn.execute(
                "UPDATE sprints SET pi_name=?, sprint_code=?, start_date=?, end_date=?, base_sprint_hrs=? WHERE sprint_id=?",
                (str(row["pi_name"]).strip(), new_code, str(row["start_date"]).strip(), str(row["end_date"]).strip(), float(row["base_sprint_hrs"]), int(row["sprint_id"])),
            )
            if old_code != new_code:
                conn.execute("UPDATE allocations SET sprint=? WHERE sprint=?", (new_code, old_code))
        conn.commit()
        conn.close()
        st.success("✅ Saved sprint schedule edits!")
        st.rerun()

    st.divider()
    c_gen, c_hol = st.columns(2)
    with c_gen:
        st.markdown("#### Generate Next 4-PI Cycle (24 Sprints)")

