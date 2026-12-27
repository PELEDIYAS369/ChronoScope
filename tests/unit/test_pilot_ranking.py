import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.ranking import FLAG, check, rank
from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft import root_channel as rc
from src.chronoscope.spacecraft.esa_adb import ESAMission

T0 = pd.Timestamp("2026-01-01")
AT = pd.Timestamp("2026-02-05 12:00")


def _series(days=40, n=6, seed=0):
    idx = pd.date_range(T0, periods=288 * days, freq="5min")
    rng = np.random.default_rng(seed)
    out = {f"channel_{k}": pd.Series(rng.normal(scale=k, size=len(idx)), index=idx) for k in range(1, n + 1)}
    if idx[-1] > AT:
        out["channel_3"].loc[AT:AT + pd.Timedelta("20min")] += 40
        out["channel_5"].loc[AT + pd.Timedelta("10min"):AT + pd.Timedelta("20min")] += 35
    return out


def _store(tmp_path, data):
    s = Store(tmp_path / "s", create=True)
    s.append(data)
    return s


def test_same_order_as_the_frozen_experiment_code(tmp_path):
    data = _series()
    (tmp_path / "channels").mkdir()
    for c, s in data.items():
        s.to_frame(c).to_pickle(tmp_path / "channels" / f"{c}.zip")
    end = AT + pd.Timedelta("30min")
    pd.DataFrame([("x", "channel_3", f"{AT}Z", f"{end}Z")], columns=["ID", "Channel", "StartTime", "EndTime"]).to_csv(
        tmp_path / "labels.csv", index=False)
    pd.DataFrame([("x", "Anomaly")], columns=["ID", "Category"]).to_csv(tmp_path / "anomaly_types.csv", index=False)
    frozen = rc.run(ESAMission(tmp_path), "test", split=AT - rc.BEFORE, threshold=3.29, onset_rule=False,
                    warmup=rc.ENV_BINS)
    got = rank(_store(tmp_path, data), AT, end, finer=False)
    assert [r.channel for r in got.ranked[:5]] == frozen["events"][0]["top5"]["rarity"]


def test_ranks_the_broken_channels_and_their_onset(tmp_path):
    r = rank(_store(tmp_path, _series()), AT)
    assert {x.channel for x in r.ranked[:2]} == {"channel_3", "channel_5"}
    top = {x.channel: x for x in r.ranked}
    assert top["channel_3"].onset == AT and top["channel_5"].onset == AT + pd.Timedelta("10min")
    assert top["channel_3"].flagged and not r.ranked[-1].flagged
    assert "during the event" in top["channel_3"].detail
    assert any("days of history" in w for w in r.warnings)


def test_later_data_do_not_change_the_result(tmp_path):
    data = _series()
    end = AT + pd.Timedelta("30min")
    full = rank(_store(tmp_path / "a", data), AT)
    cut = rank(_store(tmp_path / "b", {c: s[:end] for c, s in data.items()}), AT)
    assert [(x.channel, x.score) for x in full.ranked] == [(x.channel, x.score) for x in cut.ranked]


def test_status_channel_competes(tmp_path):
    data = _series()
    mode = pd.Series("NOMINAL", index=data["channel_1"].index, dtype=object)
    mode.iloc[::50] = "IDLE"
    mode.loc[AT:AT + pd.Timedelta("15min")] = "SAFE"
    r = rank(_store(tmp_path, {"channel_1": data["channel_1"], "channel_2": data["channel_2"],
                               "channel_4": data["channel_4"], "mode": mode}), AT)
    assert r.ranked[0].channel == "mode" and r.ranked[0].kind == "status"
    assert "never seen before: SAFE" in r.ranked[0].detail


def test_known_events_leave_the_reference(tmp_path):
    data = _series()
    old = T0 + pd.Timedelta(days=20)
    data["channel_3"].loc[old:old + pd.Timedelta("20min")] += 60
    s = _store(tmp_path, data)
    score = lambda: next(x.score for x in rank(s, AT).ranked if x.channel == "channel_3")
    before = score()
    s.meta["known_events"] = [[str(old), str(old + pd.Timedelta("20min"))]]
    assert score() > before


def test_channels_that_cannot_be_ranked_are_listed(tmp_path):
    data = _series()
    data["gone"] = data["channel_1"][:T0 + pd.Timedelta(days=10)]
    data["new"] = data["channel_1"][AT - pd.Timedelta("1h"):]
    data["log"] = pd.Series([f"msg {i}" for i in range(len(data["channel_1"]))], index=data["channel_1"].index)
    r = rank(_store(tmp_path, data), AT)
    assert r.skipped == {"gone": "no data in the window", "new": "no history to compare with",
                         "log": "text with more than 50 different values"}


