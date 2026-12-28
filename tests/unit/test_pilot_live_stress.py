"""Live mode with bad data: what is wrong is still told, and nothing goes quiet (DEC-071)."""

import json

import numpy as np
import pandas as pd
import pytest

from scripts import live_stress_check as stress
from src.chronoscope.pilot import health, notices, watch
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.files import read_file
from src.chronoscope.pilot.store import Store
from src.chronoscope.pilot.usual import Usual, no_reading

T = pd.date_range("2026-03-01", periods=2000, freq="1min")
NOW = T[-1] + pd.Timedelta(minutes=1)


def _store(path, **channels):
    st = Store(path, create=True)
    st.append({c: s if isinstance(s, pd.Series) else pd.Series(s, index=T) for c, s in channels.items()})
    return st


def _at(when, value=1.0):
    return pd.Series([value], index=[pd.Timestamp(when)])


@pytest.mark.parametrize("name, unusual, folder", [
    ("nothing wrong", True, False), ("one line dated 2099", False, False), ("one line dated in three months", True, False),
    ("a line dated 1970 every round", False, True), ("a line dated 2099 every round", True, False), ("one channel 5.5 h ahead", False, False),
    ("1e30, same channel", True, False), ("-9999, same channel", False, True), ("one odd number, same channel", True, False),
    ("words in the channel with limits", False, False), ("a line with too many cells", False, False), ("an open quote", False, True),
    ("bytes that are no text", False, False), ("a sensor goes away", False, True), ("a new sensor from round 10", False, False),
    ("times written another way from round 10", False, True)])
def test_what_is_wrong_is_told_in_spite_of(name, unusual, folder):
    r = stress.run(name, unusual, folder)
    assert all(r["got"].values()), (r["got"], r["failed"])


def test_a_sample_from_the_future_is_not_the_newest(tmp_path):
    st = _store(tmp_path / "s", a=np.arange(2000.0), b=np.arange(2000.0))
    st.append({"a": _at("2099-01-01"), "b": _at("2026-06-01")})
    assert st.last_time() == pd.Timestamp("2099-01-01")
    assert st.newest(NOW) == T[-1] and set(st.latest(NOW).values()) == {T[-1]}
    assert st.newest(pd.Timestamp("2026-06-02")) == pd.Timestamp("2026-06-01")  # once its time has come it counts


def test_one_channel_ahead_does_not_count_but_most_do(tmp_path):
    ahead = pd.Series(1.0, index=T + pd.Timedelta(hours=5))
    assert _store(tmp_path / "one", a=np.ones(2000), b=np.ones(2000), c=ahead).newest(NOW) == T[-1]
    assert _store(tmp_path / "all", a=ahead, b=ahead).newest(NOW) == ahead.index[-1]


def test_a_simulated_mission_in_the_future_is_taken_at_its_word(tmp_path):
    st = _store(tmp_path / "s", a=np.ones(2000))
    st.append({"a": _at("1970-01-01")})
    assert st.newest(pd.Timestamp("2020-01-01")) == T[-1]


def test_a_wrong_date_does_not_make_every_round_rewrite_a_large_file(tmp_path):
    st = _store(tmp_path / "s", a=np.arange(2000.0))
    st.append({"a": pd.concat([_at("1970-01-01"), _at("2099-01-01")])})
    for k in range(3):
        st.append({"a": pd.Series(np.arange(9000.0), index=pd.date_range(NOW + pd.Timedelta(days=7 * k), periods=9000, freq="1min"))})
    chunks = st.meta["chunks"]["a"]
    assert [c["rows"] for c in chunks][0] == [c["rows"] for c in chunks][-1] == 1
    st.append({"a": _at(NOW + pd.Timedelta(days=30))})
    assert st.meta["chunks"]["a"][-1]["file"] == chunks[-1]["file"]  # not touched
    assert st.frame("a")["timestamp"].is_monotonic_increasing and len(st.frame("a")) == 2000 + 2 + 27000 + 1


def test_status_goes_by_when_samples_arrived_too(tmp_path, monkeypatch):
    clock = [NOW]
    monkeypatch.setattr(health, "now", lambda: clock[0])
    st = _store(tmp_path / "s", a=pd.Series(1.0, index=T + pd.Timedelta(hours=12)))  # a wrong time zone
    beat = health.Heartbeat(st, 60)
    for new, ok in ((5, True), (0, True), (0, False)):
        beat.start()
        beat.end(new=new)
        assert health.status(st.root, pd.Timedelta("1h"))["ok"] is ok
        clock[0] += pd.Timedelta(minutes=50)
    clock[0] -= pd.Timedelta(minutes=50)
    assert "no new samples have arrived for 100 min" in health.status(st.root, pd.Timedelta("1h"))["reasons"][0]
    beat = health.Heartbeat(st, 60)  # started again: the silence goes on
    beat.start()
    beat.end(new=0)
    assert not health.status(st.root, pd.Timedelta("1h"))["ok"]


