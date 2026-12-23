"""
Label logged gold signals by how much gold was talked about that day.

    python examples/gold_mentions/tag_signals.py path/to/signals.csv

Reads daily gold mention counts from AssetFeed (key in ASSETFEED_API_KEY) and
writes signals_mentions.csv next to your file, with the label in the `regime`
column, so the MBT report splits results under "By Regime". The script asks for
7 days; ASSETFEED_DAYS can raise that. See README.md.
"""

import csv
import http.client
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from statistics import median

URL = ("https://api.assetfeed.com/api/v2/get_chart_data"
       "?class=commodity&identifier=gold&kind=mentions&days=")
ALLOWED_DAYS = ("3", "7", "14", "30", "90", "180", "365")   # windows the API accepts
CACHE_NAME = "gold_daily_mentions.csv"
NEARBY = timedelta(days=7)   # "usual" is taken from days at most this far away
MIN_OTHER_DAYS = 3


def history_days():
    """Days to request: ASSETFEED_DAYS, or 7."""
    days = os.environ.get("ASSETFEED_DAYS", "").strip() or "7"
    if days not in ALLOWED_DAYS:
        raise SystemExit(f"ASSETFEED_DAYS must be one of {', '.join(ALLOWED_DAYS)} (got {days!r}).")
    return days


def refusal(error):
    """Say why a request was refused, with the API's own words when it has any."""
    try:
        reason = json.load(error)["error"]
        if isinstance(reason, dict):
            reason = " ".join(str(reason[k]) for k in ("code", "message") if reason.get(k))
    except (OSError, http.client.HTTPException, AttributeError, KeyError, TypeError, ValueError):
        reason = ""
    return f"AssetFeed refused the request: HTTP {error.code} {reason}".rstrip()


def fetch_mentions(key, opener=urllib.request.urlopen):
    """Return {date: mentions} for the latest days AssetFeed has for this key."""
    request = urllib.request.Request(URL + history_days(), headers={"User-Agent": "mbt-gold-mentions"})
    # Unredirected, so the key is never forwarded to another host.
    request.add_unredirected_header("Authorization", "Bearer " + key)
    try:
        with opener(request, timeout=30) as response:
            payload = json.load(response)
        counts = {date.fromisoformat(point["date"]): int(point["value"])
                  for point in payload["data"]["series"] if point["value"] is not None}
    except urllib.error.HTTPError as error:
        raise SystemExit(refusal(error))
    except (OSError, http.client.HTTPException) as error:
        raise SystemExit(f"Could not reach AssetFeed: {error}")
    except (KeyError, TypeError, ValueError, OverflowError):
        counts = {}
    if not counts:
        raise SystemExit("AssetFeed sent an unexpected answer: no daily mention counts in it.")
    return counts


def load_cache(path):
    if not path.is_file():
        return {}
    with open(path, newline="") as f:
        return {date.fromisoformat(r["date"]): int(r["mentions"]) for r in csv.DictReader(f)}


def save_cache(path, counts):
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["date", "mentions"])
        writer.writerows((day.isoformat(), counts[day]) for day in sorted(counts))


def label_day(day, counts):
    """'loud' or 'quiet' against the usual for that kind of day.

    Weekdays are compared with weekdays and weekends with weekends, because
    a weekend's lower chatter says nothing about a Tuesday.
    """
    if day not in counts:
        return "no data"
    weekend = day.weekday() >= 5
    others = [value for other, value in counts.items()
              if other != day and abs(other - day) <= NEARBY
              and (other.weekday() >= 5) == weekend]
    if len(others) < MIN_OTHER_DAYS:
        return "unrated"
    return "loud" if counts[day] > median(others) else "quiet"


def is_gold(symbol):
    return symbol.strip().upper().startswith(("XAU", "GOLD"))


def signal_day(stamp):
    try:
        return date.fromisoformat(stamp.strip()[:10].replace(".", "-"))
    except ValueError:
        return None


def tag_rows(header, rows, counts):
    names = [name.strip().lower() for name in header]
    if "regime" not in names:
        header, names = header + ["regime"], names + ["regime"]
    time, symbol, regime = names.index("time"), names.index("symbol"), names.index("regime")

    tagged = []
    for row in rows:
        row = row + [""] * (len(names) - len(row))
        day = signal_day(row[time])
        mentions = ""
        if day and is_gold(row[symbol]):
            label = label_day(day, counts)
            row[regime] = f"{row[regime]} / {label}" if row[regime] else label
            mentions = str(counts.get(day, ""))
        tagged.append(row[:len(names)] + [mentions])
    return header + ["gold_mentions"], tagged


def main(argv=None, opener=urllib.request.urlopen):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        raise SystemExit("usage: python tag_signals.py path/to/signals.csv")
    source = Path(argv[0])
    # Same encoding MBT reads signal files with.
    with open(source, encoding="cp1252", errors="replace", newline="") as f:
        rows = [row for row in csv.reader(f) if row]
    names = [name.strip().lower() for name in rows[0]] if rows else []
    if "time" not in names or "symbol" not in names:
        raise SystemExit(f"{source} needs a header row with time and symbol columns "
                         "(SignalLogger.mqh writes one).")
    if "gold_mentions" in names:
        raise SystemExit("This file is already labelled. Run on your original signals file.")

    key = os.environ.get("ASSETFEED_API_KEY", "").strip()
    if not key:
        raise SystemExit("Set the ASSETFEED_API_KEY environment variable first.")

    fetched = fetch_mentions(key, opener)
    cache = source.parent / CACHE_NAME
    counts = {**load_cache(cache), **fetched}
    save_cache(cache, counts)

    header, tagged = tag_rows(rows[0], rows[1:], counts)
    target = source.with_name(f"{source.stem}_mentions.csv")
    with open(target, "w", encoding="cp1252", errors="replace", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(tagged)

    covered = sum(1 for row in tagged if row[-1])
    print(f"Mentions known for {min(counts)} to {max(counts)}. "
          f"{covered} of {len(tagged)} signals have a count.")
    print(f"Wrote {target}")


if __name__ == "__main__":
    main()
