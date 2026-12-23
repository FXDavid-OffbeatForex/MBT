"""examples/gold_mentions/tag_signals.py, with a mocked API (no network, no real key)."""
import http.client
import importlib.util
import io
import json
import urllib.error
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "examples" / "gold_mentions" / "tag_signals.py"
spec = importlib.util.spec_from_file_location("tag_signals", SCRIPT)
tag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tag)

HEADER = "time,symbol,timeframe,direction,entry,sl,tp,regime\n"

# Invented numbers: 7 days (Tue..Mon) ending the day before "today" minus one.
WEEK = {"2026-12-15": 100, "2026-12-16": 300, "2026-12-17": 110, "2026-12-18": 120,
        "2026-12-19": 20, "2026-12-20": 30, "2026-12-21": 90}


def body(counts):
    return {"success": True, "meta": None, "data": {
        "asset": {"class": "commodity", "identifier": "gold", "name": "Gold"},
        "kind": "mentions", "unit": "mentions per day", "days": 7,
        "series": [{"date": d, "value": v} for d, v in counts.items()]}}


class FakeApi:
    def __init__(self, payload=None, status=None, error=None):
        self.payload, self.status, self.requests = payload, status, []
        self.error = error

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        if self.status:
            body_of_error = io.BytesIO(json.dumps(self.error).encode())
            raise urllib.error.HTTPError(request.full_url, self.status, "x", {}, body_of_error)
        return io.BytesIO(json.dumps(self.payload).encode())


def write_signals(tmp_path, *rows):
    path = tmp_path / "signals.csv"
    path.write_text(HEADER + "".join(r + "\n" for r in rows), encoding="cp1252")
    return path


def row(day, symbol="XAUUSD", regime="", hour="10:00"):
    return f"{day.replace('-', '.')} {hour},{symbol},1h,LONG,2000,1990,2020,{regime}"


def read(path):
    lines = path.read_text(encoding="cp1252").splitlines()
    return lines[0].split(","), [line.split(",") for line in lines[1:]]


@pytest.fixture(autouse=True)
def default_days(monkeypatch):
    monkeypatch.delenv("ASSETFEED_DAYS", raising=False)


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("ASSETFEED_API_KEY", "test-key")


def test_asks_for_seven_days_of_gold_mentions_with_the_key_in_a_header(tmp_path, key):
    api = FakeApi(body(WEEK))
    tag.main([str(write_signals(tmp_path, row("2026-12-16")))], opener=api)
    (request,) = api.requests
    assert request.full_url == (
        "https://api.assetfeed.com/api/v2/get_chart_data"
        "?class=commodity&identifier=gold&kind=mentions&days=7")
    assert request.unredirected_hdrs["Authorization"] == "Bearer test-key"
    assert "Authorization" not in request.headers


def test_each_signal_gets_that_days_count_and_label(tmp_path, key):
    source = write_signals(tmp_path, row("2026-12-16"), row("2026-12-17"), row("2026-12-22"))
    before = source.read_bytes()
    tag.main([str(source)], opener=FakeApi(body(WEEK)))
    header, rows = read(tmp_path / "signals_mentions.csv")
    assert header == HEADER.strip().split(",") + ["gold_mentions"]
    assert [r[7:] for r in rows] == [["loud", "300"], ["quiet", "110"], ["no data", ""]]
    assert source.read_bytes() == before


def test_weekdays_are_not_compared_with_weekends():
    counts = {date.fromisoformat(d): v for d, v in WEEK.items()}
    # 90 is far above both weekend days but the lowest of the weekdays.
    assert tag.label_day(date(2026, 12, 21), counts) == "quiet"


def test_one_other_weekend_day_is_too_few_to_compare():
    counts = {date.fromisoformat(d): v for d, v in WEEK.items()}
    assert tag.label_day(date(2026, 12, 19), counts) == "unrated"
    assert tag.label_day(date(2026, 12, 20), counts) == "unrated"


def test_quiet_weekends_do_not_make_ordinary_days_loud():
    start = date(2026, 12, 1)
    counts = {}
    for i in range(21):
        day = start + timedelta(days=i)
        counts[day] = 20 if day.weekday() >= 5 else 100
    assert "loud" not in {tag.label_day(d, counts) for d in counts}


def test_only_nearby_days_count_as_usual():
    counts = {date(2026, 11, d): 1000 for d in (2, 3, 4, 5)}
    counts.update({date.fromisoformat(d): v for d, v in WEEK.items()})
    assert tag.label_day(date(2026, 12, 16), counts) == "loud"


def test_keeps_an_existing_regime_and_leaves_other_symbols_alone(tmp_path, key):
    source = write_signals(tmp_path, row("2026-12-16", regime="TRENDING"),
                           row("2026-12-16", symbol="EURUSD", regime="TRENDING"),
                           row("2026-12-16", symbol="GOLD.m"))
    tag.main([str(source)], opener=FakeApi(body(WEEK)))
    _, rows = read(tmp_path / "signals_mentions.csv")
    assert [r[7:] for r in rows] == [["TRENDING / loud", "300"], ["TRENDING", ""], ["loud", "300"]]


def test_days_fetched_earlier_stay_available(tmp_path, key):
    source = write_signals(tmp_path, row("2026-12-16"))
    tag.main([str(source)], opener=FakeApi(body(WEEK)))
    later = {f"2026-12-{d}": 100 for d in range(23, 30)}
    tag.main([str(source)], opener=FakeApi(body(later)))
    _, rows = read(tmp_path / "signals_mentions.csv")
    assert rows[0][8] == "300"
    cache = (tmp_path / "gold_daily_mentions.csv").read_text().splitlines()
    assert cache[0] == "date,mentions" and len(cache) == 1 + len(WEEK) + len(later)