def test_explains_missing_history_or_data(tmp_path):
    s = _store(tmp_path, _series(days=3))
    with pytest.raises(PilotError, match="history"):
        rank(s, T0 + pd.Timedelta(days=2))
    with pytest.raises(PilotError, match="no channel"):
        rank(s, T0 + pd.Timedelta(days=30))
    with pytest.raises(PilotError, match="no data before"):
        rank(s, "2020-01-01")
    with pytest.raises(PilotError, match="before its start"):
        rank(s, AT, T0)


def test_quiet_time_and_sparse_warnings(tmp_path):
    data = {c: s[::40] for c, s in _series().items()}
    r = rank(_store(tmp_path, data), T0 + pd.Timedelta(days=30), T0 + pd.Timedelta(days=31))
    assert any("sparse" in w for w in r.warnings)


def test_baseline_days(tmp_path):
    r = rank(_store(tmp_path, _series()), AT, baseline_days=10)
    assert r.reference[0] == (AT - pd.Timedelta(days=10)).floor("D")


def test_check(tmp_path):
    data = _series(days=6, n=2)
    data["flag"] = pd.Series(["ON"] * 50, index=data["channel_1"].index[:50])
    c = check(_store(tmp_path, data))
    assert (c["numeric"], c["status"], c["ready"]) == (2, 1, True)
    row = {r["channel"]: r for r in c["channels"]}
    assert row["flag"]["notes"] == ["never changes"] and row["channel_1"]["typical_step_s"] == 300
    with pytest.raises(PilotError, match="empty"):
        check(Store(tmp_path / "e", create=True))


def _with_a_short_swing(n_days=20):
    """Channel "slow" swings within its usual range for ten minutes; "early" jumped an hour before that."""
    t = pd.date_range("2024-01-01", periods=n_days * 1440, freq="min")
    at, rng = t[-600], np.random.default_rng(3)
    wave = 5 * np.sin(np.arange(len(t)) * 2 * np.pi / 1440)  # a day's cycle: a wide usual range, small steps
    data = {c: pd.Series(np.clip(rng.normal(size=len(t)), -2, 2) * 0.1, index=t) for c in ("x", "y", "early")}
    data["slow"] = pd.Series(wave + data["x"].to_numpy()[::-1], index=t)
    data["slow"][at:at + pd.Timedelta("9min")] -= np.linspace(0, 4, 10)
    data["early"][at - pd.Timedelta("60min"):at - pd.Timedelta("50min")] += 50
    return data, at, at + pd.Timedelta("9min")


def test_a_short_event_is_ordered_by_what_happened_between_its_start_and_end(tmp_path):
    data, at, end = _with_a_short_swing()
    store = _store(tmp_path, data)
    got, before = rank(store, at, end), rank(store, at, end, finer=False)
    assert got.finer and got.ranked[0].channel == "slow" and got.ranked[0].flagged
    assert not before.finer and before.ranked[0].channel == "early"
    assert {x.channel: x.score for x in got.ranked} == {x.channel: x.score for x in before.ranked}  # both scores are kept
    assert "during the event, a move of 4" in got.ranked[0].detail and "of equally long times before" in got.ranked[0].detail
    assert "in the window" in before.ranked[0].detail
    shown = [x.shown for x in got.ranked]
    assert shown == sorted(shown, reverse=True)


def test_an_event_of_more_than_two_hours_is_ordered_by_the_whole_event(tmp_path):
    data, at, _ = _with_a_short_swing()
    store, long = _store(tmp_path, data), pd.Timedelta("121min")
    assert rank(store, at, at + pd.Timedelta("120min")).finer
    got = rank(store, at, at + long)
    assert got.long and not got.finer and all(x.short is None and x.shown == x.whole >= x.score for x in got.ranked)
    assert [x.whole for x in got.ranked] == sorted((x.whole for x in got.ranked), reverse=True)
    assert all(x.flagged == (x.score >= FLAG) for x in got.ranked)
    for plain in (rank(store, at, at + long, finer=False), rank(store, at, at + long, explain=False)):  # no time given, or an early answer
        assert not plain.long and all(x.shown == x.score for x in plain.ranked)


