"""Build the F-NJT rail snapshot and append a de-duplicated poll to the training log."""

import csv
import json
import math
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree

import requests
from zoneinfo import ZoneInfo


ET = ZoneInfo("America/New_York")
TIMEOUT = (5, 12)
STATIONS = {"DO": "Dover", "SM": "Summit", "NY": "New York Penn Station", "HB": "Hoboken"}
BASE_URL = "https://raildata.njtransit.com/api/TrainData"
RSS_URL = "https://www.njtransit.com/rss/RailAdvisories_feed.xml"
NWS_URL = "https://api.weather.gov/gridpoints/PHI/67,120/forecast/hourly"
HEADERS = {"User-Agent": "F-NJT/3.1 (https://f-njt.com)"}
BRANCHES = {"dover": "Dover Main", "gladstone": "Gladstone"}
CATEGORIES = {
    "Slippery Rail (Leaves)": r"slippery rail|leaves|leaf|adhesion|foliage",
    "Police / Trespasser / Medical": r"police|trespass(?:er|ing)?|medical|pedestrian",
    "Weather / Downed Tree": r"trees?|weather|flood(?:ing)?|wind|ice|snow|storms?|lightning",
    "Amtrak / Portal / Tunnel": r"amtrak|portal|tunnels?",
    "Signal / Switch / Wire": r"signals?|switch(?:es)?|wire|catenary|power|track conditions?",
    "Equipment / Mechanical": r"equipment|mechanical|disabled train|trainset|car shortage",
}
ADVISORY_SCOPE = re.compile(r"\b(?:morris(?:town)?|essex|gladstone|dover|summit|m\s*&\s*e|portal(?: north)? bridge|hudson (?:river )?tunnels?)\b", re.I)
GENERAL_CATEGORY = "General Operational Delay"
BRANCH_COUNT_FIELDS = ("board_rows", "known_outcome_rows", "canceled_rows", "delayed_rows", "crowding_flags")
CSV_FIELDS = (
    "poll_id", "observed_at_utc", "observed_at_et", "trigger", "commute_window", "leaf_season",
    "raildata_state", "stations_ok", "stations_failed", "rss_state", "station_messages_state",
    "advisory_count", "advisory_categories_json", "nws_state", "nws_issued_at",
    "nws_hours_covered_next_6h", "nws_max_wind_mph_next_6h", "nws_max_pop_pct_next_6h",
    *(f"{branch}_{field}" for branch in BRANCHES for field in BRANCH_COUNT_FIELDS),
)


def request_json(session, url, **fields):
    if fields:
        response = session.post(
            url, files={key: (None, value) for key, value in fields.items()},
            timeout=TIMEOUT, allow_redirects=False,
        )
        if response.is_redirect:
            raise ValueError("Unexpected RailData redirect")
    else:
        response = session.get(url, timeout=TIMEOUT, headers={"Accept": "application/geo+json"})
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict):
        raise ValueError("Expected JSON object")
    return result


