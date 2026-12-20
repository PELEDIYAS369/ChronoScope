"""NASA's ISS Live feed: TimeStamp to UTC, run slots, the channel list, merging recorded files, and the recorder."""

import csv
import gzip
import importlib.util
import json
import sys
import threading
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.chronoscope.ingestion import iss_live

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("iss_feed", ROOT / "scripts" / "iss_feed.py")
iss_feed = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(iss_feed)

UTC = timezone.utc


def t(*a):
    return datetime(*a, tzinfo=UTC)


# -- times ---------------------------------------------------------------------------------------------- #

def test_feed_time_counts_hours_from_31_december():
    # 19 December 2026 is day 353: 353 * 24 + 2 h 41 min
    assert iss_live.feed_time("8474.683333333333", t(2026, 12, 19, 2, 41, 5)) == pytest.approx(
        t(2026, 12, 19, 2, 41), abs=timedelta(milliseconds=1))
    assert iss_live.feed_time(24.0, t(2026, 1, 1, 0, 0, 3)) == t(2026, 1, 1)


def test_feed_time_picks_the_year_nearest_the_receipt():
    last_second = 365 * 24 + 23 + 59 / 60 + 59 / 3600              # 2026-12-31 23:59:59, received in 2027
    assert iss_live.feed_time(last_second, t(2027, 1, 1, 0, 0, 5)) == pytest.approx(
        t(2026, 12, 31, 23, 59, 59), abs=timedelta(milliseconds=1))
    first_second = 24 + 1 / 3600                                       # 2027-01-01 00:00:01, received just before
    assert iss_live.feed_time(first_second, t(2026, 12, 31, 23, 59, 58)) == pytest.approx(
        t(2027, 1, 1, 0, 0, 1), abs=timedelta(milliseconds=1))


@pytest.mark.parametrize("bad", [None, "", "abc", "nan", "inf", "-1", "9000"])
def test_feed_time_rejects_what_is_not_a_timestamp(bad):
    assert iss_live.feed_time(bad, t(2026, 12, 19)) is None


def test_names_tags_and_times():
    a, b = t(2026, 12, 19, 2, 41, 3), t(2026, 12, 19, 6, 11, 0)
    name = iss_live.file_name(a, b)
    assert name == "iss-live_20261219T024103Z_20261219T061100Z.csv.gz"
    assert iss_live.file_span(name) == (a, b)
    assert iss_live.file_span("some/dir/" + name) == (a, b)
    assert iss_live.file_span(name.replace(".csv.gz", ".json")) == (a, b)   # the run's summary
    assert iss_live.file_span("iss-live_20261219T024103Z.csv.gz") is None
    assert iss_live.file_span("channels.csv") is None
    assert iss_live.release_tag(t(2026, 12, 31, 23, 59)) == "iss-live-recordings-2026-12"
    assert iss_live.TAG_RE.match(iss_live.release_tag(t(2027, 1, 1)))
    for other in ("iss-live-test", "iss-live-2026-12", "iss-live-recordings-2026-12-x"):
        assert not iss_live.TAG_RE.match(other)
    assert iss_live.iso(t(2026, 12, 19, 2, 41, 3, 456789)) == "2026-12-19T02:41:03.456Z"


@pytest.mark.parametrize("now, stop", [
    (t(2026, 12, 19, 0, 41), t(2026, 12, 19, 4, 11)),          # on time
    (t(2026, 12, 19, 1, 20), t(2026, 12, 19, 4, 11)),          # 39 minutes late: same stop
    (t(2026, 12, 19, 3, 41), t(2026, 12, 19, 7, 11)),          # next slot
    (t(2026, 12, 19, 0, 30), t(2026, 12, 19, 1, 11)),          # before 00:41: yesterday's 21:41 slot
    (t(2026, 12, 31, 22, 0), t(2027, 1, 1, 1, 11)),
])
def test_slot_end(now, stop):
    assert iss_live.slot_end(now) == stop


