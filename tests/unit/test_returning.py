import zlib

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import long_events as le
from src.chronoscope.spacecraft import returning as rt


def _stops(*times, part="gear", axis=None):
    return pd.DataFrame({"turbine": "P01", "at": pd.to_datetime(list(times)), "part": part, "axis": axis})


def test_problems_come_back_at_least_half_an_hour_apart_and_within_a_week():
    s = pd.concat([_stops("2020-05-01 00:00", "2020-05-01 00:10", "2020-05-01 00:40", "2020-05-07 00:00", "2020-06-01 00:00"),
                   _stops("2020-05-01 00:00", "2020-05-01 00:20", part="wind sensor"),  # too close to each other
                   _stops("2020-08-01", "2020-08-02", part="pitch", axis="2")])
    got = rt.problems(s)
    assert [(e["part"], [str(t)[5:16] for t in e["at"]]) for e in got] == [
        ("gear", ["05-01 00:00", "05-01 00:40", "05-07 00:00"]), ("pitch", ["08-01 00:00", "08-02 00:00"])]
    assert got[1]["sensors"] == sorted(le.AXIS["2"])


def test_rarity_is_the_share_of_ordinary_windows_that_reach_it():
    rng = np.random.default_rng(0)
    q, ok = rng.normal(size=(2000, 2)), rng.random(2000) > 0.2
    q[1501, 0], q[1700, 0] = 50, 50
    ok[1700:1703] = [False, True, True]  # the large value is in a sample that does not count
    ends = [1502, 1702]
    got = rt.rarities(q, ok, 1500, ends)
    past = [max(abs(q[k, 0]) for k in range(i - 2, i + 1) if ok[k]) for i in range(rt.WINDOW, 1500) if ok[i]]
    want = [-np.log10((sum(p >= max(abs(q[k, 0]) for k in range(e - 2, e + 1) if ok[k]) for p in past) + 1) / (len(past) + 1)) for e in ends]
    assert np.allclose(got[:, 0], want) and got[0, 0] > 3 > got[1, 0]
    ok[1600:1603] = False
    assert len(rt.rarities(q, ok, 1500, [1502, 1602])) == 1  # stood still before the second return


def _turbine(folder, at, seed=0):
    rng = np.random.default_rng(seed)
    t = pd.date_range("2020-01-01", periods=130 * 144, freq="10min", name="Date and time")
    load = 1000 + 600 * np.sin(np.arange(len(t)) / 50)
    d = pd.DataFrame({f"{c} (x)": 0.01 * load + rng.normal(size=len(t)) for c in le.RANKED[:12]}, t)
    d["Power (kW)"], d["Nacelle ambient temperature (°C)"] = load, rng.normal(10, 3, len(t))
    for u in at:  # a small disagreement at every return, and a large one of another sensor at the last
        d.loc[u - pd.Timedelta(minutes=20):u, "Gear oil temperature (x)" if "Gear oil temperature (x)" in d else "Wind speed (x)"] += 3.5
    d.loc[at[-1] - pd.Timedelta(minutes=20):at[-1], "Reactive power (x)"] += 9
    d.to_pickle(folder / "P01_2020.pkl")


def test_what_every_return_has_in_common_comes_before_what_only_one_had(tmp_path):
    at = [pd.Timestamp("2020-04-20") + k * pd.Timedelta(hours=11) for k in range(6)]
    _turbine(tmp_path, at)
    names, s = rt.scores(le.read(tmp_path, "P01", at[0], at[-1]), at)
    first = dict(zip(rt.SCORES, (names[i] for i in s.argmax(axis=1)), strict=True))
    assert first["every return"] == "Wind speed" and first["last return only"] == "Reactive power"
    rows = rt._run((str(tmp_path), {"turbine": "P01", "part": "wind sensor", "at": at, "sensors": ["Wind speed"]}, at))
    assert [r["healthy"] for r in rows] == [False, True, True, True]
    gaps = [np.diff(pd.to_datetime(r["at"])).tolist() for r in rows]
    assert gaps[0] == gaps[1] and all(pd.Timestamp(r["at"][-1]) < at[0] - le.QUIET for r in rows[1:])
    out = rt.summary(rows)
    assert out["scores"]["every return"]["right"] == 1 and out["verdict"] == "FAIL"


def test_a_trouble_that_shows_in_half_of_the_returns_counts_in_full():
    each = np.array([[4.0, 2.0], [0.1, 2.0], [4.0, 2.0], [0.1, 2.0], [0.1, 2.0]])
    assert np.allclose(rt.common(each), [4.0, 2.0]) and np.allclose(rt.common(each[:1]), each[0])


def test_lines_without_values_are_left_out_while_unpacking(monkeypatch):
    head = b"# about\n" + b"Date," + b",".join(b"c%d" % i for i in range(300)) + b"\n"
    full, empty = b"2024-01-01," + b",".join([b"1.5"] * 300) + b"\n", b"2024-01-01," + b",".join([b"NaN"] * 300) + b"\n"
    text = head + (full + empty * 40) * 30
    packed = zlib.compressobj(wbits=-15)
    body = packed.compress(text) + packed.flush()
    member = b"x" * 26 + (4).to_bytes(2, "little") + (2).to_bytes(2, "little") + b"name" + b"ex" + body
    monkeypatch.setattr(le, "_get", lambda url, a, b: (member[a:b + 1], len(member)))
    assert b"".join(le._lines("u", 0, len(body))) == head + full * 30
