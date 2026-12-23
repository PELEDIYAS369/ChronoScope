"""EXP-047: a channel with its load allowed for, and the test on a ship engine."""

import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import operating as op
from src.chronoscope.spacecraft import ship_engine as se


def _load(n, rng):
    return np.c_[np.repeat(rng.uniform(1, 3, n // 400 + 1), 400)[:n], np.repeat(rng.uniform(-1, 1, n // 700 + 1), 700)[:n]]


def test_the_load_is_taken_out():
    rng = np.random.default_rng(0)
    c = _load(8_000, rng)
    v = 5 + 2 * c[:, 0] ** 2 - c[:, 0] * c[:, 1] + rng.normal(0, 0.1, 8_000)
    q = op.left_over(v, c, 7_000)
    assert v.std() > 2 and q[7_000:].std() == pytest.approx(0.1, rel=0.1)


def test_a_constant_condition_is_harmless():
    v = np.random.default_rng(0).normal(size=3_000)
    q = op.left_over(v, np.ones((3_000, 2)), 2_000)
    assert np.allclose(q, v - v[:2_000].mean())


def test_a_slow_fault_under_a_changing_load():
    rng = np.random.default_rng(1)
    c = _load(30_000, rng)
    v = 10 * c[:, 0] + rng.normal(0, 0.1, 30_000)
    quiet = op.adjusted_score(v, c, 29_000, 29_900, 900)[1]
    v[29_000:29_900] += np.linspace(0, 0.5, 900)
    both, shift = op.adjusted_score(v, c, 29_000, 29_900, 900)
    assert shift > quiet + 0.5 and both >= shift > op.late_shift(v[:29_900], 29_000, 29_900, 900) + 0.5


def test_nothing_after_the_event_counts():
    rng = np.random.default_rng(2)
    c, v = _load(9_000, rng), rng.normal(size=9_000)
    w, d = v.copy(), c.copy()
    w[8_300:], d[8_300:] = 99, 99
    assert op.adjusted_score(v, c, 8_000, 8_300, 300) == op.adjusted_score(w, d, 8_000, 8_300, 300)


def test_past_stretches_to_avoid():
    v = np.random.default_rng(3).normal(size=5_000)
    v[4_000:] += 1
    v[1_000:1_050] += 500  # would be the largest shift of all
    avoid = np.zeros(5_000, bool)
    assert op.late_shift(v[:4_300], 4_000, 4_300, 300, avoid) < 1
    avoid[1_000:1_050] = True
    assert op.late_shift(v[:4_300], 4_000, 4_300, 300, avoid) > 1
    assert op.late_shift(v[:300], 200, 300, 300) == 0.0  # no past


def _zip(path):
    rng = np.random.default_rng(4)
    channels = [*se.CONDITION, *dict.fromkeys(c for p in se.PARTS.values() for c in p), *(f"x{i}" for i in range(20))]

    def make(n, load):
        df = pd.DataFrame(rng.normal(size=(n, len(channels))), columns=channels)
        for k, c in enumerate(se.CONDITION):
            df[c] = load + rng.normal(0, 0.01, n)
        return df + 0.0

    def text(df):
        head, *rows = df.to_csv(index=False).splitlines()
        return "\n".join([head, head, head, *rows])

    with zipfile.ZipFile(path, "w") as z:
        ref = make(12_000, np.repeat(rng.uniform(1, 5, 12), 1_000)).drop(columns="Turbine Back Pressure").assign(Time=range(12_000))
        z.writestr("M/Reference_Data.csv", text(ref))
        z.writestr("M/Injector_Nozzle/n.csv", "not read")
        for kind in se.PARTS:
            df = make(4_000, 3.0)
            df.loc[1_500:, se.PARTS[kind][0]] += np.minimum(np.arange(2_500) / 100, 8)
            if kind == "Pump_Cavitation":
                df["Compressor Filter Loss"] = np.nan
            df.insert(0, se.LABEL, (np.arange(4_000) >= 1_500).astype(int))
            z.writestr(f"M/{kind}/{kind}_60_Load.csv", text(df))


def test_the_engine_test_end_to_end(tmp_path, capsys):
    _zip(tmp_path / "m.zip")
    ref, runs = se.read(str(tmp_path / "m.zip"))
    assert len(runs) == 4 and "Turbine Back Pressure" not in ref
    v, cond, avoid, a = se.history(ref, runs, "Turbine_Degradation/Turbine_Degradation_60_Load", "Turbine Back Pressure")
    assert a == 3 * 1_500 + 1_500 and len(v) == len(cond) == 3 * 1_500 + 4_000 and avoid.sum() == 3 * se.ENVELOPE
    assert se.history(ref, runs, "Pump_Cavitation/Pump_Cavitation_60_Load", "Compressor Filter Loss") is None
    se.main(["--data", str(tmp_path / "m.zip"), "--json", str(tmp_path / "t.json")])
    d = json.loads((tmp_path / "t.json").read_text())
    assert d["runs"] == 4 and d["right"]["30 min"]["B"] == 4 and d["question 2"] == "FAIL"  # 9 runs are needed
    with pytest.raises(SystemExit):
        se.main(["--data", str(tmp_path / "m.zip"), "--json", str(tmp_path / "t.json")])


def test_chance():
    rows = [{"channels": 10, "of the part": 7}] * 2  # three draws always hit unless all three others come first
    assert se.chance(rows, 0) == pytest.approx(1) and se.chance(rows, 2) == pytest.approx((1 - 1 / 120) ** 2)
