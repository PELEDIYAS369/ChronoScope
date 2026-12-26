"""EXP-067: the harness around the marks and readings of the forest's soil sensors."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import forest_soil as s

START = pd.Timestamp("2015-01-01")
AT = pd.date_range(START, periods=45 * 96, freq="15min")


def marks(*spans, level=2):
    m = pd.Series(0, index=AT)
    for a, b in spans:
        m[START + pd.Timedelta(a):START + pd.Timedelta(b)] = level
    return m


def test_marks_close_together_are_one_trouble_and_the_next_needs_a_day_without_one():
    found = s.troubles(marks(("5D", "5D 3h"), ("5D 8h", "6D"), ("6D 12h", "7D"), ("20D", "20D 1h")))
    assert [(j["a"] - START, j["b"] - START) for j in found] == [(pd.Timedelta("5D"), pd.Timedelta("6D")), (pd.Timedelta("20D"), pd.Timedelta("20D 1h"))]


def test_minor_marks_single_readings_and_marks_from_the_first_day_are_not_a_trouble():
    assert not s.troubles(marks(("5D", "6D"), level=1))
    assert not s.troubles(marks(("5D", "5D")))
    assert not s.troubles(marks(("0D", "3D")))


@pytest.fixture
def root(tmp_path):
    rng = np.random.default_rng(3)
    common = np.cumsum(rng.normal(0, 0.05, len(AT)))
    for box in range(3):
        d = pd.DataFrame({"Date.time": AT.strftime("%Y-%m-%dT%H:%M:%SZ")})
        for k in range(1, 7):
            v, f = 25 + common + rng.normal(0, 0.1, len(AT)), np.full(len(AT), "900000", dtype=object)
            if (box, k) == (1, 4):  # one sensor fails for three days
                v[40 * 96:43 * 96] += rng.normal(0, 3, 3 * 96)
                f[40 * 96:43 * 96] = "902000"
            if box == 2 and k <= 4:  # the whole box
                f[38 * 96:39 * 96] = "902000"
            if (box, k) == (0, 1):  # only an automatic rule
                f[36 * 96:37 * 96] = "900020"
            d[f"Box{box}_Moist{k} [%]"], d[f"Box{box}_Moist{k}_f"] = v, f
        d.loc[10, f"Box{box}_Moist2 [%]"] = np.nan
        d.to_csv(tmp_path / f"soilnet_box{box}.csv", index=False)
    return tmp_path


def test_the_sensor_a_person_marked_is_the_one_to_find(root, monkeypatch, capsys):
    monkeypatch.setattr(s.run, "__defaults__", (1,))
    s.main(["--root", str(root), "--count"])
    counted = json.loads(capsys.readouterr().out)
    assert counted["sensors"] == 18 and counted["found"] == counted["usable"] == 1 and counted["longer than 2 days"] == 1
    out = root / "now.json"
    s.main(["--root", str(root), "--json", str(out)])
    assert "in3" not in capsys.readouterr().out
    [case] = json.loads(out.read_text())["cases"]
    assert case["named"] == "Box1_Moist4" and case["channels"] == 18 and case["past days"] == 30 and case["rank"]["first"] == 1.0
    with pytest.raises(SystemExit):
        s.main(["--root", str(root), "--json", str(out)])
    s.main(["--verdict", str(out), str(out)])
    told = json.loads(capsys.readouterr().out)
    assert told["question 2"]["verdict"] == "FAIL" and told["lead"]["before"] == [0, 0, 0]  # the same version twice


def test_runs_on_different_troubles_are_not_compared():
    case = {"start": "2015-01-01", "named": "a", "channels": 20}
    with pytest.raises(SystemExit):
        s.verdict([case], [case | {"named": "b"}])


def test_a_silent_or_marked_sensor_is_not_ranked(root):
    data = s.load(root)
    [j] = s.jobs(data)
    data["Box0_Moist3"] = data["Box0_Moist3"].loc[:j["a"]]
    data["Box0_Moist5"].loc[j["a"]:, "m"] = 1
    past, keep = s.usable(data, j)
    assert past == 30 and len(keep) == 16 and not {"Box0_Moist3", "Box0_Moist5"} & set(keep)