def test_no_reading():
    v = np.sin(np.arange(1000.0))
    assert not no_reading(v).any()
    for bad in (-9999, 1e30, 1.2e9, -32768):
        x = v.copy()
        x[500] = bad
        assert no_reading(x).tolist() == (x == bad).tolist()
    often = np.where(np.arange(1000) % 10 == 0, -9999.0, v)
    assert not no_reading(often).any()  # that often it is how the channel behaves
    switch = np.zeros(1000)
    switch[[3, 700]] = 1
    assert not no_reading(switch).any() and not no_reading(np.random.default_rng(0).random(1000) * 2.0**64).any()


def test_the_usual_range_reads_files_only_for_odd_numbers(tmp_path, monkeypatch):
    v = np.sin(np.arange(2000.0))
    v[[100, 900]] = 1e30, -9999
    st, read = _store(tmp_path / "s", a=v), []
    frame = st.frame
    monkeypatch.setattr(st, "frame", lambda *a: read.append(a) or frame(*a))
    usual, new = Usual(), np.array([0.1, 0.2])
    for _ in range(3):
        low, high, out = usual.range(st, "a", st.parts("a"), new)
        assert -1 <= low < high <= 1 and out == {1e30, -9999.0}
    assert len(read) == 1
    st2 = _store(tmp_path / "t", a=np.sin(np.arange(2000.0)))
    monkeypatch.setattr(st2, "frame", lambda *a: 1 / 0)
    assert usual.range(st2, "a", st2.parts("a"), new)[2] == set()


def _config(tmp_path, more="", send="[answers, limits, unvalidated, problems]"):
    (tmp_path / "in").mkdir(exist_ok=True)
    (tmp_path / "m.yaml").write_text(f"name: S\nsource: {{type: csv, path: 'in/*.csv', time_column: t}}\n{more}\n"
                                     f"notify: [{{type: webhook, url: 'https://ops.example.org/h', send: {send}}}]\n", encoding="utf-8")
    return load_config(tmp_path / "m.yaml")


def _file(tmp_path, name, start, n=5, **columns):
    t = pd.date_range(start, periods=n, freq="1min")
    pd.DataFrame(columns or {"a": np.arange(n) % 3, "b": np.arange(n) % 5}, index=t).rename_axis("t").to_csv(tmp_path / "in" / name)


@pytest.fixture
def quiet(monkeypatch):
    """Messages stay in the queue; the clock stands just after the history."""
    clock = [NOW]
    for m in (watch, notices, health):
        monkeypatch.setattr(m, "now", lambda: clock[0])
    monkeypatch.setattr("src.chronoscope.pilot.notify.deliver", lambda *a: 0)
    monkeypatch.setattr(notices, "deliver", lambda *a: 0)
    return clock


def _queued(st):
    p = st.root / "notify_queue.json"
    return [m["answer"]["summary"] for m in json.loads(p.read_text(encoding="utf-8"))] if p.exists() else []


def test_one_broken_file_does_not_hold_up_the_others(tmp_path, quiet):
    cfg, st = _config(tmp_path), Store(tmp_path / "s", create=True)
    _file(tmp_path, "a.csv", T[0], 2000)
    watch.cycle(cfg, st, tmp_path / "r")
    (tmp_path / "in" / "b.csv").write_text("nothing,of,the,kind\n1,2,3,4\n")
    _file(tmp_path, "c.csv", NOW)
    watch.mark(st, NOW, NOW + pd.Timedelta(minutes=3))
    with pytest.raises(PilotError, match="b.csv has no column"):
        watch.cycle(cfg, st, tmp_path / "r")
    assert st.last_time() == NOW + pd.Timedelta(minutes=4)
    assert any("no report for the marked time" in x for x in _queued(st))  # reports go on; here the history is too short


def test_a_time_that_cannot_be_ranked_is_told_once_and_not_tried_every_round(tmp_path, quiet, monkeypatch):
    cfg, st, tried, log, state = _config(tmp_path), Store(tmp_path / "s", create=True), [], [], {}
    _file(tmp_path, "a.csv", T[0], 2000)
    watch.cycle(cfg, st, tmp_path / "r", state=state)

    def broken(store, start, *a, **k):
        tried.append(start)
        raise ZeroDivisionError("odd")

    monkeypatch.setattr(watch, "rank", broken)
    for when in (T[500], T[600]):
        watch.mark(st, when, when + pd.Timedelta(minutes=1))
    for k in range(4):
        _file(tmp_path, f"b{k}.csv", NOW + pd.Timedelta(minutes=5 * k))
        watch.cycle(cfg, st, tmp_path / "r", state=state, log=log.append)
    assert tried == [T[500], T[600]] and len([x for x in _queued(st) if "no report" in x]) == 2
    assert len([x for x in log if "ZeroDivisionError" in x]) == 2


