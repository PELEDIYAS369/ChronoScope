import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import long_events as le

HEAD = "#\n" * 9 + "Timestamp start,Timestamp end,Duration,Status,Code,Message,Comment,Service contract category,IEC category\n"


def _row(at, message, category="Mechanical error (23)", status="Stop", iec="Forced outage"):
    return f"{at},-,00:10:00,{status},1,{message},,{category},{iec}\n"


def test_problems_from_the_stop_log(tmp_path):
    f = tmp_path / "Status_Penmanshiel_04_2020-01-01_-_2021-01-01_1.csv"
    f.write_text(HEAD + _row("2020-03-01 00:00:00", "Missing gear oil (high rpm)") + _row("2020-03-03 12:00:00", "Low gearbox oil pressure")
                 + _row("2020-03-10 00:00:00", "Missing gear oil (high rpm)")  # alone: a week later
                 + _row("2020-05-01 00:00:00", "Battery voltage axis 3", "Pitch errors (18)") + _row("2020-05-02 01:00:00", "Pitch error", "Pitch errors (18)")
                 + _row("2020-06-01 00:00:00", "Anemometer defect") + _row("2020-06-01 05:00:00", "Anemometer defect")  # within a day
                 + _row("2020-07-01 00:00:00", "Grid loss") + _row("2020-07-03 00:00:00", "Grid loss")  # names no part
                 + _row("2020-08-01 00:00:00", "Overload gear oil pump", status="Warning") + _row("2020-08-03 00:00:00", "Overload gear oil pump", iec="Scheduled Maintenance"))
    got = le.problems(le.stops([f]))
    assert [(e["turbine"], e["part"], e["stops"], str(e["start"]), str(e["end"])) for e in got] == [
        ("P04", "gear", 2, "2020-03-01 00:00:00", "2020-03-03 12:00:00"), ("P04", "pitch", 2, "2020-05-01 00:00:00", "2020-05-02 01:00:00")]
    assert got[0]["sensors"] == sorted(le.PARTS["gear"]) and got[1]["sensors"] == sorted(le.AXIS["3"])  # one axis is named


def _turbine(folder, days=120, seed=0):
    rng = np.random.default_rng(seed)
    at = pd.date_range("2020-01-01", periods=days * 144, freq="10min", name="Date and time")
    load = 1000 + 600 * np.sin(np.arange(len(at)) / 50)
    d = pd.DataFrame({f"{c} (x)": 0.01 * load + rng.normal(size=len(at)) for c in le.RANKED[:12] + ("Gear oil temperature",)}, at)
    d["Power (kW)"], d["Nacelle ambient temperature (°C)"] = load, rng.normal(10, 3, len(at))
    d.to_pickle(folder / "P01_2020.pkl")
    return d


def test_a_shift_over_days_comes_first_and_stops_do_not_count(tmp_path):
    d = _turbine(tmp_path)
    start, end = pd.Timestamp("2020-04-10"), pd.Timestamp("2020-04-14")
    d.loc[start:, "Gear oil temperature (x)"] += 3
    d.loc["2020-04-12":"2020-04-13", "Power (kW)"] = 0  # standing still: everything else drops, and must not be seen
    d.loc["2020-04-12":"2020-04-13", "Reactive power (x)"] = -500
    d = pd.concat([d, d * np.nan]).sort_index()  # the years 2023 and 2024 hold empty copies of every row
    d.to_pickle(tmp_path / "P01_2020.pkl")
    names, s = le.scores(le.read(tmp_path, "P01", start, end), start)
    assert "Power" not in names and s.shape == (len(le.SCORES), len(names))
    assert [names[i] for i in s[:3].argmax(axis=1)] == ["Gear oil temperature"] * 3
    assert s[:, names.index("Reactive power")].max() < s[0].max()


def test_given_the_others_is_a_ridge_regression_and_sees_sensors_that_disagree():
    rng = np.random.default_rng(1)
    n, a = 6000, 5000
    wind = rng.normal(size=n).cumsum() / 20
    v = np.c_[wind + rng.normal(0, 0.05, n), wind + rng.normal(0, 0.05, n), 3 * wind + rng.normal(0, 0.3, n), rng.normal(size=n)]
    v[a:, 1] += 0.3 * rng.choice([-1, 1], n - a)  # one sensor of a pair scatters; its average does not move
    ok = np.ones(n, bool)
    got = le.given_the_others(v, ok, a, n)
    assert got.argmax() == 1 and le.distance(v - v[:a].mean(0), ok, a, n)[1] < 3
    z = (v - v[:a].mean(0)) / v[:a].std(0)
    cov = np.cov(z[:a].T)
    for i in range(4):  # the same with four separate regressions
        o = [j for j in range(4) if j != i]
        left = z[:, i] - z[:, o] @ np.linalg.solve(cov[np.ix_(o, o)] + le.RIDGE * np.eye(3), cov[o, i])
        assert np.isclose(got[i], np.sqrt((left[a:] ** 2).mean()) / left[:a].std())


def test_years_with_other_units_become_one_column(tmp_path):
    d = _turbine(tmp_path)
    d.loc[:"2020-02-01"].to_pickle(tmp_path / "P01_2019.pkl")
    d.loc["2020-02-02":].rename(columns=lambda c: c.replace("(x)", "(y2)")).to_pickle(tmp_path / "P01_2020.pkl")
    x = le.read(tmp_path, "P01", pd.Timestamp("2020-04-10"), pd.Timestamp("2020-04-12"))
    assert x.columns.is_unique and bool(x.drop(index=x.loc["2020-02-01":"2020-02-02"].index).notna().all(axis=None))


def test_nothing_after_the_end_is_used_and_short_histories_are_left_out(tmp_path):
    d = _turbine(tmp_path)
    start, end = pd.Timestamp("2020-04-10"), pd.Timestamp("2020-04-12")
    first = le.scores(le.read(tmp_path, "P01", start, end), start)[1]
    d.loc[end + le.STEP:] = 1e6
    d.to_pickle(tmp_path / "P01_2020.pkl")
    assert np.array_equal(first, le.scores(le.read(tmp_path, "P01", start, end), start)[1])
    assert le.scores(le.read(tmp_path, "P01", pd.Timestamp("2020-02-01"), pd.Timestamp("2020-02-03")), pd.Timestamp("2020-02-01")) is None


def test_healthy_stretches_keep_away_from_stops(tmp_path):
    _turbine(tmp_path)
    e = {"turbine": "P01", "part": "gear", "start": pd.Timestamp("2020-04-20"), "end": pd.Timestamp("2020-04-22"), "stops": 2, "sensors": ["Gear oil temperature"]}
    busy = [pd.Timestamp("2020-03-20"), e["start"]]
    rows = le._run((str(tmp_path), e, busy))
    assert [r["healthy"] for r in rows] == [False, True, True, True]
    for r in rows[1:]:
        assert all(abs(pd.Timestamp(r[k]) - q) >= le.QUIET for q in busy for k in ("start", "end"))
    out = le.summary(rows)
    assert out["problems"] == 1 and out["healthy"] == 3 and set(out["scores"]) == set(le.SCORES)
    assert le.verdict(out, le.SCORES[0])["verdict"] == "FAIL"  # one problem can't beat chance
