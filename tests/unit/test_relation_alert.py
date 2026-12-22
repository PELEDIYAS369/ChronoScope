"""EXP-035: the relation alert and the scoring of its test, on made-up data."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import pump_set as ps
from src.chronoscope.spacecraft.range_alert import alerts
from src.chronoscope.spacecraft.relation_alert import leftover, system_alerts


def _system(n, seed=0):
    """Three channels driven by one load, and one that never moves."""
    rng = np.random.default_rng(seed)
    load = rng.uniform(-1, 1, n)
    return np.column_stack([load * k + rng.normal(0, 0.02, n) for k in (1, -2, 3)] + [np.full(n, 7.0)])


PAST = _system(4000)


def test_leftover_is_the_ridge_prediction_error():
    new = _system(500, 1)
    a, b = leftover(PAST, new)
    z = (PAST - PAST.mean(0)) / np.where(PAST.std(0) > 0, PAST.std(0), 1)
    x, y = z[:2000, 1:], z[:2000, 0]
    w = np.linalg.solve(x.T @ x / 2000 + 0.1 * np.eye(3), x.T @ y / 2000)
    assert a[:, 0] == pytest.approx(z[:, 0] - z[:, 1:] @ w)
    assert b.shape == new.shape and np.abs(b[:, :3]).max() < 0.5


def test_no_alert_on_normal_data():
    assert not system_alerts(PAST, _system(3000, 1)).any()


def test_a_stuck_channel_inside_its_range_is_found_only_by_the_relation():
    new = _system(3000, 1)
    new[1500:1700, 0] = 0.8
    assert not any(alerts(PAST[:, c], new[:, c], beyond=0.1).any() for c in range(4))
    hit = np.flatnonzero(system_alerts(PAST, new))
    assert 1500 <= hit[0] < 1600 and hit[-1] < 1760


def test_a_channel_that_never_moved_alerts_when_it_does():
    new = _system(1000, 1)
    new[500:520, 3] = 9
    assert system_alerts(PAST, new)[500:520].any()


def test_alerts_use_only_earlier_samples():
    new = _system(2000, 1)
    new[900:950, 1] = 0.5
    assert (system_alerts(PAST, new)[:1000] == system_alerts(PAST, new[:1000])).all()


def test_one_channel_has_no_relation_view():
    assert not system_alerts(PAST[:, :1], _system(500, 1)[:, :1]).any()


def test_pump_test_end_to_end(tmp_path, capsys):
    for i, f in enumerate(ps.RUNS):
        rng = np.random.default_rng(i)
        load = rng.uniform(-1, 1, 1100)
        t = pd.DataFrame({c: load * (k + 1) + rng.normal(0, 0.02, 1100) for k, c in enumerate("abcdefgh")})
        t["anomaly"] = t["changepoint"] = 0.0
        t.loc[700:899, "anomaly"] = 1.0
        t.loc[700:899, "d"] = 3.0
        t.insert(0, "datetime", pd.date_range("2020-01-01", periods=1100, freq="s"))
        (tmp_path / f).parent.mkdir(exist_ok=True)
        t.to_csv(tmp_path / f, sep=";", index=False)
    out = tmp_path / "out.json"
    ps.main(["test", "--root", str(tmp_path), "--json", str(out)])
    res = json.loads(out.read_text())
    assert (res["R"]["found"], res["R"]["faults"], res["B"]["found"]) == (34, 34, 0)
    assert res["M"]["found"] <= 2  # by luck: the fault stays inside the range
    assert res["R_minus_B_ci95"][0] > 0 and res["labelled_past_samples"] == 0
    with pytest.raises(SystemExit):
        ps.main(["test", "--root", str(tmp_path), "--json", str(out)])
    capsys.readouterr()
    ps.main(["digest", "--root", str(tmp_path)])
    assert len(capsys.readouterr().out.strip()) == 64
