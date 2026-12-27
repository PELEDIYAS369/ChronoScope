"""EXP-071: the harness around the marks and readings of weather and river stations."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import weather_stations as s

AT = pd.date_range("2019-01-01", periods=45 * 96, freq="15min")
HEAD = "# Site Information\n# SiteCode: X\n#\n"


@pytest.fixture
def root(tmp_path):
    rng = np.random.default_rng(5)
    common = np.cumsum(rng.normal(0, 0.05, len(AT)))
    for box in ("AA_C", "BB_C", "CC_A"):
        d = pd.DataFrame({"LocalDateTime": AT, "UTCOffset": -7, "DateTimeUTC": AT})
        (tmp_path / "raw" / box).mkdir(parents=True)
        (tmp_path / "qc" / box).mkdir(parents=True)
        for k in range(1, 7):
            v, q = 10 + common + rng.normal(0, 0.1, len(AT)), np.full(len(AT), "", dtype=object)
            if (box, k) == ("BB_C", 3):
                v[40 * 96:40 * 96 + 4] += 9  # the failure to find
                q[40 * 96:40 * 96 + 4] = "SM"
                q[30 * 96:30 * 96 + 40] = "SM"  # too long
                q[35 * 96:35 * 96 + 4] = "ICE"  # not a failure of the sensor
                q[36 * 96] = "LI"  # one value only
            if box == "CC_A" and k <= 4:  # the whole station
                q[42 * 96:42 * 96 + 4] = "S"
            d[f"T{k}"] = v
            pd.DataFrame({"LocalDateTime": AT, "UTCOffset": -7, "DateTimeUTC": AT, f"T{k}": 0.0, "CensorCode": "nc", "QualifierCode": q}).to_csv(
                p := tmp_path / "qc" / box / f"{box}_T{k}_SourceID_1_QC_1.csv", index=False)
            p.write_text(HEAD + p.read_text())
        d.loc[7, "T2"] = -9999
        d.to_csv(p := tmp_path / "raw" / box / f"{box}_SourceID_1_QC_0_Year_2019.csv", index=False)
        p.write_text(HEAD + p.read_text())
        (tmp_path / "raw" / box / f"{box}_SourceID_1_QC_0_Year_2020.csv").write_text("")  # a year without a file
    return tmp_path


def test_readings_come_from_the_raw_files_and_marks_from_the_checked_ones(root):
    v, m = s.table(root)
    assert v.shape == m.shape == (len(AT), 18)
    assert np.isnan(v["AA_C/T2"].iloc[7]) and v["AA_C/T1"].iloc[100] != 0
    assert (m["BB_C/T3"] == "SM").sum() == 44


def test_only_a_short_mark_on_a_few_sensors_is_a_trouble(root):
    v, m = s.table(root)
    (j,) = s.troubles(v, m)
    assert (j["a"], j["b"], v.columns[j["c"]], len(j["who"])) == (40 * 96, 40 * 96 + 3, "BB_C/T3", 1)


def test_two_marked_sensors_are_one_trouble_and_either_is_right(root):
    v, m = s.table(root)
    m.iloc[40 * 96 + 1:40 * 96 + 5, list(v).index("BB_C/T4")] = "S"
    (j,) = s.troubles(v, m)
    assert [v.columns[k] for k in j["who"]] == ["BB_C/T3", "BB_C/T4"]


def test_the_marked_sensor_is_the_one_to_find(root, monkeypatch, capsys):
    monkeypatch.setattr(s.run, "__defaults__", (1,))
    s.main(["--root", str(root), "--count"])
    assert json.loads(capsys.readouterr().out)["usable"] == 1
    out = root / "now.json"
    s.main(["--root", str(root), "--json", str(out)])
    (row,) = json.loads(out.read_text())["cases"]
    assert row["named"] == ["BB_C/T3"] and row["rank"]["first"] == 1 and row["samples"] == 4 and row["chance"] == pytest.approx(3 / 18)
    with pytest.raises(SystemExit):
        s.main(["--root", str(root), "--json", str(out)])  # run once
    s.main(["--verdict", *[str(out)] * 4])
    assert json.loads(capsys.readouterr().out.split("\n", 3)[3])["question 1"]["verdict"] == "FAIL"  # level is not better


def test_runs_on_different_troubles_are_not_compared():
    row = {"start": "2019-01-01", "sensor": "a", "channels": 20}
    with pytest.raises(SystemExit):
        s.verdict([row], [row], [row], [row | {"channels": 21}])
