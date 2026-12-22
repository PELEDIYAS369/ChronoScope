"""EXP-041's code, on made-up data."""

import gzip

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import plant_attacks as pa
from src.chronoscope.spacecraft.short_faults import plant_score


def _noise(n=6000, seed=1):
    return np.clip(np.random.default_rng(seed).normal(size=n), -2, 2)


def test_a_slow_swing_scores_by_how_far_the_channel_moved():
    v = _noise()
    slow = v.copy()
    slow[5000:5300] += np.linspace(0, 12, 300)  # no sudden jump
    assert plant_score(slow, 5000, 5300) > plant_score(v, 5000, 5300) + 1


def test_known_faults_do_not_count_as_the_past():
    v = _noise()
    v[2000:2100] += 30
    v[5000:5100] += 20
    known = np.zeros(len(v), bool)
    assert plant_score(v, 5000, 5100, known) < 1.8  # a larger jump is in the past; at most log10(51) and a little
    known[2000:2100] = True
    assert plant_score(v, 5000, 5100, known) > 2.3  # log10(50) and several times the largest jump before
    assert plant_score(v, 5000, 5100) == plant_score(v, 5000, 5100, np.zeros(len(v), bool))


def test_no_past_and_a_constant_channel_score_zero():
    assert plant_score(_noise(200), 50, 150) == 0.0
    assert plant_score(np.ones(1000), 900, 950) == 0.0


def test_only_the_past_and_the_fault_count():
    v = _noise()
    after = v.copy()
    after[5100:] = 99
    assert plant_score(v, 5000, 5100) == plant_score(after, 5000, 5100)


def test_every_timetable_line_names_known_loops_and_points():
    assert [len(pa.timetable(v)) for v in ("20.07", "21.03", "22.04")] == [38, 50, 58]
    for v in ("20.07", "21.03", "22.04"):
        for a in pa.timetable(v):
            assert a.points <= frozenset().union(*(pa.LOOPS[v][k] for k in a.loops)), a


def test_attacks_are_matched_with_the_nearest_labelled_run():
    t = pd.date_range("2020-01-01", periods=7200, freq="s")
    label = np.zeros(7200)
    label[[*range(600, 700), *range(3000, 3100)]] = 1
    table = [pa.Attack(t[0] + pd.Timedelta(minutes=m), ("P1-PC",), frozenset()) for m in (10, 48, 90)]
    got = pa.match(pa.runs(label), t, table)
    assert [a.rows for a in got] == [(600, 699), (3000, 3099)]  # nothing near minute 90


def _files(root, monkeypatch):
    """HAI-like files: three normal ones, then five test files with one attack each on P1-PC."""
    folder = root / "hai-21.03"
    folder.mkdir()
    cols = ["P1_PIT01", "P1_LIT01", "P1_FT03", "P9_X"]
    starts = [f"2020-08-0{k}" for k in (1, 2, 3)] + [f"2020-07-0{k}" for k in range(1, 6)]
    names = ["train1", "train2", "train3"] + [f"test{k}" for k in range(1, 6)]
    for i, (name, start) in enumerate(zip(names, starts)):
        t = pd.date_range(start, periods=3000, freq="s")
        df = pd.DataFrame({c: _noise(3000, 10 * i + j) for j, c in enumerate(cols)}, index=t)
        df["attack"] = 0
        if name.startswith("test"):
            df.iloc[1200:1300, 0] += 20
            df.iloc[1200:1300, 4] = 1
        with gzip.open(folder / f"{name}.csv.gz", "wt") as f:
            df.rename_axis("time").to_csv(f)
    table = "\n".join(f"{s} 00:20 P1-PC: P1_PIT01" for s in starts[3:])
    monkeypatch.setitem(pa.TIMETABLE, "21.03", table)


def test_normal_files_end_where_the_test_file_starts(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch)
    r = pa.recording(str(tmp_path), "21.03", "test2")
    assert r.name == "test2"
    assert len(r.values) == 12000 and r.times[9000] == pd.Timestamp("2020-07-02") and r.times.is_monotonic_increasing
    assert [a.rows for a in r.attacks] == [(10200, 10299)] and "attack" not in r.channels
    s = pa.simple_scores(r)
    s["S"] = s["B"]
    row = pa.judge(r, s, pa.LOOPS["21.03"], np.random.default_rng(1))[0]
    assert row["new"]["first"] and row["new"]["top3"][0] == "P1_PIT01" and row["chance"] == 1 / 4 and row["seconds"] == 100


def _rows(new, s, b):
    def one(x):
        return {"first": bool(x), "in3": bool(x), "point3": bool(x)}
    return [{"loops": ["P1-PC"], "chance": 0.1, "chance3": 0.3, "new": one(n), "S": one(p), "B": one(q)} for n, p, q in zip(new, s, b)]


def test_the_verdict_needs_all_three_rules():
    good = pa.summary(_rows([1] * 45 + [0] * 5, [1] * 25 + [0] * 25, [1] * 20 + [0] * 30))
    assert good["verdict"] == "PASS" and good["new_minus_S"][0] == pytest.approx(0.4)
    tie = pa.summary(_rows([1] * 45 + [0] * 5, [1] * 45 + [0] * 5, [0] * 50))
    assert tie["verdict"] == "FAIL" and not tie["pass"]["beats shipped"]
    low = pa.summary(_rows([1] * 34 + [0] * 16, [0] * 50, [0] * 50))
    assert low["verdict"] == "FAIL" and not low["pass"]["right often enough"]


def test_the_whole_run(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch)
    monkeypatch.setattr(pa, "shipped_scores", lambda r: pa.simple_scores(r)["B"])  # the real one needs days of history
    out = pa.run(str(tmp_path), "21.03", workers=0)
    assert out["chance_in3"] == pytest.approx(3 / 4)
    assert out["attacks"] == 5 and out["unmatched"] == 0 and out["new"]["first"] == 5
    assert [r["recording"] for r in out["rows"]] == ["test1", "test2", "test3", "test4", "test5"]


def test_exp_042_judges_the_first_three_and_asks_for_80_percent():
    rows = _rows([1] * 38 + [0] * 12, [0] * 50, [0] * 50)
    assert pa.summary(rows)["verdict"] == "PASS"  # 76% is enough for EXP-041
    for r in rows:
        r["new"]["first"] = False
    got = pa.summary(rows, "in3", 0.80)
    assert got["new_minus_S"][0] == pytest.approx(0.76) and got["pass"] == {
        "beats shipped": True, "beats z-score": True, "right often enough": False}


def test_it_runs_once(tmp_path):
    out = tmp_path / "t.json"
    out.write_text("{}")
    with pytest.raises(SystemExit):
        pa.main(["test", "--data", str(tmp_path), "--json", str(out)])
