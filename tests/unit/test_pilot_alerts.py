"""Live alerts check every sample a round brings, whatever its time (watch.arrival_alerts)."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import store as so
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store, changed, split_values

T0 = pd.Timestamp("2026-02-01")
END = T0 + pd.Timedelta(days=10)  # the history ends here
STEP = pd.Timedelta("5min")
SETTINGS = "name: Live\nsource: {type: csv, path: in, time_column: time}\n"


def _file(folder, name, times, **cols):
    pd.DataFrame(cols, index=pd.DatetimeIndex(times)).to_csv(folder / name, index_label="time")


@pytest.fixture
def live(tmp_path):
    """A store with ten days of a, b (numbers) and mode (words) read by a first round, and a way to run more."""
    inbox = tmp_path / "in"
    inbox.mkdir()
    rng = np.random.default_rng(3)
    idx = pd.date_range(T0, END, freq=STEP, inclusive="left")
    _file(inbox, "0000.csv", idx, a=rng.normal(size=len(idx)).round(3), b=rng.normal(size=len(idx)).round(3),
          mode="NOMINAL")
    (tmp_path / "sat.yaml").write_text(SETTINGS)
    st, log = Store(tmp_path / "s", create=True), []

    def round_(name=None, times=None, **cols):
        if name:
            _file(inbox, name, times, **cols)
        log.clear()
        w.cycle(load_config(tmp_path / "sat.yaml"), st, tmp_path / "out", log=log.append)  # a test may edit it
        return [x for x in log if x.startswith(w.PREFIX)], list(log)

    round_.log, round_.inbox = log, inbox  # what the last round said (also when it failed), and its folder
    first, _ = round_()
    assert first == []  # the first import is history: no alerts, even though its samples are all new
    return round_, st


def _after(minutes):
    return END + pd.Timedelta(minutes=minutes)


def test_a_channel_that_arrives_in_a_later_file_is_checked(live):
    round_, _ = live
    t = pd.date_range(_after(0), periods=12, freq=STEP)
    assert round_("0001.csv", t, a=np.zeros(12))[0] == []
    b = np.zeros(12)
    b[6] = 50.0
    found, _ = round_("0002.csv", t, b=b)  # older than the newest sample in the store, but new for b
    assert len(found) == 1 and f"{t[6]:%Y-%m-%d %H:%M:%S} UTC b: 50 is outside" in found[0]


def test_a_stored_telemetry_dump_older_than_the_live_samples_is_checked(live):
    round_, _ = live
    assert round_("0001.csv", [_after(55), _after(60)], a=[0.1, 0.2])[0] == []
    dump = pd.date_range(_after(5), _after(50), freq=STEP)
    a = np.zeros(len(dump))
    a[3] = -40.0
    found, _ = round_("0002.csv", dump, a=a)
    assert len(found) == 1 and f"{dump[3]:%Y-%m-%d %H:%M:%S} UTC a: -40 is outside" in found[0]


def test_samples_read_again_alert_once_and_a_changed_one_is_checked(live):
    round_, _ = live
    t = pd.date_range(_after(0), periods=6, freq=STEP)
    a = np.zeros(6)
    a[2] = 30.0
    assert len(round_("0001.csv", t, a=a)[0]) == 1
    assert round_("0002.csv", t, a=a)[0] == []  # the same samples again (an overlapping export)
    a2 = a.copy()
    a2[4] = -40.0  # the sample at t[4] corrected to a value outside the range (which now reaches up to 30)
    found, _ = round_("0003.csv", t, a=a2)
    assert len(found) == 1 and f"{t[4]:%Y-%m-%d %H:%M:%S} UTC a: -40 is outside" in found[0]


def test_one_channel_dated_in_the_future_does_not_silence_the_others(live):
    round_, _ = live
    found, log = round_("0001.csv", [pd.Timestamp("2099-01-01")], a=[0.0])
    assert found == [] and any("dated more than 1 day after this computer's clock" in x and "in a" in x for x in log)
    t = pd.date_range(_after(0), periods=6, freq=STEP)
    found, log = round_("0002.csv", t, b=[0, 0, 0, 60.0, 0, 0])
    assert len(found) == 1 and " b: 60 is outside" in found[0]
    assert not any("dated more than" in x for x in log)  # said when it happens, not every round


def test_new_states_and_limits_still_work(live):
    round_, st = live
    t = pd.date_range(_after(0), periods=3, freq=STEP)
    found, _ = round_("0001.csv", t, mode=["NOMINAL", "SAFE", "NOMINAL"])
    assert len(found) == 1 and "mode: new state 'SAFE'" in found[0]
    (st.root.parent / "sat.yaml").write_text(SETTINGS + "channels: {limits: {b: [null, 0.5]}}\n")
    found, _ = round_("0002.csv", t, b=[0.1, 0.7, 0.2])
    assert len(found) == 1 and "b: 0.7 is outside your limits (at most 0.5)" in found[0]


def test_a_round_past_the_cap_checks_what_follows_each_channels_end(live, monkeypatch):
    round_, _ = live
    monkeypatch.setattr(so, "ARRIVED_CAP", 5)
    t = pd.date_range(_after(0), periods=12, freq=STEP)
    b = np.zeros(12)
    b[9] = 45.0
    a = np.r_[np.zeros(4), np.full(8, np.nan)]  # 4 samples of a are kept, then b's 12 would pass 5
    found, log = round_("0001.csv", t, a=a, b=b)
    assert len(found) == 1 and f"{t[9]:%Y-%m-%d %H:%M:%S} UTC b: 45 is outside" in found[0]
    assert not any("too many to check" in x for x in log)  # nothing older than b's end was left out


def test_a_dump_past_the_cap_says_what_was_not_checked(live, monkeypatch):
    round_, _ = live
    assert round_("0001.csv", [_after(55), _after(60)], a=[0.1, 0.2])[0] == []
    monkeypatch.setattr(so, "ARRIVED_CAP", 5)
    dump = pd.date_range(_after(5), _after(50), freq=STEP)
    found, log = round_("0002.csv", dump, a=np.zeros(len(dump)))
    assert found == [] and any("more than 5 samples" in x and "1 channel(s) (a)" in x for x in log)


def test_what_was_stored_before_a_file_failed_is_checked(live):
    round_, _ = live
    t = pd.date_range(_after(0), periods=6, freq=STEP)
    (round_.inbox / "0002.csv").write_text("when,a\n2026-02-11 01:00,1\n")  # no time column: reading it fails
    with pytest.raises(PilotError):
        round_("0001.csv", t, b=[0, 0, 70.0, 0, 0, 0])
    assert any(f"{t[2]:%Y-%m-%d %H:%M:%S} UTC b: 70 is outside" in x for x in round_.log)


def test_changed_rows():
    idx = pd.date_range(T0, periods=5, freq="1min")
    old = split_values(pd.Series([1.0, 2.0, "SAFE", np.nan, 5.0], index=idx, dtype=object))
    new = split_values(pd.Series([2.0, "SAFE", 4.0, 5.5, 7.0], index=list(idx[1:]) + [idx[-1] + STEP],
                                 dtype=object))
    # idx[1] same number, idx[2] same word, idx[3] was missing (dropped), idx[4] changed, one new time
    assert list(changed(old, new)["timestamp"]) == [idx[3], idx[4], idx[-1] + STEP]
    assert changed(old.iloc[:0], new).equals(new) and changed(old, new.iloc[:0]).empty


def test_the_samples_after_since_are_still_what_alerts_checks(tmp_path):
    st = Store(tmp_path / "s", create=True)
    idx = pd.date_range(T0, periods=300, freq=STEP)
    st.append({"v": pd.Series(np.r_[np.zeros(299), 9.0], index=idx)})
    st.meta["limits"] = {"v": [-1, 1]}
    assert len(w.alerts(st, idx[-2], 90)) == 1 and w.alerts(st, idx[-1], 90) == []


@pytest.mark.parametrize("seed", range(4))
def test_the_chunks_from_before_a_round_give_the_same_baselines(tmp_path, monkeypatch, seed):
    monkeypatch.setattr(so, "CHUNK_ROWS", 40)  # many chunks, small last ones and merges
    monkeypatch.setattr(so, "TAIL_ROWS", 8)
    rng = np.random.default_rng(seed)
    st = Store(tmp_path / "s", create=True)
    idx = pd.date_range(T0, periods=300, freq="min")
    st.append({c: pd.Series(rng.normal(size=300).round(2), index=idx) for c in ("a", "b")})
    used = 0
    for _ in range(40):
        st.arrived = so.Arrivals()
        for _ in range(int(rng.integers(1, 4))):  # a round may store several files
            end = st.last_time()
            n = int(rng.integers(1, 10))
            if rng.random() < 0.3:  # late samples inside the history, some of them changed
                t = idx[0] + pd.to_timedelta(rng.integers(0, 300, n), unit="min")
            else:
                t = end + pd.to_timedelta(np.sort(rng.choice(np.arange(1, 30), n, replace=False)), unit="min")
            v = pd.Series(rng.normal(size=n).round(2), index=t, dtype=object)
            v[rng.random(n) < 0.1] = "SAFE"  # now and then a word, which numeric alerts leave out
            st.append({str(rng.choice(["a", "b"])): v})
        arrived, st.arrived = st.arrived, None
        for c, parts in arrived.rows.items():
            first = min(p["timestamp"].iloc[0] for p in parts)
            ends = [first - pd.Timedelta(1), first, first + pd.Timedelta(minutes=int(rng.integers(1, 60)))]
            for end in ends:
                for days in (0.01, 0.1, 1):  # windows that cut chunks, and one that holds them all
                    start = end - days * w.DAY
                    prior = w._as_before(st, arrived, c, start, end, first)
                    assert prior is None or end < first  # a span with a changed sample is read as it is now
                    if prior is not None:
                        used += 1
                        assert st.summary(c, start, end, prior) == st.summary(c, start, end)
    assert used > 50
