"""EXP-040's fingerprints and comparison, on made-up wells."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import oil_wells as o


def _recording(root, kind, well, up, down, normal=1200, bad=600, extra=()):
    n, rng = normal + bad, np.random.default_rng(well)
    x = pd.DataFrame({c: 100 + rng.normal(size=n) for c in (up, down, *extra)})
    x.loc[normal:, up] += 50
    x.loc[normal:, down] -= 50
    x["class"] = pd.array([0] * normal + [100 + kind] * (bad // 2) + [kind] * (bad - bad // 2), dtype="Int64")
    x["state"] = 0
    (root / str(kind)).mkdir(exist_ok=True)
    x.to_parquet(root / str(kind) / f"WELL-{well:05d}_20200101000000.parquet")


def test_the_same_kind_is_found_at_another_well(tmp_path):
    for well in (2, 5, 1):
        _recording(tmp_path, 7, well, "P-PDG", "T-TPT", extra=("QGL",))
        _recording(tmp_path, 2, well + 7, "T-TPT", "P-PDG", extra=("QGL",))
    result, rows = o.run(tmp_path, "practice", processes=1)
    assert {r["well"] for r in rows} == {2, 5, 9, 12} and all(r["nearest kind"] == r["kind"] and r["likeness"] > 0.8 for r in rows)
    assert result["right"]["nearest kind"] == 1 and result["close"] == [4, 4] and result["pass"]["close matches"]
    assert {r["well"] for r in o.run(tmp_path, "test", processes=1)[1]} == {1, 8}


def test_scores_have_a_direction_and_leave_the_normal_part_alone(tmp_path):
    _recording(tmp_path, 7, 2, "P-PDG", "T-TPT", extra=("QGL",))
    f = o.fault(tmp_path / "7" / "WELL-00002_20200101000000.parquet")
    assert f["minutes"] == 10 and f["scores"]["P-PDG"] > 2 and f["scores"]["T-TPT"] < -2 and abs(f["scores"]["QGL"]) < 1


@pytest.mark.parametrize("normal, bad", [(540, 600), (1200, 120)])
def test_a_recording_without_enough_normal_or_fault_does_not_count(tmp_path, normal, bad):
    _recording(tmp_path, 7, 2, "P-PDG", "T-TPT", normal=normal, bad=bad)
    assert o.fault(tmp_path / "7" / "WELL-00002_20200101000000.parquet") is None


def test_the_own_well_is_never_the_answer():
    f = [{"file": str(i), "kind": k, "well": w, "minutes": 10, "channels": ["a"], "scores": {"a": s}}
         for i, (k, w, s) in enumerate([(1, 1, 3.0), (1, 1, 3.0), (2, 2, -3.0)])]
    rows = o.compare(f, lambda well: True)
    assert [r["nearest kind"] for r in rows] == [2, 2, 1] and not any(r["answerable"] for r in rows)


def test_a_well_with_many_faults_of_one_kind_counts_once():
    row = {"answerable": True, "most common": 1, "same channels": 1, "same length": 1}
    rows = [{**row, "well": 1, "kind": 1, "nearest kind": 1}] * 9 + [{**row, "well": 2, "kind": 2, "nearest kind": 1}]
    assert o.table(rows)["nearest kind"].mean() == 0.5