def test_missing_values_are_not_zeros(tmp_path, key):
    counts = dict(WEEK, **{"2026-12-21": None})
    source = write_signals(tmp_path, row("2026-12-21"))
    tag.main([str(source)], opener=FakeApi(body(counts)))
    _, rows = read(tmp_path / "signals_mentions.csv")
    assert rows[0][7:] == ["no data", ""]


def test_without_a_key_nothing_is_requested(tmp_path, monkeypatch):
    monkeypatch.delenv("ASSETFEED_API_KEY", raising=False)
    api = FakeApi(body(WEEK))
    with pytest.raises(SystemExit, match="ASSETFEED_API_KEY"):
        tag.main([str(write_signals(tmp_path, row("2026-12-16")))], opener=api)
    assert api.requests == []


@pytest.mark.parametrize("api, message", [
    (FakeApi(status=401), "HTTP 401"),
    (FakeApi({"success": False, "error": {"message": "nope"}}), "unexpected"),
    (FakeApi(body({})), "unexpected"),
])
def test_a_bad_answer_stops_without_writing(tmp_path, key, api, message):
    with pytest.raises(SystemExit, match=message):
        tag.main([str(write_signals(tmp_path, row("2026-12-16")))], opener=api)
    assert [p.name for p in tmp_path.iterdir()] == ["signals.csv"]


def test_a_file_without_a_header_is_refused(tmp_path, key):
    source = tmp_path / "old.csv"
    source.write_text("2026.12.16 10:00,LONG,2000,1990,2020\n")
    with pytest.raises(SystemExit, match="header"):
        tag.main([str(source)], opener=FakeApi(body(WEEK)))


def test_mbt_report_splits_results_by_the_label(tmp_path, key, monkeypatch):
    from core import backtest, report_html, signals

    source = write_signals(tmp_path, row("2026-12-16"), row("2026-12-17"))
    tag.main([str(source)], opener=FakeApi(body(WEEK)))
    monkeypatch.setattr(signals, "load_config", lambda: {})
    monkeypatch.setattr(backtest, "load_config", lambda: {"slippage_points": 0})
    monkeypatch.setattr(backtest, "get_cost_price", lambda *a: 0.0)
    monkeypatch.setattr(report_html, "reports_dir", lambda: str(tmp_path))

    def bars(symbol, timeframe, since, entry, count):
        hit_target = since.day == 16
        return [{"time": since + timedelta(hours=1),
                 "high": 2025 if hit_target else 2001,
                 "low": 1999 if hit_target else 1985}]

    loaded = signals.load_signals(str(tmp_path / "signals_mentions.csv"))
    report = backtest.run_backtest(signals=loaded, fetch_fn=bars)
    assert report.by_regime["loud"]["win_rate"] == 100.0
    assert report.by_regime["quiet"]["win_rate"] == 0.0
    page = Path(report_html.render(report)).read_text(encoding="utf-8")
    assert "<td>loud</td>" in page and "<td>quiet</td>" in page


class BrokenApi:
    """The connection opens, then reading the body fails."""

    def __init__(self, error):
        self.error = error

    def __call__(self, request, timeout=None):
        class Body(io.BytesIO):
            def read(_, *args):
                raise self.error

        return Body()


@pytest.mark.parametrize("error", [http.client.IncompleteRead(b'{"succ'), ConnectionResetError("reset by peer")])
def test_a_cut_off_answer_stops_with_a_message(tmp_path, key, error):
    with pytest.raises(SystemExit, match="Could not reach AssetFeed"):
        tag.main([str(write_signals(tmp_path, row("2026-12-16")))], opener=BrokenApi(error))
    assert [p.name for p in tmp_path.iterdir()] == ["signals.csv"]


def test_an_infinite_count_stops_with_a_message(tmp_path, key):
    api = FakeApi(body({"2026-12-16": float("inf")}))
    with pytest.raises(SystemExit, match="unexpected"):
        tag.main([str(write_signals(tmp_path, row("2026-12-16")))], opener=api)


def test_more_days_can_be_requested(tmp_path, key, monkeypatch):
    monkeypatch.setenv("ASSETFEED_DAYS", "90")
    api = FakeApi(body(WEEK))
    tag.main([str(write_signals(tmp_path, row("2026-12-16")))], opener=api)
    assert api.requests[0].full_url.endswith("&days=90")


def test_a_day_count_the_api_does_not_accept_is_refused(tmp_path, key, monkeypatch):
    monkeypatch.setenv("ASSETFEED_DAYS", "60")
    api = FakeApi(body(WEEK))
    with pytest.raises(SystemExit, match="ASSETFEED_DAYS must be one of"):
        tag.main([str(write_signals(tmp_path, row("2026-12-16")))], opener=api)
    assert api.requests == []


@pytest.mark.parametrize("status, code, message", [
    (401, "invalid_api_key", "Invalid or revoked API key."),
    (429, "credits_exhausted", "You've used all your credits for this period."),
    (429, "rate_limited", "Try again in 30 seconds."),
    (403, "tier_restricted", "Your Free plan includes up to 7 days of history; you asked for 90."),
])
def test_a_refused_request_shows_the_reason(tmp_path, key, status, code, message):
    api = FakeApi(status=status, error={"success": False, "error": {"code": code, "message": message}})
    with pytest.raises(SystemExit) as stop:
        tag.main([str(write_signals(tmp_path, row("2026-12-16")))], opener=api)
    assert str(stop.value) == f"AssetFeed refused the request: HTTP {status} {code} {message}"
    assert [p.name for p in tmp_path.iterdir()] == ["signals.csv"]
