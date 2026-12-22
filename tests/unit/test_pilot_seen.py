"""Reports that show the team's own past events with their cause and fix."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import seen
from src.chronoscope.pilot.config import load_config
from src.chronoscope.pilot.ranking import rank
from src.chronoscope.pilot.report import html, markdown
from src.chronoscope.pilot.store import Store

T0, HOUR = pd.Timestamp("2026-01-01"), pd.Timedelta("1h")
HEATER, RADIO, NOW = (T0 + pd.Timedelta(days=d) for d in (20, 30, 38))
YAML = f"""
name: MySat
source: {{type: csv, path: x.csv, time_column: time}}
known_events:
  - {{start: "{HEATER}", end: "{HEATER + HOUR}", name: Heater stuck, cause: "relay | <K3>\\n did not open.", fix: power cycle}}
  - {{start: "{RADIO}", end: "{RADIO + HOUR}"}}
"""


def _store(tmp_path, now=("temp", "heater"), text=YAML, days=40):
    rng, idx = np.random.default_rng(0), pd.date_range(T0, periods=288 * days, freq="5min")
    data = {c: pd.Series(rng.normal(size=len(idx)), index=idx) for c in ("volt", "temp", "heater", "radio", "gyro")}
    for at, channels in ((HEATER, ("temp", "heater")), (RADIO, ("radio",)), (NOW, now)):
        for c in channels:
            data[c].loc[at:at + HOUR] += 60
    (tmp_path / "m.yaml").write_text(text, encoding="utf-8")
    s = Store(tmp_path / "s", create=True)
    s.configure(load_config(tmp_path / "m.yaml"))
    s.append(data)
    return s


def test_the_similar_event_comes_first_with_its_notes(tmp_path):
    s = _store(tmp_path)
    r = rank(s, NOW, NOW + HOUR)
    assert r.past == [(HEATER, HEATER + HOUR), (RADIO, RADIO + HOUR)]
    m = seen.matches(s, r)
    assert [x.close for x in m] == [True, False] and set(m[0].shared) == {"temp", "heater"}
    line, = seen.lines(s, r)
    assert line.startswith("Heater stuck (2026-01-21 00:00 to 2026-01-21 01:00 UTC): ")
    assert line.endswith("Cause then: relay | <K3> did not open. Fix then: power cycle.")
    assert "relay \\| &lt;K3>" in markdown(s, r)
    page = html(s, r)
    assert "relay | &lt;K3&gt; did not open" in page and "<K3>" not in page


def test_past_scores_equal_a_ranking_made_with_the_same_history(tmp_path):
    s = _store(tmp_path)
    r = rank(s, NOW, NOW + HOUR)
    again = {x.channel: x.score for x in rank(s, RADIO, RADIO + HOUR).ranked}
    assert r.past_scores["radio"][1] > 3.29 and again["radio"] > 3.29
    assert r.past_scores["volt"][1] == pytest.approx(again["volt"], abs=1)  # another reference, so not the same number


def test_a_new_kind_of_event(tmp_path):
    line, = seen.lines(s := _store(tmp_path, now=("gyro",)), rank(s, NOW, NOW + HOUR))
    assert line.startswith("None of the 2 past events compared looks like this one. The nearest is only ")
    assert line.endswith("% alike. This may be a new kind of problem.")


def test_when_no_channel_stood_out(tmp_path):
    line, = seen.lines(s := _store(tmp_path, now=()), rank(s, NOW, NOW + HOUR))
    assert line == "No channel stood out, so there is nothing to compare past events with."


def test_an_event_without_notes(tmp_path):
    line, = seen.lines(s := _store(tmp_path, now=("radio",)), rank(s, NOW, NOW + HOUR))
    assert line.endswith("Unusual in both: radio. No cause or fix is written down for it.")


def test_without_a_list_and_for_the_event_itself(tmp_path):
    (tmp_path / "a").mkdir()
    s = _store(tmp_path / "a", text=YAML.split("known_events")[0])
    assert seen.lines(s, rank(s, NOW, NOW + HOUR))[0].startswith("No past events to compare with.")
    (tmp_path / "b").mkdir()
    s = _store(tmp_path / "b")
    r = rank(s, HEATER, HEATER + HOUR)
    assert r.past == [] and seen.lines(s, r)[0].startswith("No listed past event has enough history")


def test_the_direction_counts(tmp_path):
    s = _store(tmp_path, now=("radio",))
    kind, x = s.load("radio")
    x.loc[NOW:NOW + HOUR] -= 120
    s2 = Store(tmp_path / "s2", create=True)
    s2.configure(load_config(tmp_path / "m.yaml"))
    s2.append({c: x if c == "radio" else s.load(c)[1] for c in s.channels})
    r = rank(s2, NOW, NOW + HOUR)
    assert r.ranked[0].channel == "radio" and r.ranked[0].up == -1 and r.past_scores["radio"][1] > 0
    assert not seen.matches(s2, r)[0].close


def test_the_same_command_before_both(tmp_path):
    s = _store(tmp_path)
    t = pd.date_range(T0, periods=39 * 48, freq="30min")
    log = pd.DataFrame({"time": [*t, HEATER - pd.Timedelta("5min"), NOW - pd.Timedelta("5min")],
                        "name": ["PING"] * len(t) + ["HEATER_ON"] * 2}).sort_values("time")
    log.to_parquet(s.root / "commands.parquet", index=False)
    r = rank(s, NOW, NOW + HOUR)
    m = seen.matches(s, r)
    assert m[0].close and m[0].command == "HEATER_ON" and m[1].command == ""
    assert "Command HEATER_ON was sent just before both." in seen.lines(s, r)[0]


def test_a_store_from_before_the_notes(tmp_path):
    s = _store(tmp_path)
    del s.meta["event_notes"]
    assert "No cause or fix is written down" in seen.lines(s, rank(s, NOW, NOW + HOUR))[0]


def test_the_live_demo_recognises_its_past_fault(tmp_path):
    from src.chronoscope.pilot.demo import Feeder, prepare
    from src.chronoscope.pilot.sources import ingest

    now = pd.Timestamp("2026-12-01 12:00", tz="UTC")
    cfg = load_config(prepare(tmp_path / "store", tmp_path / "feed", now))
    feeder = Feeder(tmp_path / "feed")
    for i in range(90):
        feeder.step(now + pd.Timedelta(seconds=2 * i), 30 <= i)
    s = Store(tmp_path / "store", create=True)
    ingest(cfg, s)
    r = rank(s, now + pd.Timedelta("1min"), now + pd.Timedelta("3min"))
    assert seen.lines(s, r)[0].startswith("Transmitter stuck on (2026-11-30 ")


def test_a_long_past_event_is_not_part_of_its_own_normal(tmp_path):
    end = HEATER + pd.Timedelta("12h")
    s = _store(tmp_path, text=YAML.replace(str(HEATER + HOUR), str(end)))
    for c in ("temp", "heater"):
        x = s.load(c)[1].loc[HEATER:end]
        s.append({c: pd.Series(60.0, index=x.index + pd.Timedelta("1s"))})
    alone = rank(s, HEATER + pd.Timedelta("1s"), end)  # scored with the data before it only
    r = rank(s, NOW, NOW + HOUR)
    top = {x.channel: x.score for x in alone.ranked}
    assert r.past_scores["heater"][0] > top["heater"] - 1
