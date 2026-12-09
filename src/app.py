import csv
import json
import os
from collections import defaultdict
from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

st.set_page_config(page_title="WST Fantasy Five Tracker", layout="wide")

# Point multipliers as described
POT_WEIGHTS = {"1": 1.0, "2": 1.0, "3": 3.0, "4": 4.0, "5": 5.0}


def get_player_page(id):
    """Returns snooker.org player page URL for a given player ID."""
    return f"https://www.snooker.org/res/index.asp?player={id}"


def on_roster(entry, day):
    """Whether a roster entry holds its pot on `day` (YYYY-MM-DD).

    `start`/`end` are the dates a transfer takes effect, as given by WST
    (e.g. "effective from the German Masters Qualifiers (16 Nov)").
    """
    start = entry.get("start")
    end = entry.get("end")
    return (not start or start <= day) and (not end or day < end)


@st.cache_data(ttl=3600)
def load_data(exclude_cl, include_unfinished):
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    with open(os.path.join(base_dir, "teams.json")) as f:
        teams = json.load(f)

    mapping_path = os.path.join(base_dir, "name_mapping.json")
    mapping = {}
    if os.path.exists(mapping_path):
        with open(mapping_path) as f:
            mapping = json.load(f)

    events_path = os.path.join(base_dir, "events.json")
    points_path = os.path.join(base_dir, "event_points.csv")
    if not os.path.exists(events_path) or not os.path.exists(points_path):
        return teams, mapping, {}, {}, [], None

    with open(events_path) as f:
        store = json.load(f)
    events = store["events"]
    updated = store.get("updated")

    event_points = defaultdict(dict)  # event_id -> player_id -> points
    with open(points_path, newline="") as f:
        for r in csv.DictReader(f):
            event_points[r["EventID"]][r["PlayerID"]] = int(r["Points"])

    # An event counts as finished once data was collected after its last day.
    as_of = updated or datetime.now().strftime("%Y-%m-%d")
    team_points = defaultdict(float)
    team_points_unweighted = defaultdict(float)
    chart_data = []  # one row per event: event info + each manager's cumulative points
    seen_codes = set()

    # WST adds an event's points (qualifying rounds included) once its main stage has
    # been played, so each event is credited to whoever holds the player in a pot when
    # the main stage starts. Points already known for unfinished events (e.g. qualifier
    # money) are optionally included.
    for event_id, event in sorted(events.items(), key=lambda kv: (kv[1]["end"], kv[1]["start"])):
        if exclude_cl and event["code"] == "CL":
            continue
        if not include_unfinished and event["end"] >= as_of:
            continue
        by_player = event_points.get(event_id, {})
        for team, team_data in teams.items():
            for pot, history_list in team_data.get("pots", {}).items():
                entry = next((e for e in history_list if on_roster(e, event["start"])), None)
                pts = by_player.get(mapping.get(entry["name"]), 0) if entry else 0
                team_points[team] += pts * POT_WEIGHTS.get(pot, 1.0)
                team_points_unweighted[team] += pts
        unfinished = event["end"] >= as_of
        label = event["code"] if event["code"] not in seen_codes else f"{event['code']} {event['start'][:7]}"
        seen_codes.add(event["code"])
        chart_data.append({
            "Event": label + ("*" if unfinished else ""),
            "Name": event["name"],
            "Dates": f"{event['start']} – {event['end']}" + (" (unfinished)" if unfinished else ""),
            "Unfinished": unfinished,
            **{team_data.get("manager", team): team_points[team] for team, team_data in teams.items()},
        })

    return teams, mapping, team_points, team_points_unweighted, chart_data, updated


st.title("WST Fantasy Five Tracker")

exclude_cl = st.toggle(
    "Exclude Championship League points",
    value=True,
    help="Excluded by default, as agreed among the participants. WST's official Fantasy Five scores include them.",
)
st.caption("Championship League points are excluded by default, as agreed among the participants.")
include_unfinished = st.toggle(
    "Include points from events whose main stage hasn't finished",
    value=False,
    help="Qualifier and guaranteed money for ongoing and upcoming events. "
    "WST's official scores only add an event's points once its main stage has finished.",
)

teams, mapping, team_points, team_points_unweighted, chart_data, updated = load_data(
    exclude_cl, include_unfinished
)

if not chart_data:
    st.warning(
        "No data found. Please run the collector script (`python src/collector.py`)"
    )
    st.stop()

st.write(f"Latest data from: **{updated}**")
st.caption(
    "Source: snooker.org [Provisional World Grand Prix Rankings](https://www.snooker.org/res/index.asp?template=43) "
    "and [Provisional Season Points](https://www.snooker.org/res/index.asp?template=34) — "
    "*Note: Each event's points (qualifying rounds included) count for the team holding the player when the "
    "event's main stage starts.*"
)

