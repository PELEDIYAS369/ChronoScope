"""EXP-049's reading of the EIRSAT-1 files, its rules and its scores, on invented files of the same shape."""

from __future__ import annotations

import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import eirsat as e


def telemetry(n: int, jump: int | None, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    d = pd.DataFrame({f"c{i}": rng.normal(0, 1, n).round(1) for i in range(6)})
    d["count"], d["bits"], d["same"] = np.arange(n), "1" * 64, 5
    if jump is not None:
        d.loc[jump:jump + 40, ["c0", "c1", "c2", "c3"]] += 60
    return d


@pytest.fixture
def dataset(tmp_path):
    p = tmp_path / "e.zip"
    with zipfile.ZipFile(p, "w") as z:
        for name in (e.STAGED, e.REAL):
            d = telemetry(6_000, 4_000, 1)
            d.insert(0, "OBT", 30 * np.arange(len(d)))
            d["Anomaly_1"] = np.nan
            d.loc[4_000:4_040, "Anomaly_1"] = 1
            z.writestr(e.ROOT + name, d.to_csv(index=False))
        for i, m in enumerate(("channel_15Dec", "channel_15_Jan", "channel_15feb", "channel_15_Mar")):
            d = telemetry(15_000, 5_000 if i == 3 else None, 10 + i)
            d.insert(0, "OBT", 60 * (np.arange(len(d)) + 15_000 * i))
            d["count"] += 15_000 * i
            z.writestr(f"{e.ROOT}Flight Data/CSVs for {m}/{m}.csv", d.to_csv())
    return p


def test_the_whole_run_on_invented_files(dataset, tmp_path):
    e.main(["test", "--zip", str(dataset), "--json", str(tmp_path / "t.json")])
    out = json.loads((tmp_path / "t.json").read_text())
    r = out["real faults"][e.CANDIDATE]
    assert out["ground channels"] == 7  # neither packed bits nor a channel that never changes
    assert (r["found"], r["faults"], r["other alarms"]) == (1, 1, 0) and 0 <= r["rows"][0]["minutes"] < 5
    q = out["flight"][e.CANDIDATE]
    assert q["alarms"]["counted"] == 1 and q["weeks"]["counted"] == pytest.approx((60_000 * 60 / 86_400 - 14) / 7, abs=0.01)
    assert out["verdict"] == "FAIL" and not out["marks"]["faults"]  # one fault is fewer than the four needed
    with pytest.raises(SystemExit):  # run once
        e.main(["test", "--zip", str(dataset), "--json", str(tmp_path / "t.json")])


def test_the_threshold_uses_only_the_past():
    v = np.random.default_rng(0).normal(5, 1, 3_000)
    v[2_000] = 30
    on = e.threshold(v)
    assert np.flatnonzero(on[1_000:]).tolist() == [1_000]
    assert on[1_500] == (abs(v[1_500] - v[:1_500].mean()) > e.K * v[:1_500].std())


def test_luck_and_pauses():
    assert e.luck([0.5, 0.5], 1) == pytest.approx(0.75) and e.luck([0.1] * 3, 0) == pytest.approx(1)
    clock = np.r_[np.arange(0, 20 * 86_400, 600), np.arange(50 * 86_400, 51 * 86_400, 600)].astype(float)
    assert e.quiet([], clock)["weeks"]["counted"] == pytest.approx(1, abs=0.02)  # 7 days received, the pause left out
