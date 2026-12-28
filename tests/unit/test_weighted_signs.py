"""EXP-073: a live alert that adds up weak signs."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import weighted_signs as w

BAD = w.START + 20 * w.DAY + 40


@pytest.fixture(scope="module")
def table():
    rng = np.random.default_rng(0)
    n = w.START + 45 * w.DAY
    day = np.sin(np.arange(n) * 2 * np.pi / w.DAY)
    x = np.stack([10 * k + (k + 1) * (day + 0.05 * rng.normal(size=n)) for k in range(5)], 1)
    x[BAD:BAD + 4, 2] += 4  # inside twice the usual range, but nothing jumps like that
    return x


@pytest.fixture(scope="module")
def sums(table):
    return w.total(table, 2)


def test_a_jump_is_told_on_its_own_channel_and_ordinary_days_are_quiet(sums):
    assert sums[BAD, 2] >= w.ALERT
    told = w.messages(sums >= w.ALERT)
    assert (BAD, 2) in told and len(told) <= 2


def test_nothing_from_later_is_used(table, sums):
    cut = BAD + 3
    x = table[:cut].copy()
    assert np.allclose(np.nan_to_num(w.total(x, 2), neginf=-99), np.nan_to_num(sums[:cut], neginf=-99), atol=1e-3)
    y = table.copy()
    y[cut:] = 1e6
    assert np.allclose(w.distance(y)[:cut], w.distance(table)[:cut], atol=1e-3)


def test_gaps_and_a_channel_that_sends_nothing(table):
    x = table.copy()
    x[:, 1] = np.nan
    x[::7, 3] = np.nan
    s = w.total(x, 2)
    assert np.isinf(s[:, 1]).all() and np.isinf(s[::7, 3]).all() and s[BAD, 2] >= w.ALERT


def test_counting():
    m = np.zeros((1_000, 2), int)
    m[300:304, 0], m[310, 0], m[400, 0], m[600:602, 1] = 2, 2, 2, 1
    there = np.ones(m.shape, bool)
    assert w.troubles(m, there, 0) == [(300, 311, 0)]  # 400 comes less than a day later, channel 1 has no failed sensor
    on = np.zeros(m.shape, bool)
    on[302:340, 0], on[500, 0], on[603, 1], on[900, 0] = True, True, True, True
    told = w.messages(on)
    assert told == [(302, 0), (603, 1), (900, 0)]  # 500 is the same incident
    hours, right = w.compare(told, m, [(300, 311, 0)])
    assert hours.tolist() == [0.5] and right.tolist() == [True, True, False]


def test_the_river_is_read_and_judged_once(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(w, "FAR", 6.0)
    rng, at = np.random.default_rng(1), pd.date_range("2020-10-01", "2021-03-01", freq="15min", inclusive="left")
    for d in ("Raw_data/RawAquatic", "Raw_data/RawClimate", "QC_data"):
        (tmp_path / d).mkdir(parents=True)
    bad = pd.date_range("2021-01-20 10:00", periods=3, freq="15min").append(pd.date_range("2021-02-10 10:00", periods=3, freq="15min"))
    raw = pd.DataFrame(rng.normal(size=(len(at), 8)), at, ["BattVolt", "EXOVolt", *w.VARIABLES])
    raw.loc[bad, "pH"] += 40
    code = pd.Series("", at)
    code[bad] = "SM"
    for y in (2020, 2021):
        k = at.year == y
        raw[k].rename_axis("LocalDateTime").to_csv(tmp_path / f"Raw_data/RawAquatic/RawAquatic_A_{y}.csv")
        for c in w.VARIABLES:
            pd.DataFrame({f"{c}_QC1": 0.0, "QualifierCode": code[k] if c == "pH" else ""}, at[k]).rename_axis("LocalDateTime").to_csv(tmp_path / f"QC_data/QC_data_{c}_A_{y}.csv")
        for s in ("LR_GC_C", "LR_TG_C"):
            pd.DataFrame({"AirTemp": rng.normal(size=k.sum())}, at[k]).rename_axis("LocalDateTime").to_csv(tmp_path / f"Raw_data/RawClimate/DataSetClimate_{s}_{y}.csv")
    v, m, start = w.river(tmp_path)
    keep = slice(at[0], at[-1])
    first = v.index.searchsorted(at[0])
    out = w.judge(v.loc[keep], m[first:first + len(at)], start - first, 2)
    assert out["sensors"] == 6 and out["troubles"] == 2 and out["rules"]["new"]["found"] == 1.0
    monkeypatch.setattr(w, "river", lambda root: (v.loc[keep], m[first:first + len(at)], start - first))
    file = tmp_path / "out.json"
    w.main(["--river", str(tmp_path), "--json", str(file)])
    assert set(json.loads(file.read_text())["questions"]) == {"1 better than today's alert", "2 better than a simple limit", "3 usable"}
    with pytest.raises(SystemExit):
        w.main(["--river", str(tmp_path), "--json", str(file)])
    capsys.readouterr()


def test_the_weather_station_log(tmp_path):
    t = pd.date_range("2018-04-05", periods=3 * 1440, freq="1min")
    d = pd.DataFrame(1.0, t, ["RECORD", "BattV", *w.LOGGED.values()])
    head = "a\nTIMESTAMP," + ",".join(d) + "\nb\nc\n"
    (tmp_path / "FCRmet_legacy_2018.csv").write_text(head + d.to_csv(header=False))
    (tmp_path / "MET_maintenancelog_new.csv").write_text(
        "head\nF; 5; M; 2018-04-06 10:07:00 EST; 2018-04-06 10:20:00 EST; WindSpeed_Average_m_s; WindDir_degrees; 4; NA; NA; ice\n"
        "F; 5; M; 2018-04-07 10:00:00 EST; 2018-04-07 10:10:00 EST; Rain_Total_mm; NA; 1; NA; NA; cleaned\n")
    v, m, _ = w.station(tmp_path)
    m = pd.DataFrame(m, v.index, v.columns)
    assert m.loc["2018-04-06 10:00":"2018-04-06 10:15", ["WS_ms_Avg", "WindDir"]].eq(2).all().all()
    assert m.loc["2018-04-07 10:00", "Rain_mm_Tot"] == 1 and (m["BattV"] == -1).all() and (m > 0).sum().sum() == 5
