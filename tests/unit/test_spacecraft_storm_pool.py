"""Unit tests for pooling storm-vs-quiet reset rates over satellites (DEC-017)."""

import json

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scipy")

from src.chronoscope.spacecraft.satnogs import _rate_ratio_ci  # noqa: E402
from src.chronoscope.spacecraft.storm_pool import (  # noqa: E402
    analyze,
    clean_counter,
    main,
    pooled_rate_ratio,
    satellite_gaps,
    strata_table,
    uptime_to_counter,
)


def _strata(rows):
    return pd.DataFrame(rows, columns=["sat", "month", "c1", "c2", "e1", "e2"])


def test_single_stratum_matches_exact_poisson_ci():
    r = pooled_rate_ratio(_strata([("a", "2024-05", 6, 20, 50.0, 500.0)]))
    assert r["ratio"] == pytest.approx((6 / 50) / (20 / 500), rel=1e-6)
    assert r["mh_ratio"] == pytest.approx(r["ratio"], rel=1e-6)
    assert r["ci95"] == pytest.approx(_rate_ratio_ci(6, 50.0, 20, 500.0), rel=1e-4)


def test_stratification_removes_confounding():
    # No storm effect in either month, but the busy month is quiet and the calm month stormy.
    st = _strata([("a", "2021-06", 2, 98, 2.0, 98.0), ("a", "2024-05", 5, 5, 50.0, 50.0)])
    crude = (7 / 52) / (103 / 148)
    assert crude < 0.25
    r = pooled_rate_ratio(st)
    assert r["ratio"] == pytest.approx(1.0, rel=1e-6)
    assert r["storm_resets_expected"] == pytest.approx(7.0)
    assert r["ci95"][0] < 1 < r["ci95"][1]


def test_zero_and_all_storm_counts():
    r0 = pooled_rate_ratio(_strata([("a", "m", 0, 10, 10.0, 100.0)]))
    assert r0["ratio"] == 0.0 and r0["ci95"][0] == 0.0 and np.isfinite(r0["ci95"][1])
    r1 = pooled_rate_ratio(_strata([("a", "m", 10, 0, 10.0, 100.0)]))
    assert r1["ratio"] == float("inf") and r1["ci95"][0] > 1 and r1["mh_ratio"] is None


def test_uninformative_strata_do_not_matter():
    base = [("a", "m", 6, 20, 50.0, 500.0)]
    extra = [("a", "n", 0, 40, 0.0, 700.0), ("b", "m", 0, 0, 50.0, 700.0)]
    a, b = pooled_rate_ratio(_strata(base)), pooled_rate_ratio(_strata(base + extra))
    assert b["strata_informative"] == 1 and b["ci95"] == pytest.approx(a["ci95"])
    assert pooled_rate_ratio(_strata([]))["ratio"] is None


def test_exact_ci_covers_a_known_effect():
    rng = np.random.default_rng(0)
    hits = 0
    for _ in range(60):
        rows = []
        for sat in range(3):
            for m in range(8):
                rate, e1, e2 = rng.uniform(0.002, 0.02), rng.uniform(10, 60), 650.0
                rows.append((sat, m, rng.poisson(3 * rate * e1), rng.poisson(rate * e2), e1, e2))
        lo, hi = pooled_rate_ratio(_strata(rows))["ci95"]
        hits += lo <= 3 <= hi
    assert hits >= 54  # at least nominal coverage, allowing for Monte Carlo noise


def test_satellite_gaps_storm_label_long_gap_and_decluster():
    kp = pd.Series(2.0, index=pd.date_range("2024-05-10", periods=24, freq="3h", tz="UTC"))
    kp.loc["2024-05-11 00:00":"2024-05-11 03:00"] = 8.0
    idx = pd.to_datetime(["2024-05-10T01:00Z", "2024-05-10T02:00Z", "2024-05-11T01:00Z",
                          "2024-05-11T02:00Z", "2024-05-11T04:00Z", "2024-05-11T10:00Z"])
    c = pd.Series([1, 1, 2, 3, 4, 4.0], index=idx)
    g = satellite_gaps(c, kp, storm_kp=5)
    assert g["hours"].tolist() == [1, 1, 2, 6]  # the 23 h gap (and its reset) is dropped
    assert g["reset"].tolist() == [0, 1, 1, 0]
    assert g["storm"].tolist() == [False, True, True, True]
    d = satellite_gaps(c, kp, storm_kp=5, decluster=True)
    assert d["reset"].sum() == 0  # both follow the dropped-gap reset within 24 h
    st = strata_table(g)
    assert st[["c1", "c2", "e1", "e2"]].iloc[0].tolist() == [2, 0, 9, 1]


