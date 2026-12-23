import zipfile

import numpy as np
import pytest

from src.chronoscope.spacecraft import plant_troubles as pt

NOTE = """Feed: 4.2 kg/hr
anomalies:
  - class: ConfirmedAnomaly
    hasBeginning: '15:00:00'
    hasEnd: '15:20:00'
    PerturbationMode:
      label: Unstable level
      happenedAt:
        System:
          id: M103, A103
"""


def recording(n, start=12 * 3600, names=("T101", "M103", "A103", "P1", "P2", "P3"), bad=None, seed=0, dated=None):
    rng = np.random.default_rng(seed)
    v = rng.normal(size=(n, len(names)))
    if bad:
        v[bad[0]:bad[1], 1] += 30
    clock = [f"{(start + 30 * i) % 86400 // 3600:02d}:{(start + 30 * i) % 3600 // 60:02d}:{(start + 30 * i) % 60:02d}" for i in range(n)]
    lines = [",".join(["Time", "Label (common/all)", *names, "AV1", ""])]
    lines += [",".join([(f"{dated} " if dated else "") + c, "1", *(f"{x:.4f}" for x in row), "TRUE", ""]) for c, row in zip(clock, v, strict=True)]
    return "\n".join(lines).encode()


def test_a_table_leaves_labels_out_and_reads_states():
    t = pt.table(recording(5, dated="6/4/2023"))
    assert t["names"] == ["T101", "M103", "A103", "P1", "P2", "P3", "AV1"] and t["v"].shape == (5, 7)
    assert (t["v"][:, -1] == 1).all() and t["began"].month == 4 and t["began"].day == 6
    assert pt.table(recording(5))["began"] is None


def test_missing_values_keep_the_last_one_known():
    raw = b"Time,T1,T2\n10:00:00,1,\n10:00:30,,2\n10:01:00,3,\n"
    v = pt.table(raw)["v"]
    assert v[:, 0].tolist() == [1, 1, 3] and np.isnan(v[0, 1]) and v[1:, 1].tolist() == [2, 2]


def test_notes_name_every_place():
    n = pt.notes(NOTE)
    assert n == [{"begin": 54000, "end": 55200, "right": {"M103", "A103"}, "kind": "Unstable level"}]
    assert pt.notes("Feed: 1\n") == [] and pt.notes(NOTE.replace("M103, A103", "PD101"))[0]["right"] == {"PDIC101"}


def trouble(begin, end, *right):
    return {"begin": begin * 3600, "end": int(end * 3600), "right": set(right), "kind": "x"}


def test_a_time_that_comes_twice_follows_the_order_of_the_notes():
    time = (12 * 3600 + 30 * np.arange(26 * 120)) % 86400  # 12:00 to 14:00 the day after
    p = pt.placed(time, [trouble(11, 11.5, "A"), trouble(13, 13.5, "B")])
    assert [(x["a"], x["b"]) for x in p] == [(23 * 120, 23 * 120 + 61), (25 * 120, 25 * 120 + 61)]
    assert pt.placed(time, [trouble(13, 13.5, "B")])[0]["a"] == 120


def test_what_is_left_out_and_what_is_put_together():
    time = 12 * 3600 + 30 * np.arange(600)
    p = pt.placed(time, [trouble(13, 14, "A"), trouble(13, 14, "B"), trouble(13, 16, "C"), trouble(12, 12.5, "D"), trouble(20, 21, "E")])
    assert p[0]["right"] == {"A", "B"} and "why not" not in p[0]
    assert [x["why not"] for x in p[1:]] == ["longer than 2 hours", "less than 10 minutes after the start", "its begin is not in the recording"]


@pytest.fixture
def plant(tmp_path):
    base = "Data/ScenarioB_x/operating_point_00"
    with zipfile.ZipFile(tmp_path / "d.zip", "w") as z:
        z.writestr(base + "1/train_normal_experiment_001.csv", recording(900, seed=1))
        z.writestr(base + "1/train_normal_experiment_001.yaml", "Feed: 1\n")
        z.writestr(base + "2/test_anormal_experiment_001.csv", recording(500, bad=(360, 401), seed=2))
        z.writestr(base + "2/test_anormal_experiment_001.yaml", NOTE)
        z.writestr(base + "2/test_anormal_experiment_001_Column1_ConcentrationWater.csv", "a,b\n1,2\n")
    return tmp_path / "d.zip"


def test_the_named_place_is_found(plant):
    out = pt.run(plant)
    assert out["troubles"] == 1 and out["left out"] == [] and out["cases"][0]["a"] == 360 and out["cases"][0]["b"] == 401
    assert all(out["all"][m]["in3"] == 1 for m in pt.METHODS) and out["question 1"]["verdict"] == "PASS"
    assert out["question 2"]["verdict"] == "FAIL"  # level with the others is not better
    assert out["own past only"]["own past"]["shipped"] == 1 and out["own past only"]["troubles"] == 1
    assert out["cases"][0]["chance"] == pytest.approx(1 - 5 / 7 * 4 / 6 * 3 / 5)


def test_calm_moments_open_no_recording_with_trouble(plant, monkeypatch):
    read = zipfile.ZipFile.read
    monkeypatch.setattr(zipfile.ZipFile, "read", lambda z, n, *a: pytest.fail(n) if "anormal" in n and n.endswith("csv") else read(z, n, *a))
    out = pt.run(plant, calm_only=True)
    assert out["calm moments"] == pt.CALM and 0 <= out["shipped"]["in3"] <= 1


def test_the_same_place_in_one_recording_counts_once():
    def case(run, right, x):
        return {"run": run, "right": [right], "kind": "k", "chance": 0.1, **{m: {"first": x, "in3": x} for m in pt.METHODS}}
    out = pt.summary([case("1", "A", 1.0), case("1", "A", 0.0), case("2", "A", 1.0)])
    assert out["places"] == 2 and out["all"]["shipped"]["in3"] == 0.75 and out["every trouble"]["shipped"]["in3"] == pytest.approx(2 / 3)


def test_the_test_is_run_once(plant, tmp_path):
    (tmp_path / "o.json").write_text("{}")
    with pytest.raises(SystemExit):
        pt.main(["--data", str(plant), "--json", str(tmp_path / "o.json")])