def _restless_after_a_day(n_days=30):
    """Six channels that move together; from the second day of the event on, c3 trembles far inside its usual range."""
    rng, i = np.random.default_rng(3), pd.date_range(AT - pd.Timedelta(days=n_days), AT + pd.Timedelta(days=4), freq="5min")
    common = np.sin(np.arange(len(i)) * 2 * np.pi / 288) * 3
    data = {f"c{k}": pd.Series(common + rng.normal(0, 0.1, len(i)), index=i) for k in range(6)}
    late = data["c3"].index >= AT + pd.Timedelta(days=1.2)
    data["c3"][late] += rng.normal(0, 0.8, late.sum())
    return data


def test_a_trouble_that_begins_after_the_first_day_is_found(tmp_path):
    store, end = _store(tmp_path, _restless_after_a_day()), AT + pd.Timedelta(days=4)
    got = rank(store, AT, end)
    assert got.ranked[0].channel == "c3" and got.ranked[0].whole > got.ranked[0].score + 3
    assert got.window[1] == AT + pd.Timedelta(days=1)  # the 5-minute score and the plots still go by the first day
    first = {x.channel: x.score for x in got.ranked}
    assert first == {x.channel: x.score for x in rank(store, AT, end, finer=False).ranked}
    assert "looks at all of it" in got.warnings[0]


def test_a_sensor_that_becomes_restless_after_a_calm_day_is_first_in_spite_of_earlier_storms(tmp_path):
    data, rng = _restless_after_a_day(), np.random.default_rng(7)
    for day in range(3, 28, 5):  # every channel but c3 is calm in the event; all were as restless as c3 now is in these storms
        storm = slice(AT - pd.Timedelta(days=day + 2), AT - pd.Timedelta(days=day))
        for s in data.values():
            s[storm] += rng.normal(0, 1.0, len(s[storm]))
    got = rank(_store(tmp_path, data), AT, AT + pd.Timedelta(days=4))
    assert got.ranked[0].channel == "c3" and got.ranked[0].whole > got.ranked[1].whole + 1


def test_what_comes_after_a_long_event_does_not_change_its_order(tmp_path):
    data, end = _restless_after_a_day(), AT + pd.Timedelta(days=2)
    cut = {c: s[:end] for c, s in data.items()}
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    a, b = rank(_store(tmp_path / "a", data), AT, end), rank(_store(tmp_path / "b", cut), AT, end)
    assert [(x.channel, x.whole) for x in a.ranked] == [(x.channel, x.whole) for x in b.ranked]


def test_a_status_channel_and_a_silent_one_in_a_long_event(tmp_path):
    data = _restless_after_a_day()
    data["mode"] = pd.Series("on", index=data["c0"].index)
    data["mode"][AT + pd.Timedelta(days=2):] = "safe"
    data["c5"] = data["c5"][:AT + pd.Timedelta(hours=3)]
    got = {x.channel: x for x in rank(_store(tmp_path, data), AT, AT + pd.Timedelta(days=4)).ranked}
    assert got["mode"].whole > got["mode"].score and np.isfinite([x.whole for x in got.values()]).all()


def test_a_known_event_does_not_make_the_next_one_look_normal(tmp_path):
    data, at, end = _with_a_short_swing()
    old = at - pd.Timedelta(days=3)
    data["slow"][old:old + pd.Timedelta("9min")] -= np.linspace(0, 6, 10)
    store = _store(tmp_path, data)
    first = {x.channel: x.short for x in rank(store, at, end).ranked}["slow"]
    store.meta["known_events"] = [[str(old), str(old + pd.Timedelta("9min"))]]
    assert {x.channel: x.short for x in rank(store, at, end).ranked}["slow"] > first


def test_a_status_channel_and_one_without_samples_in_a_short_event(tmp_path):
    data, at, end = _with_a_short_swing()
    data["mode"] = pd.Series("on", index=data["x"].index)
    data["mode"][at:end] = "safe"
    data["y"] = data["y"].drop(data["y"][at:end].index)
    got = {x.channel: x for x in rank(_store(tmp_path, data), at, end).ranked}
    assert got["mode"].flagged and got["mode"].short > got["slow"].short
    assert got["y"].short == 0 and got["y"].detail == "no data between the start and the end"
    assert "never seen before: safe" in got["mode"].detail


def test_a_long_event_says_what_was_looked_at(tmp_path):
    s = _store(tmp_path, _series())
    day = pd.Timedelta(days=1)
    assert not any("first 24 hours" in w for w in rank(s, AT - day, AT).warnings)
    assert "first 24 hours" in rank(s, AT - 3 * day, AT).warnings[0]