def test_a_channel_that_cannot_be_checked_does_not_silence_the_others(tmp_path, quiet, monkeypatch):
    cfg, st, state = _config(tmp_path), Store(tmp_path / "s", create=True), {}
    _file(tmp_path, "a.csv", T[0], 2000)
    watch.cycle(cfg, st, tmp_path / "r")
    parts = st.parts
    monkeypatch.setattr(st, "parts", lambda name, *a: 1 / 0 if name == "a" else parts(name, *a))
    _file(tmp_path, "b.csv", NOW, a=[1] * 5, b=[99] * 5)
    watch.cycle(cfg, st, tmp_path / "r", state=state)
    assert " b: 99 is outside" in (st.root / "alerts.log").read_text() and "among them a: ZeroDivisionError" in state["problem"]


def test_gone_and_back(tmp_path, quiet):
    cfg, st = _config(tmp_path, "expect_data: 30min"), Store(tmp_path / "s", create=True)
    rare = pd.Series(1.0, index=T[::120])
    st.append({"a": pd.Series(1.0, index=T), "b": pd.Series(1.0, index=T), "rare": rare,
               "retired": pd.Series(1.0, index=T - pd.Timedelta(days=90))})
    quiet[0] = NOW + pd.Timedelta(hours=2)
    st.append({"a": pd.Series(1.0, index=pd.date_range(NOW, quiet[0], freq="1min"))})
    for _ in range(2):  # told once
        notices.round_ended(cfg, st, 5, None)
    assert _queued(st) == [f"1 channel sends nothing any more while others do: b (last {T[-1]:%Y-%m-%dT%H:%M:%S}Z)."]
    st.append({"b": _at(quiet[0])})
    notices.round_ended(cfg, st, 1, None)
    assert _queued(st)[1:] == ["1 channel sends again: b."]
    quiet[0] = rare.index[-1] + pd.Timedelta(hours=4, minutes=2)
    st.append({c: _at(quiet[0]) for c in "ab"})
    notices.round_ended(cfg, st, 1, None)
    assert "rare (last" in _queued(st)[2]


def test_only_old_samples_are_told(tmp_path, quiet):
    cfg, st = _config(tmp_path), Store(tmp_path / "s", create=True)
    _file(tmp_path, "a.csv", T[0], 2000)
    watch.cycle(cfg, st, tmp_path / "r")
    for k in range(2):  # at most once a day
        _file(tmp_path, f"b{k}.csv", f"2000-01-01 00:0{5 * k}")
        watch.cycle(cfg, st, tmp_path / "r")
    assert len(_queued(st)) == 1 and "dated more than a year before" in _queued(st)[0]


def test_a_computer_clock_set_back_does_not_put_off_the_warning(tmp_path, quiet):
    cfg, st = _config(tmp_path, "expect_data: 30min"), _store(tmp_path / "s", a=np.ones(2000))
    quiet[0] = NOW + pd.Timedelta(days=300)
    notices.round_ended(cfg, st, 5, None)
    quiet[0] = NOW
    notices.round_ended(cfg, st, 0, None)
    quiet[0] += pd.Timedelta(minutes=31)
    notices.round_ended(cfg, st, 0, None)
    assert "No new data have arrived for 31 min" in _queued(st)[0]


def test_broken_lines_are_left_out_and_counted(tmp_path):
    cfg, path = _config(tmp_path), tmp_path / "x.csv"
    good = [f"2026-03-01T00:{i // 60:02d}:{i % 60:02d},{i},1" for i in range(60)]
    path.write_bytes("\n".join(["t,a,b", *good[:20], good[20] + ",7,8", '"' + good[21], *good[22:], ""]).encode() + b"2026-03-01T00:09:00,\xff,1\n")
    batch, bad = read_file(path, cfg)
    assert bad == 3 and len(batch["a"]) == 58
    path.write_bytes("\n".join(["t,a,b", *(g + ",7,8" for g in good), ""]).encode())  # nearly all lines: not a broken line but another kind of file
    with pytest.raises(PilotError, match="numbers"):
        read_file(path, cfg)
    path.write_text("t,a,b\n" + "".join(f"2026-03-01T00:00:{i:02d},{i},für\n" for i in range(50)), encoding="cp1252")
    with pytest.raises(PilotError, match="not UTF-8"):
        read_file(path, cfg)
