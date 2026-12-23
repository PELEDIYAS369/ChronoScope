"""EXP-050's scores on an invented mission."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import together_test as tt
from src.chronoscope.spacecraft.esa_adb import AnomalyEvent

T0 = pd.Timestamp("2000-01-01")
N = 24 * 500  # hourly samples, 500 days


def event(i, day, hours, category="Anomaly"):
    a = T0 + pd.Timedelta(days=day)
    return AnomalyEvent(event_id=f"id_{i}", category=category, channels=("c0",), start=a, end=a + pd.Timedelta(hours=hours))


class Mission:
    channels = tuple(f"c{i}" for i in range(5))

    def __init__(self, root):
        pass

    def read_channel(self, c):
        i = int(c[1:])
        v = np.random.default_rng(i).normal(0, 1, N)
        for day, wide in ((400, 4), (430, 4), (450, 4), (470, 1)):  # the last one moves one channel only
            if i < wide:
                v[day * 24:day * 24 + 5] = 50
        v[480 * 24] = 50  # one lost reading in all channels
        return pd.Series(v, T0 + pd.to_timedelta(np.arange(N), unit="h"), name=c)

    def events(self, _):
        return [event(0, 0, 1), event(1, 400, 6), event(2, 430, 6, "Rare Event"), event(3, 470, 6), event(4, 499, 1)]


@pytest.fixture
def mission(monkeypatch):
    monkeypatch.setattr(tt, "ESAMission", Mission)
    monkeypatch.setattr(tt, "ProcessPoolExecutor", lambda n: Here())


class Here:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    map = staticmethod(map)


def test_what_counts_as_found_and_as_another_alarm(mission):
    out = tt.test("x", [])
    r = out["rules"]["candidate"]
    assert (r["found"], r["anomalies"]) == (1, 3)  # 400 found; 470 moves one channel; 499 has nothing
    assert (r["expected operations noticed"], r["other alarms"], r["alarms in an anomaly"], r["right"]) == (1, 1, 1, 0.5)  # 450 is the other one
    assert r["rows"][0]["minutes"] == 60  # the second sample of the jump
    assert out["rules"]["one sample, together"]["other alarms"] == 2  # and the lost reading
    assert out["rules"]["two in a row, any channel"]["found"] == 2 and out["verdict"] == "FAIL"


def test_a_stretch_can_be_left_out(mission):
    cut = [(T0 + pd.Timedelta(days=440), T0 + pd.Timedelta(days=460))]
    r = tt.test("x", cut, shipped=False)["rules"]["candidate"]
    assert (r["found"], r["other alarms"], r["right"]) == (1, 0, 1.0)


def test_the_repaired_alert_is_counted_the_same_way_without_a_verdict(mission):
    out = tt.test("x", [], repaired=True)
    r = out["rules"]["repaired"]
    assert set(out["rules"]) == {"repaired", "repaired, together"} and "verdict" not in out
    assert r["anomalies"] == 3 and r["rows"][0]["minutes"] is not None
