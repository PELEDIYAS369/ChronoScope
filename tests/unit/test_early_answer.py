import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import early_answer as ea
from src.chronoscope.spacecraft.short_faults import plant_score


def test_the_timetable_is_the_manuals():
    got = ea.attacks()
    assert len(got) == 52 and sum(ea.INTERNAL in x.points for x in got) == 8
    assert sum(len(x.loops) == 2 for x in got) == 10
    assert [x.start for x in got if not set(x.loops) <= set(ea.LOOPS)] == [pd.Timestamp("2022-08-18 14:58")]


@pytest.mark.parametrize("seed", range(5))
def test_scores_are_plant_scores(seed):
    rng = np.random.default_rng(seed)
    v = np.cumsum(rng.normal(size=6_000)) if seed % 2 else rng.normal(size=6_000).round(1)
    known = np.zeros(6_000, bool)
    known[2_000:2_050] = True
    ch = ea.Channel(v, known)
    for i, n in ((3_000, 120), (4_321, 300), (5_950, 120), (100, 120), (5_000, 600)):
        assert ch.score(i, n) == pytest.approx(plant_score(v, i, min(i + n, 6_000), known), abs=1e-9)


def test_nothing_after_the_moment_counts():
    v = np.random.default_rng(0).normal(size=5_000)
    w = v.copy()
    w[4_120:] = 99
    a, b = (ea.Channel(x, np.zeros(5_000, bool)).score(4_000, 120) for x in (v, w))
    assert a == b


def test_ordinary_moments_keep_clear_of_attacks():
    lab = np.zeros(40_000, bool)
    lab[20_000:20_100] = True
    for i in ea.ordinary(lab, 5_000, np.random.default_rng(0), 30):
        assert not lab[i - ea.CLEAR:i + ea.CLEAR + ea.LAST].any()


def test_the_first_answer_comes_when_a_channel_stands_out():
    assert ea.first_answer({120: 1.0, 300: 3.3, 600: 9.0}) == 300
    assert ea.first_answer({120: 1.0, 300: 3.2, 600: 0.0}) == ea.LAST


def test_the_new_files_are_read_and_judged_end_to_end(tmp_path, monkeypatch):
    folder = tmp_path / "hai-23.05"
    folder.mkdir()
    rng, cols = np.random.default_rng(1), ["P1_PIT01", "P1_LIT01", "P2_SIT01", "x1", "x2"]
    for k, start in (("train1", "2022-08-04"), ("train2", "2022-08-05"), ("train3", "2022-08-06"), ("train4", "2022-08-07"),
                     ("test1", "2022-08-12 14:00")):
        n = 20_000
        t = pd.date_range(start, periods=n, freq="s").strftime("%Y-%m-%d %H:%M:%S")
        v, lab = rng.normal(size=(n, 5)), np.zeros(n, int)
        if k == "test1":
            lab[8_710:8_900] = 1  # 16:25:10
            v[8_710:8_900, 0] += 30
            pd.DataFrame({"timestamp": t, "label": lab}).to_csv(folder / f"label-{k}.csv", index=False)
        pd.DataFrame(v, columns=cols).assign(timestamp=t)[["timestamp", *cols]].to_csv(folder / f"hai-{k}.csv", index=False)
    monkeypatch.setattr(ea, "ORDINARY", 4)
    rows = ea._file((str(tmp_path), "23.05", "test1", 0))
    assert len(rows) == 5 and rows[0]["true"]["after"] == 120 and rows[0]["true"]["answer"]["top3"][0] == "P1_PIT01"
    out = ea.summary(rows)
    assert out["attacks"] == 1 and out["true"]["early right"] == 1 and out["ordinary"]["moments"] == 4
