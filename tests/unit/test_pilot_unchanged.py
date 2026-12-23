"""``channels.unchanged``: a team's own limit on how long a channel may keep one value."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import rehearse as r
from src.chronoscope.pilot import unchanged as u
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store

T0 = pd.Timestamp("2026-02-01")
END = T0 + pd.Timedelta(days=2)
STEP = pd.Timedelta("5min")
H = pd.Timedelta("1h")
YAML = "name: Live\nsource: {type: csv, path: in, time_column: time}\nchannels:\n  limits: {a: [-100, 100]}\n  unchanged: {a: 1h, mode: 3h}\n"


@pytest.fixture
def live(tmp_path):
    """Two days of a (numbers) and mode (words), read by a first round, and a way to run more."""
    inbox = tmp_path / "in"
    inbox.mkdir()
    (tmp_path / "sat.yaml").write_text(YAML)
    st, n = Store(tmp_path / "s", create=True), iter(range(100))

    def round_(times, **cols):
        pd.DataFrame(cols, index=pd.DatetimeIndex(times)).to_csv(inbox / f"{next(n):04d}.csv", index_label="time")
        log = []
        w.cycle(load_config(tmp_path / "sat.yaml"), st, tmp_path / "out", log=log.append)
        return [x for x in log if x.startswith(w.PREFIX)]

    t = pd.date_range(T0, END, freq=STEP, inclusive="left")
    assert round_(t, a=np.arange(len(t)) % 7, mode=np.where(np.arange(len(t)) % 2, "ON", "OFF")) == []
    return round_


def _t(start, n):
    return pd.date_range(END + pd.Timedelta(minutes=start), periods=n, freq=STEP)


def test_a_frozen_channel_is_told_once_across_rounds(live):
    assert live(_t(0, 6), a=[3.5] * 6) == []
    assert live(_t(30, 6), a=[3.5] * 6) == []  # 55 minutes so far
    found = live(_t(60, 6), a=[3.5] * 6)
    assert len(found) == 1
    assert "2026-02-03 01:05:00 UTC a: the same value (3.5) since 2026-02-03 00:00:00, longer than your limit of 1 hour" in found[0]
    for start in range(90, 600, 30):
        assert live(_t(start, 6), a=[3.5] * 6) == []
    assert live(_t(600, 6), a=[1, 2, 3, 4, 5, 6]) == []
    assert len(live(_t(630, 14), a=[3.5] * 14)) == 1  # a new freeze is told again


def test_words_have_a_limit_too_and_other_channels_have_none(live):
    n = 40
    found = live(_t(0, n), mode=["ON"] * n, b=[1.0] * n)
    assert len(found) == 1 and "mode: the same value (ON) since" in found[0] and "3 hours" in found[0]


def test_a_gap_longer_than_the_limit_starts_again(live):
    assert live(_t(0, 10), a=[3.5] * 10) == []
    assert live(_t(200, 10), a=[3.5] * 10) == []


def test_a_freeze_already_long_before_the_round_is_not_told_twice_when_samples_are_sparse():
    t = pd.DatetimeIndex([T0, T0 + 0.9 * H, T0 + 1.8 * H, T0 + 2.7 * H])
    assert u.crossings(pd.Series(1.0, index=t), H) == [(t[2], t[0])]


@pytest.mark.parametrize("seed", range(10))
def test_crossings_agree_with_a_plain_loop(seed):
    rng = np.random.default_rng(seed)
    t = T0 + pd.to_timedelta(np.cumsum(rng.choice([5, 5, 5, 20, 90], 600)), "min")
    s = pd.Series(np.repeat(rng.integers(0, 3, 60), 10).astype(float), index=t)
    want, began, told = [], None, False
    for i, (x, v) in enumerate(s.items()):
        if i == 0 or v != s.iloc[i - 1] or x - t[i - 1] > H:
            began, told = x, False
        if x - began > H and not told:
            want.append((x, began))
            told = True
    assert u.crossings(s, H) == want and want


@pytest.mark.parametrize("bad", ["{a: 2}", "{a: '5'}", "{a: soon}", "{a: -2h}", "[a]", "{a: null}"])
def test_a_limit_without_a_unit_or_sense_is_refused(tmp_path, bad):
    (tmp_path / "c.yaml").write_text("source: {type: csv, path: in, time_column: time}\nchannels: {unchanged: " + bad + "}\n")
    with pytest.raises(PilotError, match="channels.unchanged"):
        load_config(tmp_path / "c.yaml")


def test_rehearse_counts_the_limits_set_and_finds_quiet_ones(tmp_path):
    t = pd.date_range(T0, T0 + pd.Timedelta(days=40), freq="5min", inclusive="left")
    rng = np.random.default_rng(1)
    a, b, slow = (rng.normal(size=len(t)) for _ in range(3))
    a[3000:3015] = a[3000]  # 70 minutes
    b[3000:3015] = b[3000]
    b[6000:6060] = b[6000]  # 5 hours, a known event
    st = Store(tmp_path / "s", create=True)
    st.meta["unchanged"] = {"a": "1h", "slow": "10min"}
    st.meta["known_events"] = [[str(t[6000]), str(t[6060])]]
    st.append({"a": pd.Series(a, index=t), "b": pd.Series(b, index=t), "slow": pd.Series(slow, index=t)[::12]})
    got = r.rehearse(st)
    assert got.limits["a"] == {"limit": "1 hour", "alerts": 1, "in known events": 0, "too short": False}
    assert got.limits["slow"]["too short"] and got.quiet == {"b": pd.Timedelta("2h")}
    text = "\n".join(got.lines())
    assert "Unchanged for over 1 hour, a: 1 alert(s), 0 of them" in text and "b 2 hours" in text and "can never alert" in text
    assert got.as_json()["shortest quiet unchanged limit"] == {"b": "2 hours"}


def test_no_quiet_limit_when_a_channel_stood_still_for_weeks():
    t = pd.date_range(T0, periods=3000, freq="10min")
    assert u.quiet(pd.Series(1.0, index=t), []) is None
    assert [u.words(pd.Timedelta(x)) for x in ("90min", "1D", "45s", "36h")] == ["1.5 hours", "1 day", "45 seconds", "1.5 days"]