@pytest.mark.parametrize("live, last, alive", [
    (120, t(2026, 12, 20, 9, 40), True),     # updates up to a minute ago
    (120, t(2026, 12, 20, 8, 41), True),     # the latest exactly an hour ago
    (120, t(2026, 12, 20, 8, 30), False),    # quiet for more than an hour
    (0, t(2026, 12, 20, 9, 40), False),      # only the last known values, no live update
    (0, None, False),
])
def test_feed_alive(live, last, alive):
    assert iss_live.feed_alive(live, last, t(2026, 12, 20, 9, 41)) is alive


def test_the_run_started_at_the_end_of_a_slot_records_the_next_slot():
    stop = iss_live.slot_end(t(2026, 12, 20, 9, 50))                  # a run of the 09:41 slot stops at 13:11
    hand_over = stop - timedelta(minutes=30)                          # and hands over at 12:41
    assert iss_live.slot_end(hand_over + timedelta(seconds=40)) == stop + timedelta(hours=3)


# -- rows ----------------------------------------------------------------------------------------------- #

def test_update_row():
    received = t(2026, 12, 19, 2, 41, 5, 250000)
    row = iss_live.update_row("S0000004", {"TimeStamp": "8474.683333333333", "Value": "187.4", "Status.Class": "24"},
                              received, snapshot=True)
    assert row == ["2026-12-19T02:41:00.000Z", "S0000004", "187.4", "24", "8474.683333333333",
                   "2026-12-19T02:41:05.250Z", "1"]
    row = iss_live.update_row("X", {"TimeStamp": None, "Value": None}, received)
    assert row == ["", "X", "", "", "", "2026-12-19T02:41:05.250Z", "0"]


def test_aos_share():
    t0 = t(2026, 12, 19, 3)
    changes = [(t0, "24"), (t0 + timedelta(minutes=30), "0"), (t0 + timedelta(minutes=45), "24")]
    assert iss_live.aos_share(changes, t0, t0 + timedelta(hours=1)) == pytest.approx(0.75)
    # before the first status the state is unknown, so that time does not count
    assert iss_live.aos_share(changes, t0 - timedelta(minutes=20), t0 + timedelta(hours=1)) == pytest.approx(0.75)
    assert iss_live.aos_share([], t0, t0 + timedelta(hours=1)) is None


PUI_XML = """<?xml version="1.0"?>
<PUIList>
  <Discipline name="ADCO">
    <Symbol><PUI>x</PUI><Public_PUI>USLAB000001</Public_PUI><Description>Control Moment Gyroscope (CMG)-1
      On-Line</Description><OPS_NOM>A</OPS_NOM><ENG_NOM>B</ENG_NOM><UNITS>N/A</UNITS>
      <ENUM>0=NOT IN USE; 1=IN USE</ENUM><Format_Spec>x</Format_Spec></Symbol>
  </Discipline>
  <Discipline name="ETHOS">
    <Symbol><Public_PUI>NODE2000007</Public_PUI><Description>Avionics Cooling Fluid Temp</Description>
      <UNITS>CNT</UNITS><ENUM/></Symbol>
    <Symbol><Public_PUI>USLAB000001</Public_PUI><Description>again</Description></Symbol>
    <Symbol><Public_PUI></Public_PUI></Symbol>
  </Discipline>
</PUIList>"""


def test_channel_list(tmp_path):
    rows = iss_live.parse_channel_list(PUI_XML)
    assert [r["channel"] for r in rows] == ["USLAB000001", "NODE2000007"]
    assert rows[0] == {"channel": "USLAB000001", "discipline": "ADCO",
                       "description": "Control Moment Gyroscope (CMG)-1 On-Line", "units": "N/A",
                       "enum": "0=NOT IN USE; 1=IN USE", "ops_name": "A", "eng_name": "B"}
    assert rows[1]["enum"] == "" and rows[1]["ops_name"] == ""
    iss_live.write_channels(rows, tmp_path / "c.csv")
    assert iss_live.read_channels(tmp_path / "c.csv") == rows