# Construct leaderboard
leaderboard = []
for team, team_data in teams.items():
    pots_data = team_data.get("pots", {})
    team_total = team_points.get(team, 0)
    team_total_unweighted = team_points_unweighted.get(team, 0)
    manager = team_data.get("manager", team)

    row = {
        "Manager": manager,
        "Team": team,
        "Points": int(team_total),
        "PointsUnweighted": int(team_total_unweighted),
    }

    # Ensure they stay in pot order 1 to 5
    for pot in ["1", "2", "3", "4", "5"]:
        history_list = pots_data.get(pot, [])
        cell_parts = []
        today = datetime.now().strftime("%Y-%m-%d")
        for entry in history_list:
            name = entry["name"]
            player_id = mapping.get(name)
            if player_id:
                name = f"<a href='{get_player_page(player_id)}' target='_blank'>{name}</a>"
            if on_roster(entry, today):
                cell_parts.append(name)
            else:
                cell_parts.append(f"<s>{name}</s>")

        row[f"P{pot}"] = " <br> ".join(cell_parts)

    leaderboard.append(row)

# Sort leaderboard by points
leaderboard.sort(key=lambda x: x["Points"], reverse=True)

st.header("🏆 Leaderboard")
html = "<div style='max-width: 1100px;'>"
html += "<table style='width: 100%; border-collapse: collapse; text-align: left;'>"
html += "<tr style='border-bottom: 2px solid #ddd;'>"
html += "<th style='text-align: center; width: 60px;'>Rank</th><th>Manager</th><th>Team</th><th style='text-align: right; width: 150px;'>Points</th><th style='text-align: right; width: 150px;'>Points (unweighted)</th><th>P1</th><th>P2</th><th>P3</th><th>P4</th><th>P5</th>"
html += "</tr>"

participants_count = len(leaderboard)
prize_label = "💰 +{} €".format((participants_count - 1) * 50)

for i, r in enumerate(leaderboard, start=1):
    html += "<tr style='border-bottom: 1px solid #eee;'>"
    if i == 1:
        html += f"<td style='padding: 8px; text-align: center;'><b>{i}</b><br><span style='font-size: 0.85em; white-space: nowrap;'>{prize_label}</span></td>"
    else:
        html += f"<td style='padding: 8px; text-align: center;'><b>{i}</b></td>"
    html += f"<td style='padding: 8px;'>{r['Manager']}</td>"
    html += f"<td style='padding: 8px;'><b>{r['Team']}</b></td>"
    html += f"<td style='padding: 8px; text-align: right;'><b>{r['Points']:,}</b></td>"
    html += (
        f"<td style='padding: 8px; text-align: right;'>{r['PointsUnweighted']:,}</td>"
    )


    for pot in ["P1", "P2", "P3", "P4", "P5"]:
        html += f"<td style='padding: 8px;'>{r[pot]}</td>"

    html += "</tr>"
html += "</table></div><br>"

st.markdown(html, unsafe_allow_html=True)

st.header("📈 Progress")
managers = [team_data.get("manager", team) for team, team_data in teams.items()]
progress = pd.DataFrame(chart_data).melt(
    id_vars=["Event", "Name", "Dates", "Unfinished"], value_vars=managers, var_name="Manager", value_name="Points"
)
event_order = [row["Event"] for row in chart_data]
unfinished_events = [row["Event"] for row in chart_data if row["Unfinished"]]


def event_x(**kwargs):
    return alt.X(
        "Event:N", sort=event_order, title=None, scale=alt.Scale(type="band", paddingInner=0),
        axis=alt.Axis(labelAngle=0), **kwargs,
    )


layers = []
if unfinished_events:
    # Shade the slice of the chart covering events whose main stage hasn't finished
    unfinished_data = pd.DataFrame({"Event": unfinished_events})
    layers.append(
        alt.Chart(unfinished_data).mark_rect(color="gray", opacity=0.15).encode(x=event_x())
    )
    layers.append(
        alt.Chart(unfinished_data.head(1))
        .mark_text(align="left", baseline="top", dx=6, color="gray", fontStyle="italic")
        .encode(x=event_x(bandPosition=0), y=alt.value(6), text=alt.value("Unfinished"))
    )
layers.append(
    alt.Chart(progress)
    .mark_line(point=True)
    .encode(
        x=event_x(bandPosition=0.5),
        y=alt.Y("Points:Q", title="Points"),
        color=alt.Color("Manager:N", sort=managers),
        tooltip=["Manager", "Event", "Name", "Dates", alt.Tooltip("Points:Q", format=",.0f")],
    )
)
st.altair_chart(alt.layer(*layers), width="stretch")
if unfinished_events:
    st.caption(
        "\\* Main stage not finished: only qualifier and guaranteed points so far. "
        "WST's official scores add an event's points once its main stage has finished."
    )
