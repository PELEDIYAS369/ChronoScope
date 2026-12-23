import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import short_history as sh
from src.chronoscope.spacecraft.short_faults import plant_score, rarity


def system(seed=0, n=420, a=360):
    """Six services with an own unit each; "pay" gets slower at row ``a``."""
    rng = np.random.default_rng(seed)
    d = pd.DataFrame({"time": 1_000 + np.arange(n)})
    for k, s in enumerate(["cart", "pay", "pay-db", "mail", "web", "ship"]):
        d[f"{s}_mem"] = rng.normal(0, 1, n) * 1e6 * (k + 1)
        d[f"{s}_latency-90"] = rng.normal(0.01, 0.001, n)
        d[f"{s}_latency-50"] = 0.0
    d.loc[a:, "pay_latency-90"] += 0.02
    return d


def archive(path, folders, file="simple_metrics.csv"):
    with zipfile.ZipFile(path, "w") as z:
        for k, f in enumerate(folders):
            z.writestr(f"{f}/{file}", system(k).to_csv(index=False))
            z.writestr(f"{f}/metrics.csv", "not this one")
            z.writestr(f"{f}/inject_time.txt", "1360\n")


def test_the_repaired_score_does_not_depend_on_the_unit():
    v = np.r_[np.tile([0.0, 1.0, 2.0, 1.0], 90), np.full(60, 2.5)]
    old = [plant_score(v * u, 360, 420, by_range=False, still=False) for u in (1.0, 1e6)]
    new = [plant_score(v * u, 360, 420) for u in (1.0, 1e6)]
    assert old[1] - old[0] == pytest.approx(6.0)  # the defect
    assert new[0] == pytest.approx(new[1])


def test_the_repair_changes_nothing_where_the_envelope_was_left_by_more_than_the_range():
    past = np.array([1.0, 2.0, 5.0])
    assert rarity(10.0, past, 3.0) == rarity(10.0, past)
    assert rarity(10.0, past, 10.0) < rarity(10.0, past)
    assert rarity(4.0, past, 100.0) == rarity(4.0, past)  # reached before: no excess to count


def test_services_and_places():
    assert sh.service("carts-db_cpu") == "carts" and sh.service("front-end_error") == "front-end"
    c = ["a_x", "b_x", "a_y", "c_x"]
    s, tie = np.array([3.0, 2.0, 2.5, 1.0]), np.arange(4)
    assert [sh.place(c, s, x, tie) for x in ("a", "b", "c", "nowhere")] == [1, 2, 3, 4]


def test_the_table_drops_times_and_medians_and_splits_at_the_fault():
    channels, v, a = sh.table(system().to_csv(index=False).encode(), 1360)
    assert a == 360 and v.shape == (420, 12)
    assert not [c for c in channels if "time" in c or c.endswith("-50")]


def test_a_run_finds_the_slow_service_and_reports_the_system_of_the_practice_apart(tmp_path, monkeypatch):
    monkeypatch.setattr(sh, "SETS", {"practice": ["X"], "test": ["X", sh.SAME_SYSTEM]})
    archive(tmp_path / "X.zip", ["X/pay_delay/1", "X/pay_delay/2"])
    archive(tmp_path / f"{sh.SAME_SYSTEM}.zip", ["Y/cart_delay/1"])
    out = sh.run(tmp_path, "test", workers=0)
    assert (out["cases"], out["judged"], out["left out"]) == (3, 2, 0)
    assert out["judged cases"]["new"]["first"] == 1.0
    assert out["by set"][sh.SAME_SYSTEM]["new"]["first"] == 0.0  # the label there is wrong on purpose
    assert out["rows"][0]["history"] == 360 and out["rows"][0]["services"] == 5
    with pytest.raises(SystemExit):
        sh.main(["test", "--data", str(tmp_path), "--json", str(tmp_path / "X.zip")])


def test_too_little_history_is_left_out(tmp_path, monkeypatch):
    with zipfile.ZipFile(tmp_path / "X.zip", "w") as z:
        z.writestr("X/pay_delay/1/data.csv", system().to_csv(index=False))
        z.writestr("X/pay_delay/1/inject_time.txt", "1100")
    assert sh.one((str(tmp_path / "X.zip"), *sh.cases(tmp_path / "X.zip")[0]))["left out"]


def test_the_lead_counts_kinds_of_case_not_repeats():
    rows = [{"set": "X", "service": s, "fault": "cpu", "new": 1, "z": z} for s, z in (("a", 9), ("b", 1)) for _ in range(50)]
    mid, lo, hi = sh.lead(rows, "z")
    assert (mid, lo, hi) == (0.5, 0.0, 1.0)


def test_fetch_takes_only_the_metrics(tmp_path, monkeypatch):
    from src.chronoscope.spacecraft import long_events

    archive(tmp_path / "far.zip", ["X/pay_delay/1"])
    raw = (tmp_path / "far.zip").read_bytes()
    monkeypatch.setattr(long_events, "_get", lambda url, a, b: (raw[a:b + 1], len(raw)))
    (tmp_path / "here").mkdir()
    sh.fetch("X", tmp_path / "here")
    with zipfile.ZipFile(tmp_path / "here/X.zip") as z:
        assert sorted(z.namelist()) == ["X/pay_delay/1/inject_time.txt", "X/pay_delay/1/simple_metrics.csv"]
        assert z.read("X/pay_delay/1/inject_time.txt") == b"1360\n"
    assert json.dumps(sh.cases(tmp_path / "here/X.zip"))