def test_saved_channel_list_is_usable():
    rows = iss_live.read_channels()
    names = [r["channel"] for r in rows]
    assert len(names) >= 250 and len(set(names)) == len(names)
    assert iss_live.TIME_CHANNEL in names and "S0000004" in names
    assert all(n and " " not in n for n in names)


# -- merging recorded files ------------------------------------------------------------------------------ #

def _gz(path, rows):
    with gzip.open(path, "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(iss_live.COLUMNS)
        w.writerows(rows)
    return path


def test_merge_keeps_each_update_once(tmp_path):
    a = _gz(tmp_path / iss_live.file_name(t(2026, 12, 19, 0, 41), t(2026, 12, 19, 4, 11)), [
        ["2026-12-19T04:00:00.000Z", "S0000004", "10.5", "", "", "2026-12-19T04:00:01.000Z", "0"],
        ["2026-12-19T04:05:00.000Z", "S0000004", "11.0", "", "", "2026-12-19T04:05:01.000Z", "0"],
        ["2026-12-19T04:05:00.000Z", "TIME_000001", "x", "24", "", "2026-12-19T04:05:01.000Z", "0"],
        ["", "S0000003", "1", "", "", "2026-12-19T04:06:00.000Z", "0"],                        # no time: dropped
    ])
    b = _gz(tmp_path / iss_live.file_name(t(2026, 12, 19, 3, 41), t(2026, 12, 19, 7, 11)), [
        ["2026-12-19T04:05:00.000Z", "S0000004", "11.0", "", "", "2026-12-19T03:41:20.000Z", "1"],  # snapshot, earlier
        ["2026-12-19T04:05:00.000Z", "S0000004", "11.0", "", "", "2026-12-19T04:05:01.200Z", "0"],
        ["2026-12-19T05:00:00.000Z", "S0000004", "12.0", "", "", "2026-12-19T05:00:01.000Z", "0"],
        ["2026-12-19T04:02:00.000Z", "S0000003", "7", "", "", "2026-12-19T04:02:01.000Z", "0"],
    ])
    df = iss_live.merge([a, b])
    assert list(df.columns) == list(iss_live.COLUMNS)
    assert df[["time_utc", "channel", "value"]].values.tolist() == [
        ["2026-12-19T04:00:00.000Z", "S0000004", "10.5"],
        ["2026-12-19T04:02:00.000Z", "S0000003", "7"],
        ["2026-12-19T04:05:00.000Z", "S0000004", "11.0"],
        ["2026-12-19T04:05:00.000Z", "TIME_000001", "x"],
        ["2026-12-19T05:00:00.000Z", "S0000004", "12.0"],
    ]
    assert df.loc[2, "received_utc"] == "2026-12-19T03:41:20.000Z"   # the first one received is kept
    cut = iss_live.merge([a, b], start=datetime(2026, 12, 19, 4, 1), end=t(2026, 12, 19, 5))
    assert cut["time_utc"].tolist() == ["2026-12-19T04:02:00.000Z", "2026-12-19T04:05:00.000Z",
                                        "2026-12-19T04:05:00.000Z"]
    assert iss_live.merge([]).empty


def test_merge_command_writes_a_file_pilot_can_read(tmp_path):
    a = _gz(tmp_path / iss_live.file_name(t(2026, 12, 19, 0, 41), t(2026, 12, 19, 4, 11)), [
        ["2026-12-19T04:00:00.000Z", "S0000004", "10.5", "", "", "2026-12-19T04:00:01.000Z", "0"],
        ["2026-12-19T04:00:00.000Z", "S0000004", "10.5", "", "", "2026-12-19T04:00:01.500Z", "0"],
    ])
    out = tmp_path / "out" / "merged.csv.gz"
    assert iss_feed.main(["merge", str(a), "--out", str(out)]) == 0
    with gzip.open(out, "rt") as f:
        assert len(f.read().strip().splitlines()) == 2

    from src.chronoscope.pilot.config import load_config
    from src.chronoscope.pilot.files import read_file
    cfg = load_config(ROOT / "examples" / "pilot" / "iss_live.yaml")
    cfg.source["path"] = str(out)
    channels, dropped = read_file(out, cfg)
    assert dropped == 0 and list(channels) == ["S0000004"] and channels["S0000004"].iloc[0] == "10.5"


def test_archive_rows_name_the_columns_after_the_file():
    one = "1754470860,485727.0625\n1754470920,undefined\nnot a time,1\n"
    assert list(iss_live.archive_rows("spacecraft_state/total_mass.csv", one)) == [
        ("2025-08-06T09:01:00.000Z", "total_mass", "485727.0625")]
    four = "1754470860,6601,undefined,6600, 6599\n"
    assert list(iss_live.archive_rows("control_moment_gyroscopes/cmg_wheel_speed.csv", four)) == [
        ("2025-08-06T09:01:00.000Z", "cmg_wheel_speed_1", "6601"),
        ("2025-08-06T09:01:00.000Z", "cmg_wheel_speed_3", "6600"),
        ("2025-08-06T09:01:00.000Z", "cmg_wheel_speed_4", "6599")]
    assert len(iss_live.ARCHIVE_FILES) == 41 and len(set(iss_live.ARCHIVE_FILES)) == 41


def test_archive_writes_one_file_that_the_pilot_kit_ingests(tmp_path, monkeypatch):
    texts = {"spacecraft_state/total_mass.csv": "1754470860,485727.0625\n1754470920,472008.34375\n",
             "control_moment_gyroscopes/cmg_wheel_speed.csv": "1754470860,6601,6600\n"}
    urls = []
    monkeypatch.setattr(iss_live, "ARCHIVE_FILES", tuple(texts))
    monkeypatch.setattr(iss_feed, "_fetch_text", lambda url: urls.append(url) or texts[url.split("/abc1234/", 1)[1]])
    out = tmp_path / "iss_archive" / "2025-08.csv.gz"
    assert iss_feed.main(["archive", "--out", str(out), "--commit", "abc1234"]) == 0
    assert urls[0] == ("https://raw.githubusercontent.com/iss-dashboard/ISS-Telemetry-Data/abc1234/"
                       "spacecraft_state/total_mass.csv")

    from src.chronoscope.pilot.config import load_config
    from src.chronoscope.pilot.sources import ingest
    from src.chronoscope.pilot.store import Store
    (tmp_path / "iss_archive.yaml").write_text(
        (ROOT / "examples" / "pilot" / "iss_archive.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    store = Store(tmp_path / "store", create=True)
    ingest(load_config(tmp_path / "iss_archive.yaml"), store, log=lambda *_: None)
    assert sorted(store.channels) == ["cmg_wheel_speed_1", "cmg_wheel_speed_2", "total_mass"]


@pytest.mark.parametrize("token", [None, "secret"])
def test_get_reads_the_monthly_releases_and_the_draft_month_with_a_token(tmp_path, monkeypatch, token):
    def rec(start, end):
        return {"name": iss_live.file_name(start, end), "size": 1, "url": "api", "browser_download_url": "dl"}

    nov = rec(t(2026, 11, 30, 23, 41), t(2026, 12, 1, 3, 11))
    dec = rec(t(2026, 12, 19, 6, 41), t(2026, 12, 19, 10, 11))
    test_run = rec(t(2026, 12, 19, 4, 0), t(2026, 12, 19, 4, 10))
    late = rec(t(2026, 12, 25, 0, 41), t(2026, 12, 25, 4, 11))
    releases = [
        {"tag_name": "iss-live-test", "draft": True, "assets": [test_run]},
        {"tag_name": "iss-live-recordings-2026-12", "draft": True, "assets": [dec, late]},
        {"tag_name": "iss-live-recordings-2026-12", "draft": True, "assets": [dec]},     # a second draft
        {"tag_name": "iss-live-recordings-2026-11", "draft": False, "assets": [nov]},
    ]
    seen = []

    def api(url, tok):
        assert tok == token
        # GitHub lists drafts only to a token with push access
        return [r for r in releases if tok or not r["draft"]] if url.endswith("page=1") else []

    def download(asset, dest, tok):
        seen.append((asset["name"], asset["_draft"]))
        _, end = iss_live.file_span(asset["name"])
        _gz(dest, [[iss_live.iso(end - timedelta(minutes=6)), "S0000004", "1", "", "",
                    iss_live.iso(end - timedelta(minutes=5)), "0"]])

    monkeypatch.setattr(iss_feed, "_api", api)
    monkeypatch.setattr(iss_feed, "_download", download)
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    if token:
        monkeypatch.setenv("GH_TOKEN", token)
    out = tmp_path / "span.csv.gz"
    code = iss_feed.main(["get", "--start", "2026-12-01", "--end", "2026-12-20", "--out", str(out),
                          "--cache", str(tmp_path / "cache")])
    assert code == 0
    if token:   # the draft month once, the test release and files outside the span never
        assert sorted(seen) == [(nov["name"], False), (dec["name"], True)]
    else:
        assert seen == [(nov["name"], False)]
    with gzip.open(out, "rt") as f:
        assert len(f.read().strip().splitlines()) == 1 + len(seen)


def _run(run_id, started, event="schedule"):
    return {"id": run_id, "event": event, "run_started_at": started}


@pytest.mark.parametrize("others, busy", [
    ([], "false"),                                                   # no other recording
    ([_run(1, "2026-12-19T12:46:00Z")], "true"),                     # records until 16:11, long after 14:27
    ([_run(1, "2026-12-19T09:46:00Z")], "false"),                    # stops at 13:11: take over now
    ([_run(1, "2026-12-19T12:46:00Z", "pull_request")], "false"),    # pull request test runs do not count
    ([_run(9, "2026-12-19T13:41:30Z")], "false"),                    # started after this run: it defers
    ([_run(3, "2026-12-19T13:41:20Z")], "true"),                     # started together: the lower id records
])
def test_busy_lets_one_run_record_at_a_time(tmp_path, monkeypatch, others, busy):
    me = _run(5, "2026-12-19T13:41:20Z")
    monkeypatch.setattr(iss_feed, "_api", lambda url, token: {"workflow_runs": others + [me]})
    monkeypatch.setattr(iss_feed, "now_utc", lambda: t(2026, 12, 19, 13, 42))
    monkeypatch.setenv("GITHUB_RUN_ID", "5")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    assert iss_feed.main(["busy", "--repo", "o/r"]) == 0
    assert (tmp_path / "out").read_text().strip() == f"busy={busy}"


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_dispatch_next_starts_the_workflow_on_main(monkeypatch):
    sent = []
    monkeypatch.setattr(iss_feed.urllib.request, "urlopen", lambda req, timeout: sent.append(req) or _Response())
    assert iss_feed.dispatch_next("o/r", "iss-live.yml", "main", "tok", "77") is None
    (req,) = sent
    assert req.full_url == "https://api.github.com/repos/o/r/actions/workflows/iss-live.yml/dispatches"
    assert req.get_method() == "POST" and req.get_header("Authorization") == "Bearer tok"
    assert json.loads(req.data) == {"ref": "main", "inputs": {"minutes": "0", "after_run": "77"}}


def test_dispatch_next_says_why_it_could_not(monkeypatch):
    def refuse(req, timeout):
        raise iss_feed.urllib.error.HTTPError(req.full_url, 403, "Resource not accessible by integration", {}, None)

    monkeypatch.setattr(iss_feed.urllib.request, "urlopen", refuse)
    assert "403" in iss_feed.dispatch_next("o/r", "iss-live.yml", "main", "tok")
    assert iss_feed.dispatch_next("o/r", "iss-live.yml", "main", None) == "no GITHUB_TOKEN"


def test_busy_records_anyway_when_github_cannot_be_asked(tmp_path, monkeypatch, capsys):
    def fail(url, token):
        raise OSError("no route")

    monkeypatch.setattr(iss_feed, "_api", fail)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    assert iss_feed.main(["busy", "--repo", "o/r"]) == 0
    assert (tmp_path / "out").read_text().strip() == "busy=false"
    assert "recording anyway" in capsys.readouterr().out


# -- the recorder, against a stand-in for the Lightstreamer client ----------------------------------------- #

class _Update:
    def __init__(self, name, values, snapshot=False):
        self.name, self.values, self.snapshot = name, values, snapshot

    def getItemName(self):
        return self.name

    def getValue(self, field):
        return self.values.get(field)

    def isSnapshot(self):
        return self.snapshot


def _fake_lightstreamer(refuse_unfiltered: bool = False, silent: bool = False, connects: bool = True):
    mod = types.ModuleType("lightstreamer.client")
    log = {"subscriptions": [], "status": []}

    class ClientListener:   # like the library's: every callback does nothing unless overridden
        def onStatusChange(self, status):
            pass

        def onServerError(self, code, message):
            pass

    class SubscriptionListener:
        def __getattr__(self, name):
            if name.startswith("on"):
                return lambda *a: None
            raise AttributeError(name)

    class Subscription:
        def __init__(self, mode, items, fields):
            self.mode, self.items, self.fields = mode, items, fields
            self.freq = self.buffer = self.snapshot = None
            self.listeners = []

        def setRequestedSnapshot(self, v):
            self.snapshot = v

        def setRequestedMaxFrequency(self, v):
            self.freq = v

        def setRequestedBufferSize(self, v):
            self.buffer = v

        def addListener(self, listener):
            self.listeners.append(listener)

    class _Options:
        def setSlowingEnabled(self, v):
            log["slowing"] = v

    class LightstreamerClient:
        def __init__(self, server, adapter):
            log["server"], log["adapter"] = server, adapter
            self.connectionOptions = _Options()
            self.listeners = []

        def addListener(self, listener):
            self.listeners.append(listener)

        def connect(self):
            for listener in self.listeners:
                listener.onStatusChange("CONNECTED:WS-STREAMING" if connects else "DISCONNECTED:WILL-RETRY")

        def disconnect(self):
            for listener in self.listeners:
                listener.onStatusChange("DISCONNECTED")

        def unsubscribe(self, sub):
            pass

        def subscribe(self, sub):
            log["subscriptions"].append(sub)

            def feed():
                time.sleep(0.05)
                (lst,) = sub.listeners
                if refuse_unfiltered and sub.freq == "unfiltered":
                    lst.onSubscriptionError(24, "unfiltered dispatching not allowed")
                    return
                lst.onSubscription()
                if silent or not connects:
                    return
                now = datetime.now(UTC)
                hours = (now - datetime(now.year - 1, 12, 31, tzinfo=UTC)).total_seconds() / 3600
                lst.onItemUpdate(_Update("TIME_000001", {"TimeStamp": f"{hours:.9f}", "Value": "353:02:41",
                                                         "Status.Class": "24"}, snapshot=True))
                lst.onItemUpdate(_Update("S0000004", {"TimeStamp": f"{hours - 1:.9f}", "Value": "187.4"},
                                         snapshot=True))
                for i in range(5):
                    lst.onItemUpdate(_Update("S0000004", {"TimeStamp": f"{hours + i / 3600:.9f}",
                                                          "Value": f"{188 + i}"}))
                lst.onItemLostUpdates("S0000004", 2, 3)

            threading.Thread(target=feed, daemon=True).start()

    for c in (ClientListener, SubscriptionListener, Subscription, LightstreamerClient):
        setattr(mod, c.__name__, c)
    pkg = types.ModuleType("lightstreamer")
    pkg.client = mod
    return pkg, mod, log


@pytest.mark.parametrize("refuse", [False, True])
def test_record_with_a_stand_in_client(tmp_path, monkeypatch, refuse):
    pkg, mod, log = _fake_lightstreamer(refuse)
    monkeypatch.setitem(sys.modules, "lightstreamer", pkg)
    monkeypatch.setitem(sys.modules, "lightstreamer.client", mod)
    monkeypatch.setattr(iss_feed, "POLL_SECONDS", 0.02)
    monkeypatch.setattr(iss_feed, "SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(iss_feed, "load_channels", lambda: ([{"channel": "S0000004"}], "test"))
    out_file = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out_file))

    assert iss_feed.main(["record", "--out", str(tmp_path / "rec"), "--minutes", "0.01"]) == 0

    assert log["server"] == iss_live.SERVER and log["adapter"] == iss_live.ADAPTER_SET and log["slowing"] is False
    subs = log["subscriptions"]
    assert subs[0].freq == "unfiltered" and subs[0].items == ["S0000004", "TIME_000001"]
    assert len(subs) == (2 if refuse else 1)
    if refuse:
        assert subs[1].freq is None and subs[1].buffer == "unlimited"
    outputs = dict(line.split("=", 1) for line in out_file.read_text().splitlines())
    gz = tmp_path / "rec" / outputs["file"]
    assert iss_live.file_span(gz.name) and outputs["tag"].startswith("iss-live-")
    assert not (tmp_path / "rec" / "recording.csv").exists()
    with gzip.open(gz, "rt", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 7 and [r["snapshot"] for r in rows[:2]] == ["1", "1"]
    assert {r["channel"] for r in rows} == {"S0000004", "TIME_000001"}
    assert all(r["time_utc"].endswith("Z") for r in rows)
    summary = json.loads((tmp_path / "rec" / outputs["summary"]).read_text())
    assert summary["rows"] == 7 and summary["snapshot_rows"] == 2 and summary["lost_updates"] == 3
    assert summary["dispatching"] == ("buffered" if refuse else "unfiltered")
    assert summary["signal_acquired_share"] == pytest.approx(1.0)
    assert summary["channels_with_updates"] == 2 and summary["failed"] is None
    assert (tmp_path / "rec" / "channels.csv").exists()


@pytest.mark.parametrize("silent, connects, code", [(True, True, 0), (False, False, 1)])
def test_record_when_the_feed_is_silent_or_unreachable(tmp_path, monkeypatch, silent, connects, code):
    pkg, mod, log = _fake_lightstreamer(silent=silent, connects=connects)
    monkeypatch.setitem(sys.modules, "lightstreamer", pkg)
    monkeypatch.setitem(sys.modules, "lightstreamer.client", mod)
    monkeypatch.setattr(iss_feed, "POLL_SECONDS", 0.02)
    monkeypatch.setattr(iss_feed, "SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(iss_feed, "load_channels", lambda: ([{"channel": "S0000004"}], "test"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "gh_output"))

    args = ["record", "--out", str(tmp_path / "rec"), "--minutes", "5", "--connect-minutes", "0.005",
            "--silent-minutes", "0.005"]
    t0 = time.monotonic()
    assert iss_feed.main(args) == code
    assert time.monotonic() - t0 < 30   # stopped early, not after 5 minutes
    files = sorted(p.name for p in (tmp_path / "rec").iterdir())
    assert not any(f.endswith(".csv.gz") for f in files)
    (summary,) = [f for f in files if f.endswith(".json")]
    assert iss_live.file_span(summary)
    s = json.loads((tmp_path / "rec" / summary).read_text())
    assert s["rows"] == 0 and s["file"] is None
    assert s["feed_silent"] is silent
    assert (s["failed"] is None) is connects
    if not connects:
        assert "could not connect" in s["failed"]


@pytest.mark.parametrize("silent, extra, handed", [
    (False, ["--hand-over"], True),                      # the feed sends: start the next run at the slot's end
    (True, ["--hand-over"], False),                      # silent: leave it to the schedule
    (False, [], False),                                  # not asked to (pull requests, branches, by hand)
    (False, ["--hand-over", "--minutes", "0.02"], False),   # a fixed length is not a slot
])
def test_record_hands_over_to_the_next_run(tmp_path, monkeypatch, silent, extra, handed):
    pkg, mod, log = _fake_lightstreamer(silent=silent)
    monkeypatch.setitem(sys.modules, "lightstreamer", pkg)
    monkeypatch.setitem(sys.modules, "lightstreamer.client", mod)
    monkeypatch.setattr(iss_feed, "POLL_SECONDS", 0.02)
    monkeypatch.setattr(iss_feed, "SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(iss_feed, "load_channels", lambda: ([{"channel": "S0000004"}], "test"))
    monkeypatch.setattr(iss_live, "slot_end", lambda now, *a: now + timedelta(seconds=1.2))  # a short slot
    calls = []
    monkeypatch.setattr(iss_feed, "dispatch_next", lambda *a: calls.append(a))
    for k, v in {"GITHUB_TOKEN": "tok", "GITHUB_RUN_ID": "77", "GITHUB_REF_NAME": "main",
                 "GITHUB_OUTPUT": str(tmp_path / "gh_output")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("GH_TOKEN", raising=False)

    args = ["record", "--out", str(tmp_path / "rec"), "--overlap-minutes", "0.01", "--silent-minutes", "0.005",
            "--repo", "o/r"] + extra
    assert iss_feed.main(args) == 0
    assert calls == ([("o/r", "iss-live.yml", "main", "tok", "77")] if handed else [])
    outputs = dict(line.split("=", 1) for line in (tmp_path / "gh_output").read_text().splitlines())
    summary = json.loads((tmp_path / "rec" / outputs["summary"]).read_text())
    assert summary["hand_over"] == ("started the next run" if handed else None)
    assert summary["feed_silent"] is silent


@pytest.mark.parametrize("silent, code", [(False, 0), (True, 1)])
def test_check_with_a_stand_in_client(monkeypatch, capsys, silent, code):
    pkg, mod, log = _fake_lightstreamer(silent=silent)
    monkeypatch.setitem(sys.modules, "lightstreamer", pkg)
    monkeypatch.setitem(sys.modules, "lightstreamer.client", mod)
    monkeypatch.setattr(iss_feed, "SETTLE_SECONDS", 0.05)
    monkeypatch.setenv("GITHUB_OUTPUT", "")
    assert iss_feed.main(["check", "--seconds", "0.3"]) == code
    out = capsys.readouterr().out
    assert "client: CONNECTED:WS-STREAMING" in out and "demo: subscribed" in out
    assert "client: DISCONNECTED" not in out   # nothing printed from the client's threads at the end


def test_finish_keeps_a_cut_off_recording(tmp_path):
    out = tmp_path / "rec"
    out.mkdir()
    with open(out / "recording.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(iss_live.COLUMNS)
        w.writerow(["2026-12-19T04:00:00.000Z", "S0000004", "1", "", "", "2026-12-19T04:00:01.000Z", "0"])
        w.writerow(["2026-12-19T04:10:00.000Z", "S0000004", "2", "", "", "2026-12-19T04:10:02.000Z", "0"])
    assert iss_feed.main(["finish", str(out)]) == 0
    assert [p.name for p in out.iterdir()] == ["iss-live_20261219T040001Z_20261219T041002Z.csv.gz"]
    assert iss_feed.main(["finish", str(out)]) == 0   # nothing left to do
    assert iss_feed.main(["tag", "iss-live_20261219T040001Z_20261219T041002Z.csv.gz"]) == 0
