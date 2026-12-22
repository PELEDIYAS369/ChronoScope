"""EXP-033: the short-fault score and the SMD tests, on made-up data."""

import numpy as np
import pytest

from src.chronoscope.spacecraft import short_faults as sf
from src.chronoscope.spacecraft import smd


def test_rarity():
    past = np.arange(1.0, 10.0)
    assert sf.rarity(5.0, past) == pytest.approx(-np.log10(6 / 10))
    assert sf.rarity(90.0, past) == pytest.approx(1 + 1)
    assert sf.rarity(-1.0, past) == 0 and sf.rarity(1.0, past[:0]) == 0


def test_score_finds_the_short_fault_and_ignores_what_follows():
    v = np.random.default_rng(0).normal(size=5000)
    quiet = sf.score(v, 4000, 4010)
    w = v.copy()
    w[4000:4010] += 30
    assert sf.score(w, 4000, 4010) > 2.5 > quiet
    w[4010:] += 1e6
    assert sf.score(w, 4000, 4010) == sf.score(w[:4010], 4000, 4010)
    assert sf.score(np.ones(5000), 4000, 4010) == 0


def test_score_at_the_edges_of_the_past():
    v = np.random.default_rng(0).normal(size=600)
    assert sf.score(v, 100, 400) == 0  # no earlier stretch as long
    assert np.isfinite(sf.score(v, 300, 310))


def test_read_faults():
    assert smd.read_faults("5-9:1,38\n20-30:2\n", 25) == [(5, 9, {0, 37}), (20, 24, {1})]


def test_top_share():
    tie = np.arange(4)
    assert smd.top_share(np.array([1.0, 9.0, 5.0, 0.0]), {1, 3}, tie) == (0.5, True)
    assert smd.top_share(np.zeros(4), {0}, tie[::-1]) == (0.0, False)  # equal scores follow the tie order


def test_machine_ci():
    rows = [{"machine": m, "R": 0.8, "B": 0.5} for m in "abc" for _ in range(3)]
    assert smd.machine_ci(rows, "R", "B", n=100) == pytest.approx([0.3, 0.3])


@pytest.fixture
def small(tmp_path, monkeypatch):
    """Two made-up machines, five days of history and three of test, with a fault on channels 2 and 3."""
    monkeypatch.setattr(smd, "MACHINES", ["machine-1-1", "machine-1-2"])
    rng = np.random.default_rng(1)
    for p in smd.PARTS:
        (tmp_path / p).mkdir()
    for m in smd.MACHINES:
        train, test = rng.normal(size=(7200, 4)), rng.normal(size=(4320, 4))
        test[2000:2012, 1:3] += 1e5
        np.savetxt(tmp_path / "train" / f"{m}.txt", train, delimiter=",")
        np.savetxt(tmp_path / "test" / f"{m}.txt", test, delimiter=",")
        (tmp_path / "interpretation_label" / f"{m}.txt").write_text("2000-2011:2,3\n")
    return tmp_path


def test_both_tests_end_to_end(small):
    rows = [r for m in smd.MACHINES for r in smd.rank_machine((str(small), m))]
    s = smd.summary(rows)
    assert s["faults"] == 2 and s["R"] == s["B"] == s["S"] == 1 and s["chance"] == 0.5
    rule, threshold = smd.alert_machine((str(small), "machine-1-1"))
    assert rule["tp"] == threshold["tp"] == rule["n"] == 1 and rule["fp"] == 0


def test_runs_once(tmp_path):
    out = tmp_path / "a.json"
    out.write_text("{}")
    with pytest.raises(SystemExit, match="run once"):
        smd.main(["rank", "--data", "x", "--json", str(out)])
