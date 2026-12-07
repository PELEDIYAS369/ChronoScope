import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import status_channels as sc
from src.chronoscope.spacecraft.esa_adb import ESAMission

T0 = pd.Timestamp("2000-01-01")


def test_indicators_one_per_state():
    s = pd.Series(["b", "a", "c", "a"], index=pd.date_range(T0, periods=4, freq="1min"))
    assert [list(x) for x in sc.indicators(s)] == [[0, 1, 0, 1], [1, 0, 0, 0], [0, 0, 1, 0]]


def test_sd_floor_only_matters_for_constant_references():
    x = np.array([0.0, 1.0])
    assert sc.max_z(x, 0.0, 0.0, 0.0) == 0
    assert sc.max_z(x, 0.0, 0.0, sc.SD_FLOOR) > 1e6
    assert sc.max_z(np.zeros(2), 0.0, 0.0, sc.SD_FLOOR) == 0
    assert sc.max_z(x, 0.25, 0.5, sc.SD_FLOOR) == pytest.approx(1.5)


def test_run_ranks_the_flipped_channel_first(tmp_path):
    (tmp_path / "channels").mkdir()
    idx = pd.date_range(T0, periods=288 * 80, freq="5min")
    at = pd.Timestamp("2000-03-10T12:00")
    words = {f"channel_{k}": pd.Series("value_0", index=idx, dtype=object) for k in range(1, 7)}
    words["channel_2"].iloc[::10] = "value_1"  # flips all the time: normal
    for day in range(3):
        words["channel_4"].loc[at + pd.Timedelta(days=day):at + pd.Timedelta(days=day, minutes=30)] = "value_1"
    for k, s in words.items():
        s.to_frame(k).to_pickle(tmp_path / "channels" / f"{k}.zip")
    rows = [(f"id_{d}", "channel_4", f"{at + pd.Timedelta(days=d)}Z", f"{at + pd.Timedelta(days=d, minutes=30)}Z")
            for d in range(3)]
    pd.DataFrame(rows, columns=["ID", "Channel", "StartTime", "EndTime"]).to_csv(tmp_path / "labels.csv", index=False)
    pd.DataFrame([(r[0], "Anomaly") for r in rows], columns=["ID", "Category"]).to_csv(
        tmp_path / "anomaly_types.csv", index=False)
    r = sc.run(ESAMission(tmp_path), pd.Timestamp("2000-03-01"), warmup=288)
    assert r["states"]["channel_4"] == 2 and r["states"]["channel_1"] == 1
    assert [e["top3"]["rarity"][0][0] for e in r["events"]] == ["channel_4"] * 3
    assert r["groups"]["test Anomaly"]["top3"]["B1_globalstd"] == 3
    assert r["verdict"] == "FAIL"  # cannot beat a B1 that is also perfect


def test_runs_once(tmp_path, monkeypatch):
    out = tmp_path / "r.json"
    out.write_text("{}")
    monkeypatch.setattr("sys.argv", ["x", "--root", "x", "--split", "2004-01-01", "--json", str(out)])
    with pytest.raises(SystemExit):
        sc.main()