def parse_time(value, default_zone=None):
    if not isinstance(value, str):
        return None
    value = value.strip()
    try:
        parsed = datetime.fromisoformat(value)
        if len(value) < 16:  # Date-only values cannot be used to compare trains.
            return None
    except ValueError:
        for fmt in (
            "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p",
            "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%b %d, %Y %I:%M:%S %p",
        ):
            try:
                parsed = datetime.strptime(value, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if parsed.tzinfo is None:
        if default_zone is None:
            return None
        first = parsed.replace(tzinfo=default_zone)
        if first.utcoffset() != first.replace(fold=1).utcoffset():
            return None  # Ambiguous or nonexistent wall clock time.
        parsed = first
    return parsed.astimezone(timezone.utc)


def text(value):
    return value.strip() if isinstance(value, str) else ""


def clean_markup(value):
    return " ".join(re.sub(r"<[^>]+>", " ", unescape(text(value))).split())


def classify(message):
    return next(
        (name for name, pattern in CATEGORIES.items() if re.search(rf"\b(?:{pattern})\b", message, re.I)),
        GENERAL_CATEGORY,
    )


def advisory(title, description, date, source, scope=""):
    return {
        "title": title[:160], "description": description[:280], "pub_date": date,
        "category": classify(f"{title} {description}"), "source": source, "scope": scope,
    }


def read_rss(session, now):
    try:
        response = session.get(os.getenv("NJT_RSS_URL") or RSS_URL, timeout=TIMEOUT)
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
        if root.tag != "rss" or root.find("channel") is None:
            raise ValueError("Expected RSS channel")
    except (requests.RequestException, ElementTree.ParseError, ValueError):
        print("NJ Transit RSS unavailable. See official NJ Transit travel alerts.")
        return "unavailable", []

    matches = []
    for item in root.findall("./channel/item"):
        title = clean_markup(item.findtext("title"))
        description = clean_markup(item.findtext("description"))
        if not ADVISORY_SCOPE.search(f"{title} {description}"):
            continue
        raw_date = text(item.findtext("pubDate"))
        try:
            published = parsedate_to_datetime(raw_date)
        except (ValueError, TypeError, OverflowError):
            published = None
        if published is None or published.tzinfo is None:
            published = parse_time(raw_date, ET)
        if published is None:
            continue
        if now - timedelta(days=7) <= published <= now + timedelta(minutes=5):
            if not title or title == raw_date:
                title = "Rail advisory"
                if len(description) <= 150:
                    title, description = description or title, ""
            matches.append(advisory(title or "Rail advisory", description, published.isoformat(), "RSS"))
    return "ok", sorted(matches, key=lambda item: datetime.fromisoformat(item["pub_date"]), reverse=True)


def local_window(local):
    if local.weekday() < 5:
        if 5 <= local.hour < 10:
            return "am"
        if 15 <= local.hour < 20:
            return "pm"
    return "off_peak"


def branch_for(item):
    line = " ".join(text(item.get(key)) for key in ("LINE", "LINEABBREVIATION", "LINECODE"))
    destination = text(item.get("DESTINATION"))
    number = text(str(item.get("TRAIN_ID") or ""))
    if re.search(r"\b(?:gladstone|gb)\b", line, re.I) or destination.casefold() == "gladstone":
        return "gladstone"
    if re.search(r"\b(?:morris(?:town)?|essex|mel|m\s*&\s*e|me|mo)\b", line, re.I):
        if number.isascii() and number.isdecimal() and len(number) <= 5:
            if 400 <= int(number) <= 499 or 6400 <= int(number) <= 6499:
                return "gladstone"
        return "dover"
    return None


def finite(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def board_rows(items, station, now):
    rows = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        branch = branch_for(item)
        train = str(item.get("TRAIN_ID") or "").strip()
        if not branch or not train:
            continue
        scheduled = parse_time(item.get("SCHED_DEP_DATE"), ET)
        status = text(item.get("STATUS"))
        canceled = bool(re.search(r"\bcancel(?:ed|led|lation)?\b", status, re.I))
        if scheduled and scheduled < now - timedelta(hours=1):
            continue
        row = {
            "station": STATIONS[station], "station_code": station, "branch": BRANCHES[branch],
            "train_id": train, "destination": text(item.get("DESTINATION")),
            "scheduled": scheduled.isoformat() if scheduled else "",
            "status": status, "canceled": canceled, "seconds_late": finite(item.get("SEC_LATE")),
        }
        key = (train, branch, scheduled)
        previous = rows.get(key)
        if not previous or canceled or (not previous["canceled"] and row["seconds_late"] is not None):
            rows[key] = row
    return list(rows.values())


def crowding_for(rows, now):
    groups = {}
    for row in sorted(rows, key=lambda row: row["scheduled"]):
        destination = " ".join(row["destination"].casefold().split())
        if row["scheduled"] and destination:
            groups.setdefault((row["branch"], destination), []).append(row)
    alerts = []
    for group in groups.values():
        pending = []
        for row in group:
            when = datetime.fromisoformat(row["scheduled"])
            if row["canceled"]:
                if local_window(when.astimezone(ET)) != "off_peak":
                    pending.append(row)
                continue
            if not row["status"] or re.search(r"\b(?:departed|bypass(?:ed)?|terminat\w*|no service|unknown)\b", row["status"], re.I):
                continue
            if when >= now:
                recent = [
                    cancel for cancel in pending
                    if timedelta(0) < when - datetime.fromisoformat(cancel["scheduled"]) <= timedelta(hours=1)
                ]
                if recent:
                    canceled_ids = [cancel["train_id"] for cancel in recent]
                    alerts.append({
                        "station": row["station"], "station_code": row["station_code"], "branch": row["branch"],
                        "canceled_train_id": canceled_ids[-1], "canceled_train_ids": canceled_ids,
                        "next_train_id": row["train_id"], "next_train_sched": row["scheduled"],
                        "destination": row["destination"], "crowding_level": "Possible crush load",
                        "advice": (
                            f"After cancellation of {', '.join(canceled_ids)}, train {row['train_id']} "
                            f"toward {row['destination']} could see 1.7×–2.0× its usual demand (rule of thumb)."
                        ),
                    })
            pending = [cancel for cancel in pending if cancel["scheduled"] >= row["scheduled"]]
    return alerts


def read_rail(session, now):
    username, password = os.getenv("NJT_USERNAME"), os.getenv("NJT_PASSWORD")
    coverage = dict.fromkeys(STATIONS, "not_configured")
    message_stations = set()
    rows, crowding, messages = [], [], []
    if not username or not password:
        return "not_configured", coverage, rows, crowding, messages, message_stations

    try:
        payload = request_json(session, f"{BASE_URL}/getToken", username=username, password=password)
        token = text(payload.get("UserToken") or payload.get("token"))
        if not token or str(payload.get("Authenticated", "")).lower() in {"false", "no", "0"}:
            raise ValueError("No RailData token")
    except (requests.RequestException, ValueError):
        print("RailData authentication unavailable. Verify the Actions secrets and RailData approval.")
        return "unavailable", dict.fromkeys(STATIONS, "unavailable"), rows, crowding, messages, message_stations

    for code in STATIONS:
        try:
            data = request_json(session, f"{BASE_URL}/getTrainSchedule19Rec", token=token, station=code, line="")
            items = data.get("ITEMS")
            if not isinstance(items, list) or text(data.get("STATION_2CHAR")).upper() not in ("", code):
                raise ValueError("Unexpected station board")
            if items and not any(isinstance(item, dict) and item.get("TRAIN_ID") for item in items):
                raise ValueError("Missing train IDs")
        except (requests.RequestException, ValueError):
            print(f"RailData station {code} unavailable.")
            coverage[code] = "unavailable"
            continue

        coverage[code] = "ok"
        station_rows = board_rows(items, code, now)
        rows.extend(station_rows)
        crowding.extend(crowding_for(station_rows, now))

        station_messages = data.get("STATIONMSGS")
        if isinstance(station_messages, list):
            message_stations.add(code)
            for entry in station_messages:
                if not isinstance(entry, dict):
                    continue
                body = clean_markup(entry.get("MSG_TEXT") or entry.get("MSG_RICHTEXT"))
                scope = clean_markup(entry.get("MSG_LINE_SCOPE"))
                if body and ADVISORY_SCOPE.search(f"{scope} {body}"):
                    published = parse_time(entry.get("MSG_PUBDATE_UTC"), timezone.utc)
                    published = published or parse_time(entry.get("MSG_PUBDATE"), ET)
                    messages.append(advisory("NJ Transit station message", body, published.isoformat() if published else "", "RailData", scope))

    ok = sum(state == "ok" for state in coverage.values())
    return ("ok" if ok == len(STATIONS) else "partial" if ok else "unavailable"), coverage, rows, crowding, messages, message_stations


def read_weather(session, now):
    weather = {"nws_state": "unavailable"}
    try:
        properties = request_json(session, NWS_URL)["properties"]
        periods = properties["periods"]
        if not isinstance(periods, list):
            return weather
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return weather

    horizon = now + timedelta(hours=6)
    eligible = {}
    for period in periods:
        if not isinstance(period, dict):
            continue
        start = parse_time(period.get("startTime"))
        end = parse_time(period.get("endTime"))
        if start and end and start < horizon and end > now and end - start == timedelta(hours=1):
            eligible[start] = period
    if not eligible:
        weather["nws_state"] = "no_coverage"
        return weather

    winds, probabilities = [], []
    for period in eligible.values():
        values = re.findall(r"\d+", text(period.get("windSpeed")))
        if values and "mph" in text(period.get("windSpeed")).lower():
            winds.append(max(map(int, values)))
        raw_pop = period.get("probabilityOfPrecipitation")
        pop = finite(raw_pop.get("value")) if isinstance(raw_pop, dict) else None
        if pop is not None and 0 <= pop <= 100:
            probabilities.append(pop)
    latest = parse_time(properties.get("updateTime") or properties.get("generatedAt"))
    return {
        "nws_state": "ok" if len(eligible) >= 6 and len(winds) == len(probabilities) == len(eligible) else "partial",
        "nws_issued_at": latest.isoformat() if latest else "",
        "nws_hours_covered_next_6h": len(eligible),
        "nws_max_wind_mph_next_6h": max(winds, default=None),
        "nws_max_pop_pct_next_6h": max(probabilities, default=None),
    }


def atomic_write(path, write):
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", newline="", delete=False) as target:
        temporary = Path(target.name)
        try:
            write(target)
            target.close()
            temporary.replace(path)
        finally:
            target.close()
            temporary.unlink(missing_ok=True)


def read_poll_log(path):
    if path.exists() and path.stat().st_size:
        with path.open(encoding="utf-8", newline="") as old:
            reader = csv.DictReader(old)
            if reader.fieldnames != list(CSV_FIELDS):
                raise ValueError("Unexpected telemetry_log.csv header")
            return list(reader)
    return []


def append_poll(path, records, row):
    def write(target):
        writer = csv.DictWriter(target, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
        writer.writerow(row)

    atomic_write(path, write)


def public_row(row):
    return {key: value for key, value in row.items() if key not in ("canceled", "seconds_late")}


def main():
    now = datetime.now(timezone.utc).replace(microsecond=0)
    local = now.astimezone(ET)
    leaf = (10, 1) <= (local.month, local.day) <= (12, 10)
    run_id = os.getenv("GITHUB_RUN_ID")
    poll_id = f"gha-{run_id}" if run_id else "local-" + now.replace(minute=now.minute // 15 * 15, second=0).isoformat()
    history = Path("telemetry_log.csv")
    status = Path("status.json")
    records = read_poll_log(history)
    already_logged = any(record["poll_id"] == poll_id for record in records)
    if already_logged and status.exists():
        print(f"Telemetry already logged for {poll_id}. Keeping the current rail snapshot.")
        return

    with requests.Session() as session:
        session.headers.update(HEADERS)
        rss_state, rss = read_rss(session, now)
        rail_state, coverage, rows, crowding, messages, message_stations = read_rail(session, now)
        weather = read_weather(session, now)

    message_state = "ok" if len(message_stations) == len(STATIONS) else "partial" if message_stations else "unavailable"
    advisories = list({(item["title"], item["description"]): item for item in rss + messages}.values())
    canceled = [public_row(row) for row in rows if row["canceled"]]
    delayed = [
        {**public_row(row), "min_late": round(row["seconds_late"] / 60, 1)}
        for row in rows if not row["canceled"] and (row["seconds_late"] or 0) >= 360
    ]
    output = {
        "schema_version": 2, "poll_id": poll_id, "generated_at_utc": now.isoformat(),
        "leaf_season_active": leaf, "rss_state": rss_state, "station_messages_state": message_state,
        "active_advisories": advisories[:10],
        "live_telemetry": {
            "state": rail_state, "api_connected": rail_state in ("ok", "partial"),
            "monitored_stations": list(STATIONS.values()), "station_status": coverage,
            "canceled_trains": canceled, "delayed_trains": delayed, "crowding_alerts": crowding,
        },
    }

    row = {
        "poll_id": poll_id, "observed_at_utc": now.isoformat(), "observed_at_et": local.isoformat(),
        "trigger": os.getenv("GITHUB_EVENT_NAME", "local"), "commute_window": local_window(local),
        "leaf_season": int(leaf), "raildata_state": rail_state,
        "stations_ok": "|".join(code for code in coverage if coverage[code] == "ok"),
        "stations_failed": "|".join(code for code in coverage if coverage[code] == "unavailable"),
        "rss_state": rss_state, "station_messages_state": message_state,
        "advisory_count": len(advisories) if rss_state == "ok" or message_stations else None,
        "advisory_categories_json": json.dumps(Counter(item["category"] for item in advisories), sort_keys=True, separators=(",", ":")) if rss_state == "ok" or message_stations else "",
        **weather,
    }
    if output["live_telemetry"]["api_connected"]:
        for key, name in BRANCHES.items():
            observed = [entry for entry in rows if entry["branch"] == name]
            row.update({
                f"{key}_board_rows": len(observed),
                f"{key}_known_outcome_rows": sum(entry["canceled"] or entry["seconds_late"] is not None for entry in observed),
                f"{key}_canceled_rows": sum(entry["canceled"] for entry in observed),
                f"{key}_delayed_rows": sum(entry["branch"] == name for entry in delayed),
                f"{key}_crowding_flags": sum(entry["branch"] == name for entry in crowding),
            })

    atomic_write(status, lambda target: target.write(json.dumps(output, indent=2, ensure_ascii=False) + "\n"))
    if not already_logged:
        append_poll(history, records, row)
    print(
        f"RailData: {rail_state} ({row['stations_ok'] or 'no stations'}); RSS: {rss_state}; "
        f"station messages: {message_state}; NWS: {row['nws_state']}. "
        f"Telemetry {'already logged' if already_logged else 'appended'} for {poll_id}."
    )


if __name__ == "__main__":
    main()
