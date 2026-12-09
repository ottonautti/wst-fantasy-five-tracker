"""Collects per-event provisional points from snooker.org.

Two pages are scraped:
- template 43 (Provisional World Grand Prix Rankings) lists every event of the season
  up to the WGP cut-off, starting from the Championship League.
- template 34 (Provisional Season Points) shows a sliding window of recent and upcoming
  events, which keeps covering events after the WGP cut-off.

Results are upserted into a store that survives events scrolling out of either page:
- events.json:        event metadata (code, name, main-stage dates) + last update date
- event_points.csv:   EventID,PlayerID,Points for every non-zero entry

An event seen in this run has all its rows replaced; events not seen keep their last
known values.
"""

import csv
import json
import os
import re
import time
from datetime import date, datetime

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.snooker.org/res/index.asp?template={}"
TEMPLATES = [43, 34]  # later templates override earlier ones on overlapping events
RETRY_DELAYS = [60, 120, 300, 600]  # seconds to wait before each retry

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVENTS_FILE = os.path.join(BASE_DIR, "events.json")
POINTS_FILE = os.path.join(BASE_DIR, "event_points.csv")

MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def fetch_page(url):
    """GET a page, retrying on network errors and 5xx (e.g. Cloudflare 524)."""
    headers = {'User-Agent': 'Mozilla/5.0'}
    for attempt, delay in enumerate([0] + RETRY_DELAYS, start=1):
        if delay:
            print(f"Retrying in {delay}s...")
            time.sleep(delay)
        try:
            resp = requests.get(url, headers=headers, timeout=120)
            if resp.status_code < 500:
                resp.raise_for_status()
                return resp.content
            print(f"Attempt {attempt}: HTTP {resp.status_code}")
        except (requests.ConnectionError, requests.Timeout) as e:
            print(f"Attempt {attempt}: {e}")
    raise RuntimeError(f"Failed to fetch {url} after {attempt} attempts")


def parse_dates(text):
    """'22 Jun - 15 Jul 2026', '8-16 Aug 2026', '29 Dec 2026 - 4 Jan 2027', '9 Dec 2026'
    -> ('YYYY-MM-DD', 'YYYY-MM-DD')."""
    parts = [p.split() for p in text.split("-")]
    end_day, end_month, end_year = parts[-1]
    end = date(int(end_year), MONTHS[end_month], int(end_day))
    first = parts[0]
    start_day = int(first[0])
    start_month = MONTHS[first[1]] if len(first) > 1 else end.month
    start_year = int(first[2]) if len(first) > 2 else end.year - (start_month > end.month)
    return date(start_year, start_month, start_day).isoformat(), end.isoformat()


def parse_event_header(th):
    """th.event title like 'China Open (8‑16 Aug 2026)' -> (code, name, start, end)."""
    title = th.get("title", "").replace("\xa0", " ").replace("‑", "-").replace("–", "-")
    m = re.match(r"^(.*)\((.+)\)\s*$", title)
    if not m:
        return None  # e.g. "Earlier events not displayed"
    start, end = parse_dates(m.group(2))
    return th.text.strip(), m.group(1).strip(), start, end


def parse_points(text):
    val = re.sub(r"[\s,\xa0]", "", text)
    return int(val) if val.isdigit() else 0


def scrape(template):
    """Returns ({event_id: meta}, {event_id: {player_id: points}}) for one template."""
    soup = BeautifulSoup(fetch_page(BASE_URL.format(template)), "html.parser")
    table = next((t for t in soup.find_all("table") if t.select("thead th.event")), None)
    if table is None:
        raise RuntimeError(f"template {template}: no table with event columns")

    headers = [parse_event_header(th) for th in table.select("thead th.event")]
    events, points = {}, {}
    for row in table.select("tbody tr"):
        link = row.find("a", href=lambda h: h and "player=" in h)
        if not link:
            continue
        player_id = link["href"].split("player=")[1].split("&")[0]
        cells = row.find_all("td", class_=lambda c: c and "event" in c.split())
        if len(cells) != len(headers):
            raise RuntimeError(f"template {template}: {len(cells)} event cells vs {len(headers)} headers")
        for header, td in zip(headers, cells):
            event_id = next((c[2:] for c in td["class"] if re.fullmatch(r"id\d+", c)), None)
            if header is None or event_id is None:
                continue
            code, name, start, end = header
            events[event_id] = {"code": code, "name": name, "start": start, "end": end}
            pts = parse_points(td.text)
            points.setdefault(event_id, {})
            if pts:
                points[event_id][player_id] = pts

    if not events or not any(points.values()):
        raise RuntimeError(f"template {template}: parsed no events/points")
    return events, points


def load_store():
    events, points = {}, {}
    if os.path.exists(EVENTS_FILE):
        with open(EVENTS_FILE) as f:
            events = json.load(f)["events"]
    if os.path.exists(POINTS_FILE):
        with open(POINTS_FILE, newline="") as f:
            for r in csv.DictReader(f):
                points.setdefault(r["EventID"], {})[r["PlayerID"]] = int(r["Points"])
    return events, points


def save_store(events, points, updated):
    ordered = dict(sorted(events.items(), key=lambda kv: (kv[1]["start"], kv[0])))
    with open(EVENTS_FILE, "w") as f:
        json.dump({"updated": updated, "events": ordered}, f, indent=2, ensure_ascii=False)
        f.write("\n")
    with open(POINTS_FILE, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["EventID", "PlayerID", "Points"])
        for event_id in ordered:
            for player_id, pts in sorted(points.get(event_id, {}).items(), key=lambda kv: int(kv[0])):
                w.writerow([event_id, player_id, pts])


def main():
    events, points = load_store()
    for template in TEMPLATES:
        new_events, new_points = scrape(template)
        points.update(new_points)
        events.update(new_events)
        print(f"template {template}: {', '.join(e['code'] for e in new_events.values())}")

    updated = datetime.now().strftime("%Y-%m-%d")
    save_store(events, points, updated)
    print(f"Saved {len(events)} events, {sum(len(p) for p in points.values())} non-zero entries ({updated})")


if __name__ == "__main__":
    main()
