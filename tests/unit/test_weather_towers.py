"""EXP-072: which sensor of a weather tower looked wrong?"""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import weather_towers as w

AT = pd.Timestamp("2017-02-20 15:00")  # UTC, ten o'clock in Tennessee


@pytest.fixture
def root(tmp_path):
    rng = np.random.default_rng(0)
    t = pd.date_range("2017-01-01", periods=60 * 96, freq="15min")
    for name in ("TOWA", "TOWB"):
        d = pd.DataFrame(np.round(rng.normal(size=(len(t), 9)), 3), columns=[f"TempC_{k:03}m" for k in range(8)] + ["AbsHum_015m"], index=t)
        if name == "TOWA":
            d.loc[AT, "TempC_003m"] += 30
        d.insert(0, "timestampUTC", t.strftime("%Y%m%d%H%M%S"))
        marks = [("2017-02-20 10:00:00", "", "towa", "TempC_003m"), ("2017-02-22 10:00:00", "2017-02-22 10:15:00", "towa", "TempC_004m"),
                 ("2017-02-24 10:00:00", "2017-02-24 18:00:00", "towa", "TempC_005m"), ("2017-02-26 10:00:00", "", "towa", "AbsHum_015m")] if name == "TOWA" else []
        for kind, x in (("original-qc", d), ("manual-outlier-id", pd.DataFrame(marks, columns=["datetime_start", "datetime_end", "tower", "column"]))):
            (tmp_path / w.NAME.format(kind)).mkdir(exist_ok=True)
            x.to_csv(tmp_path / w.NAME.format(kind) / f"{name}_2017-2022_{kind}.csv", index=False)
    return tmp_path


def test_marks_are_turned_from_local_time_and_long_or_derived_ones_are_left_out(root):
    got = [(v.index[p], len(v) - p, named, v.shape[1]) for v, p, named, _ in w.jobs(root)]
    assert got == [(AT, 1, ["TOWA/TempC_003m"], 16), (AT + pd.Timedelta("2D"), 2, ["TOWA/TempC_004m"], 16)]
    assert w.count(root)["samples"] == {"1": 1, "2": 1}


def test_run_once_and_verdict(root, capsys):
    out = root / "now.json"
    w.main(["--root", str(root), "--json", str(out)])
    rows = json.loads(out.read_text())["cases"]
    assert rows[0]["rank"]["in3"] == 1 and rows[0]["rank"]["names"][0] == "TOWA/TempC_003m"
    with pytest.raises(SystemExit):
        w.main(["--root", str(root), "--json", str(out)])
    capsys.readouterr()
    w.main(["--verdict", *[str(out)] * 4])
    got = json.loads(capsys.readouterr().out)
    assert got["first three"]["one reading"]["troubles"] == 1 and got["question 1"]["verdict"] == "FAIL"  # the same as itself is not better
    with pytest.raises(SystemExit):
        w.verdict(rows, rows[:1], rows, rows)