def test_gaps_beyond_kp_coverage_are_dropped():
    kp = pd.Series(2.0, index=pd.date_range("2024-05-10", periods=4, freq="3h", tz="UTC"))
    idx = pd.to_datetime(["2024-05-10T01:00Z", "2024-05-10T02:00Z", "2024-05-10T20:00Z", "2024-05-10T21:00Z"])
    assert len(satellite_gaps(pd.Series([1, 1, 1, 1.0], index=idx), kp, storm_kp=5)) == 1


def test_uptime_to_counter_ignores_misordered_frames():
    idx = pd.date_range("2024-01-01", periods=6, freq="h", tz="UTC")
    #  steady, steady, late-stamped frame (uptime a little low), steady, RESET, steady
    up = pd.Series([3600, 7200, 10800 - 400, 14400, 600, 4200], index=idx, dtype=float)
    assert uptime_to_counter(up).tolist() == [0, 0, 0, 0, 1, 1]
    assert uptime_to_counter(up / 60, scale=60).tolist() == [0, 0, 0, 0, 1, 1]


def test_uptime_to_counter_ignores_glitches_and_clock_jumps():
    idx = pd.date_range("2024-01-01", periods=6, freq="h", tz="UTC")
    # third reading corrupt (near zero, but its neighbours are one unbroken run), last one real
    up = pd.Series([36000, 39600, 60, 46800, 50400, 1200], index=idx, dtype=float)
    assert uptime_to_counter(up).tolist() == [0, 0, 0, 0, 1]
    # clock jumps back 5 h but still reads more than the 1 h gap: not a reboot
    up = pd.Series([36000, 39600, 25200, 28800, 32400, 1200], index=idx, dtype=float)
    assert uptime_to_counter(up).tolist() == [0, 0, 0, 0, 0, 1]


def test_uptime_to_counter_can_skip_scheduled_reboots():
    idx = pd.to_datetime(["2024-01-01T23:00Z", "2024-01-02T01:00Z", "2024-01-02T09:00Z", "2024-01-02T11:00Z"])
    up = pd.Series([23 * 3600, 3600, 9 * 3600, 600], index=idx, dtype=float)  # 24 h timer, then a real reset
    assert uptime_to_counter(up).tolist() == [0, 1, 1, 2]
    assert uptime_to_counter(up, skip_run_h=(23.5, 25)).tolist() == [0, 0, 0, 1]


def test_clean_counter_drops_outliers():
    idx = pd.date_range("2024-01-01", periods=7, freq="h", tz="UTC")
    s = pd.Series([80, 80, 6527, 81, 81, np.nan, 82], index=idx)
    assert clean_counter(s, max_jump=50).tolist() == [80, 80, 81, 81, 82]


def test_analyze_and_cli(tmp_path):
    kp = pd.Series(2.0, index=pd.date_range("2024-05-01", periods=8 * 20, freq="3h", tz="UTC"))
    kp.iloc[40:56] = 7.0
    idx = pd.date_range("2024-05-01", periods=24 * 19, freq="h", tz="UTC")
    rng = np.random.default_rng(2)
    cfg, counters = [], {}
    for name in ("A", "B"):
        s = pd.Series(np.cumsum(rng.random(len(idx)) < 0.05).astype(float), index=idx)
        counters[name] = s
        hk = tmp_path / f"{name}.parquet"
        s.to_frame("boots").to_parquet(hk)
        cfg.append({"name": name, "hk": str(hk), "counter": "boots"})
    r = analyze(counters, kp, storm_kp=5)
    assert set(r["satellites"]) == {"A", "B"} and set(r["pooled_leave_one_out"]) == {"A", "B"}
    lo, hi = r["pooled"]["ci95"]
    assert lo < r["pooled"]["ratio"] < hi
    (tmp_path / "c.json").write_text(json.dumps(cfg))
    kpf = tmp_path / "kp.parquet"
    pd.DataFrame({"timestamp": kp.index, "kp": kp.to_numpy()}).to_parquet(kpf)
    main(["--config", str(tmp_path / "c.json"), "--kp", str(kpf), "--storm-kp", "5", "--json", str(tmp_path / "o.json")])
    out = json.loads((tmp_path / "o.json").read_text())
    assert out["results"][0]["pooled"]["ratio"] == pytest.approx(r["pooled"]["ratio"])
    assert [x["decluster"] for x in out["results"]] == [False, True]
