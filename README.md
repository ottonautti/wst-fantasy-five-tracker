# WST Fantasy Five Tracker

A minimal web application to track WST (Snooker) Fantasy Five teams' point progression. Points are tallied per event and respect player roster timings.

## Features
- **Scraper**: Collects each player's points per event from snooker.org:
  [template 43](https://www.snooker.org/res/index.asp?template=43) (Provisional World Grand Prix Rankings) lists every event of the season up to the WGP cut-off, and
  [template 34](https://www.snooker.org/res/index.asp?template=34) (Provisional Season Points) shows a sliding window of recent and upcoming events.
  Results are upserted into `events.json` (event metadata) and `event_points.csv` (`EventID,PlayerID,Points`), so events keep their last known values after they scroll out of both pages. Requests are retried on network errors and 5xx responses.
- **Dynamic Multipliers**: By default, assigns weightings of 3x, 4x, and 5x to pots 3, 4, and 5.
- **Transfers Engine**: As in WST's own scoring, an event's points (qualifying rounds included) count for the team holding the player when the event's main stage starts.
- **Championship League toggle**: CL points are excluded by default, as agreed among the participants (WST's official scores include them).
- **Unfinished events toggle**: Optionally includes (off by default) points already known for events whose main stage hasn't finished, such as qualifier and guaranteed money. WST's official scores only add them once the main stage has finished; an event counts as finished when the data was collected after its last day. When included, unfinished events are shaded and marked with `*` in the progress chart.

## Setup

First, initialize your environment:
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Running the Architecture

### 1) The Data Collector (Background Job)
Run at least weekly (the GitHub Actions workflow runs every Monday), so no event scrolls out of template 34's window unseen:
```bash
python src/collector.py
```
**Recommended Cron Setup:**
You can set this up to run daily at 2:00 AM automatically. Edit your crontab (`crontab -e`) and add:
```cron
0 2 * * * cd /path/to/fantasy-five-tracker && /path/to/fantasy-five-tracker/venv/bin/python src/collector.py
```

### 2) The Streamlit UI
To view the leaderboard and the progress chart (cumulative team points after each event, in calendar order):
```bash
streamlit run src/app.py
```

## Managing Teams & Transfers
`teams.json` enforces pot architecture tracking.

When establishing your team, `start` and `end` are completely optional (`null`). Example substitution when the December window opens:

```json
"3": [
  { "name": "Current Player", "start": null, "end": "2025-12-01" },
  { "name": "New Transferred Player", "start": "2025-12-01", "end": null }
]
```

Use the effective date from the WST transfer confirmation (e.g. "effective from the German Masters Qualifiers (16 Nov)") as both the outgoing player's `end` and the incoming player's `start`. Events whose main stage starts before that date count for the outgoing player; later events (including their qualifiers played earlier) count for the incoming one.

When you add a *new* transferred player for the first time, run `python generate_mapping.py` to pull their snooker.org ID.