def _with_a_reaction():
    """"valve" fails for ten minutes and "flow", which always follows it a minute later, swings three times as far."""
    t = pd.date_range("2024-01-01", periods=10 * 1440, freq="min")
    at, rng = t[-600], np.random.default_rng(5)
    valve = np.convolve(rng.normal(size=len(t)), np.ones(15) / 15, "same")
    valve[-600:-590] += 1.2
    noise = {c: rng.normal(size=len(t)) for c in ("a", "b", "valve", "flow")}
    data = {"flow": 30 * np.r_[0, valve[:-1]] + 0.5 * noise["flow"], "valve": valve + 0.02 * noise["valve"], "a": noise["a"], "b": noise["b"]}
    return {c: pd.Series(v, index=t) for c, v in data.items()}, at, at + pd.Timedelta("9min")


def test_a_channel_that_only_reacts_comes_after_the_one_that_failed(tmp_path):
    data, at, end = _with_a_reaction()
    store = _store(tmp_path, data)
    got, alone = rank(store, at, end), rank(store, at, end, explain=False)
    assert got.explained and got.ranked[0].channel == "valve" and got.ranked[0].flagged and not got.ranked[0].reacts
    flow = next(x for x in got.ranked if x.channel == "flow")
    assert flow.reacts and "perhaps only a reaction" in flow.detail
    assert not alone.explained and all(x.rest is None and x.shown == x.short for x in alone.ranked)
    assert {x.channel: x.short for x in got.ranked} == {x.channel: x.short for x in alone.ranked}  # both scores are kept


def test_a_very_large_move_of_one_channel_alone_is_not_called_a_reaction(tmp_path):
    data = _series()
    data["channel_1"].loc[AT:AT + pd.Timedelta("20min")] += 500
    top = {x.channel: x for x in rank(_store(tmp_path, data), AT).ranked}
    assert top["channel_1"].flagged and not top["channel_1"].reacts


def test_the_healthy_twin_of_a_broken_sensor_is_said_to_be_as_usual_by_itself(tmp_path):
    data, at, end = _with_a_reaction()
    data["twin"] = data["a"] + 0.001 * data["b"].to_numpy()
    data["a"] = data["a"].copy()
    data["a"][at:end] += 15
    twin = next(x for x in rank(_store(tmp_path, data), at, end).ranked if x.channel == "twin")
    assert twin.misfit and twin.flagged and "does not fit the other channels" in twin.detail


def test_a_sensor_that_drifts_inside_its_usual_range_is_named(tmp_path):
    rng = np.random.default_rng(7)
    data, at, _ = _with_a_reaction()
    t, end = data["a"].index, at + pd.Timedelta("59min")
    same = np.convolve(rng.normal(size=len(t) + 299), np.ones(300) / 17, "valid")
    data = {f"t{k}": pd.Series(same + rng.normal(0, 0.05, len(t)), index=t) for k in range(3)} | {"a": data["a"], "b": data["b"]}
    event = (t >= at) & (t <= end)
    data["t1"] = data["t1"] + np.where(event, np.cumsum(event) / event.sum() * 0.4, 0.0)
    store = _store(tmp_path, data)
    got = rank(store, at, end)
    assert got.ranked[0].channel == "t1" and got.ranked[0].steady >= 1.3 and got.ranked[0].shown == got.ranked[0].steady
    assert all(x.steady == 0 for x in rank(store, at, end, explain=False).ranked)


def test_weak_hints_change_the_order_but_not_what_is_called_unusual(tmp_path):
    data, at, end = _with_a_free_channel()
    data["free"][at:end] = data["free"][:at].iloc[-2]
    got = rank(_store(tmp_path, data), at, end)
    assert got.ranked[0].hints > 1 and all(x.shown == x.apart + x.hints for x in got.ranked)
    assert all(x.flagged == (max(x.apart, x.short) >= 3.29) for x in got.ranked)
    short = {c: x[at - pd.Timedelta("5D"):] for c, x in data.items()}  # too few stretches of ten minutes
    assert all(x.hints == 0 and x.shown == x.apart for x in rank(_store(tmp_path / "short", short), at, end).ranked)


def test_a_channel_whose_data_are_late_does_not_make_its_healthy_twin_look_wrong(tmp_path):
    data, at, end = _with_a_reaction()
    rng, t = np.random.default_rng(8), data["a"].index
    same = np.convolve(rng.normal(size=len(t) + 19), np.ones(20) / 4, "valid")
    data |= {"twin": pd.Series(same, index=t), "late": pd.Series(same + rng.normal(0, 0.01, len(t)), index=t)[:at - pd.Timedelta("5min")]}
    end = at + pd.Timedelta("29min")
    got = next(x for x in rank(_store(tmp_path, data), at, end).ranked if x.channel == "twin")
    assert got.steady == 0


