"""EXP-032 helpers on made-up data."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import cats


def test_read_faults(tmp_path):
    p = tmp_path / "m.csv"
    p.write_text("start_time,end_time,root_cause,affected,category\n2023-01-12 15:11:45,2023-01-12 15:20:05,bso3,['cfo1'],12\n")
    (f,) = cats.read_faults(str(p))
    assert f.root == "bso3" and f.affected == ["cfo1"] and f.category == 12
    assert str(f.start.tz) == "UTC"


def test_baseline_order_and_hit_rates():
    t = pd.date_range("2023-01-01", periods=100, freq="s", tz="UTC")
    df = pd.DataFrame({"a": np.zeros(100), "b": np.zeros(100), "c": np.zeros(100)}, index=t)
    df.iloc[50:55, 1] = 5.0
    df.iloc[50:55, 2] = 2.0
    f = cats.Fault(t[50], t[54], "c", ["b"], 1)
    order = cats.baseline_order(df, f, pd.Series(0.0, index=df.columns), pd.Series(1.0, index=df.columns))
    assert order[:2] == ["b", "c"]
    h = cats.hit_rates([order], [f])
    assert h["root_top1"] == 0 and h["root_top3"] == 1 and h["affected_top1"] == 1 and h["root_or_affected_top1"] == 1


def test_onset_order_uses_flagged_channels_only():
    t = pd.Timestamp("2023-01-01", tz="UTC")
    r = [SimpleNamespace(channel="x", flagged=True, onset=t + pd.Timedelta(minutes=10), score=9),
         SimpleNamespace(channel="y", flagged=True, onset=t, score=4),
         SimpleNamespace(channel="z", flagged=False, onset=t, score=1)]
    assert cats.onset_order(r) == ["y", "x"]


def test_day_counts():
    trig = np.zeros(300, bool)
    trig[[10, 100, 250]] = True
    day = np.r_[np.zeros(150, int), np.ones(150, int)]
    c = cats.day_counts(trig, [(95, 110), (200, 210)], day, merge=0)
    assert list(c["tp"]) == [1, 0] and list(c["n"]) == [1, 1] and list(c["fp"]) == [1, 1]
    assert c["free"].sum() == 300 - 16 - 11 and c["quiet"].sum() == c["free"].sum() - 2


def test_alerts_run_live(monkeypatch):
    monkeypatch.setattr(cats, "NOMINAL_ROWS", 2000)
    rng = np.random.default_rng(1)
    t = pd.date_range("2023-01-01", periods=4000, freq="s", tz="UTC")
    df = pd.DataFrame({c: rng.normal(size=4000) for c in ("bed1", "bso1")}, index=t)
    df.iloc[3000:3020, 0] += 1e5  # rarity 6 needs a large excess over a 2,000-row reference
    f = cats.Fault(t[3000], t[3019], "bed1", ["cfo1"], 1)
    res = cats.test_alerts(df, [f])
    assert res["method"]["found"] == 1 and res["threshold"]["found"] == 1
    m1, _ = cats.system_triggers(df)
    df.iloc[3500:, 1] += 100  # the future must not change earlier triggers
    m2, _ = cats.system_triggers(df)
    assert np.array_equal(m1[:1500], m2[:1500])


def test_runs_once(tmp_path):
    out = tmp_path / "a.json"
    out.write_text("{}")
    with pytest.raises(SystemExit, match="run once"):
        cats.main(["alerts", "--data", "x", "--meta", "y", "--json", str(out)])
