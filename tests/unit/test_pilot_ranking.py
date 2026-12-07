import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.ranking import check, rank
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
    got = rank(_store(tmp_path, data), AT, end)
    assert [r.channel for r in got.ranked[:5]] == frozen["events"][0]["top5"]["rarity"]


def test_ranks_the_broken_channels_and_their_onset(tmp_path):
    r = rank(_store(tmp_path, _series()), AT)
    assert {x.channel for x in r.ranked[:2]} == {"channel_3", "channel_5"}
    top = {x.channel: x for x in r.ranked}
    assert top["channel_3"].onset == AT and top["channel_5"].onset == AT + pd.Timedelta("10min")
    assert top["channel_3"].flagged and not r.ranked[-1].flagged
    assert "in the window" in top["channel_3"].detail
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
