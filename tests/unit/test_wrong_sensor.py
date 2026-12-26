import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import wrong_sensor as w


def test_faults_change_only_the_event():
    x, rng = np.arange(100.0), np.random.default_rng(0)
    for kind in w.FAULTS:
        y = w.broken(x, kind, 3.0, rng)
        assert (y[:-w.EVENT] == x[:-w.EVENT]).all() and (y[-w.EVENT:] != x[-w.EVENT:]).any()
    assert (w.broken(x, "stuck", 3.0, rng)[-w.EVENT:] == x[-w.EVENT - 1]).all()
    assert abs(w.broken(x, "drift", 3.0, rng)[-1] - x[-1]) == pytest.approx(3)


def test_the_test_is_run_once(tmp_path):
    done = tmp_path / "out.json"
    done.write_text("{}")
    with pytest.raises(SystemExit):
        w.main(["--root", str(tmp_path), "--part", "test", "--json", str(done)])


def test_a_whole_run_on_invented_sensors(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "PAST", 1500)
    monkeypatch.setitem(w.PARTS, "practice", ("2020-01-07", "2020-01-12"))
    rng = np.random.default_rng(1)
    t = pd.date_range("2020-01-01 00:05", periods=3000, freq="5min")
    same = np.sin(np.arange(3000) / 40)
    (tmp_path / "air").mkdir()
    for c in range(4):
        pd.DataFrame({"time": t, f"t{c}": same + rng.normal(0, 0.02, 3000)}).to_csv(tmp_path / "air" / f"t{c}.csv", index=False)
    d = w.table(tmp_path)
    assert d.shape == (3000, 4) and list(d) == [f"air/t{c}" for c in range(4)]
    w._open(tmp_path)
    r = w.one((2500, 2, "shift", 5, 1.0))
    assert r["new"]["in3"] == 1 and r["new"]["names"][0] == "air/t2"
    json.dumps(r)