def _with_a_free_channel():
    data, at, end = _with_a_reaction()
    index = data["a"].index
    data["free"] = pd.Series(np.random.default_rng(9).normal(size=len(index)), index=index)  # nothing else explains it
    return data, at - pd.Timedelta("2D"), end - pd.Timedelta("2D")


def test_a_channel_that_stands_still_comes_first_and_says_so(tmp_path):
    data, at, end = _with_a_free_channel()
    data["free"][at:end] = data["free"][:at].iloc[-2]
    store = _store(tmp_path, data)
    got = rank(store, at, end).ranked[0]
    assert got.channel == "free" and got.apart == got.still >= 1.3 and got.shown > got.still and not got.misfit
    assert ("stands still" in got.detail) == (got.still >= 3.29)
    assert all(x.still == 0 for x in rank(store, at, end, explain=False).ranked)


@pytest.mark.parametrize("back", ["8min", "2h"])
def test_a_channel_that_sends_nothing_for_a_while_does_not_seem_to_stand_still(tmp_path, back):
    data, at, end = _with_a_free_channel()
    x = data["free"]
    data["free"] = x[(x.index < at + pd.Timedelta("2min")) | (x.index > at + pd.Timedelta(back))]
    assert next(c for c in rank(_store(tmp_path, data), at, end).ranked if c.channel == "free").still == 0


def test_a_gap_and_a_slower_channel_do_not_stop_the_explaining(tmp_path):
    data, at, end = _with_a_reaction()
    gap = slice(at - pd.Timedelta("3D"), at - pd.Timedelta("2D"))
    data = {c: s.drop(s[gap].index) for c, s in data.items()}
    data["a"] = data["a"][::7]
    got = rank(_store(tmp_path, data), at, end)
    assert got.explained and got.ranked[0].channel == "valve" and len(got.ranked) == 4


def test_nothing_is_explained_with_too_little_to_learn_from_or_a_load_channel(tmp_path, monkeypatch):
    data, at, end = _with_a_reaction()
    store = _store(tmp_path, data)
    store.meta["operating"] = ["valve"]
    assert not rank(store, at, end).explained
    store.meta["operating"] = []
    monkeypatch.setattr("src.chronoscope.pilot.ranking.ROWS_PER_TERM", 10_000)
    assert not rank(store, at, end).explained


def test_what_comes_after_the_event_does_not_change_the_explaining(tmp_path):
    data, at, end = _with_a_reaction()
    full = rank(_store(tmp_path / "a", data), at, end)
    cut = rank(_store(tmp_path / "b", {c: s[:end] for c, s in data.items()}), at, end)
    assert {x.channel: x.rest for x in full.ranked} == {x.channel: x.rest for x in cut.ranked}


def test_where_nothing_stands_out_nothing_is_explained(tmp_path):
    data, at, _ = _with_a_reaction()
    quiet = at - pd.Timedelta("2D")
    store = _store(tmp_path, data)
    got = rank(store, quiet, quiet + pd.Timedelta("9min"))
    assert max(x.short for x in got.ranked) < 1.3 and not got.explained


def test_a_huge_number_does_not_spoil_the_scores_of_the_others(tmp_path):
    """Packed bits that were read as a number, about 1e53: in single precision that is an infinity, and all channels had the same score."""
    rng = np.random.default_rng(0)
    t = pd.date_range("2026-01-01", periods=30 * 1440, freq="1min")
    data = {f"v{k}": pd.Series(rng.normal(size=len(t)), t) for k in range(6)}
    at = t[25 * 1440]
    data["v3"].loc[at:at + pd.Timedelta(minutes=30)] += 25
    scores = []
    for name, more in (("without", {}), ("with", {"bits": pd.Series(rng.integers(0, 2, len(t)) * 1.1e53, t)})):
        store = Store(tmp_path / name, create=True)
        store.append(data | more)
        got = rank(store, at)
        assert got.ranked[0].channel == "v3" and got.ranked[0].shown > got.ranked[1].shown + 1
        scores.append({x.channel: x.shown for x in got.ranked if x.channel != "bits"})
    assert scores[1]["v3"] == pytest.approx(scores[0]["v3"], abs=0.5)
