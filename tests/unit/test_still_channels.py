import zipfile

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import still_channels as sc
from src.chronoscope.spacecraft.early_answer import Channel
from src.chronoscope.spacecraft.short_faults import STILL, plant_score


def step(size, n=60, a=600):
    v = np.zeros(a + n)
    v[a + 10:] = size
    return v


def test_a_channel_that_never_moved_gets_the_same_score_in_every_unit():
    old = [plant_score(step(x), 600, 660, still=False) for x in (1e-3, 1e6)]
    new = [plant_score(step(x), 600, 660) for x in (1e-3, 1e6)]
    assert old[1] - old[0] == pytest.approx(9.0)
    assert new == [pytest.approx(np.log10(1 + 10) + STILL)] * 2
    assert plant_score(np.zeros(660), 600, 660) == 0.0  # still quiet


def test_a_channel_that_moved_before_keeps_its_score():
    v = np.random.default_rng(1).normal(size=700)
    v[640:] += 500
    assert plant_score(v, 640, 700) == plant_score(v, 640, 700, still=False) > np.log10(11) + STILL


def test_the_early_answer_uses_the_same_rule():
    known = np.zeros(660, bool)
    known[100:130] = True
    for v in (step(5.0), step(5.0) + np.random.default_rng(2).normal(size=660)):
        assert Channel(v, known).score(600, 60) == pytest.approx(plant_score(v, 600, 660, known))


def test_the_published_method_has_its_own_preparation():
    rng = np.random.default_rng(3)
    v = rng.normal(size=(420, 4))
    v[360:, :3] += 50
    v[:, 1] = 0
    v[360:, 1] = 1  # did not change before
    s = sc.baro(["pay_mem", "pay_error", "main_cpu", "web_cpu"], v * [1e6, 1, 1, 1], 360, 420)
    assert np.isinf(s[1]) and np.isinf(s[2]) and s[0] > s[3]
    assert s[0] == pytest.approx(sc.baro(["pay_cpu"], v[:, :1], 360, 420)[0])


def test_a_run_from_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "SETS", {"test": ["X"]})
    rng = np.random.default_rng(4)
    with zipfile.ZipFile(tmp_path / "X.zip", "w") as z:
        for k in range(3):
            d = pd.DataFrame(rng.normal(size=(420, 5)), columns=[f"{s}_latency-90" for s in ("pay", "web", "cart", "mail", "ship")])
            d.loc[380:, "pay_latency-90"] += 300
            d["web_mem"] = np.where(np.arange(420) < 390, 0.0, 1e9)  # never moved, large unit
            d.insert(0, "time", np.arange(420) + 1000)
            z.writestr(f"X/pay_f{k + 1}_1/1/simple_metrics.csv", d.to_csv(index=False))
            z.writestr(f"X/pay_f{k + 1}_1/1/inject_time.txt", "1360")
    out = sc.run(tmp_path, "test", workers=0)
    assert out["cases"] == 3 and set(out["by fault"]) == {"f1", "f2", "f3"}
    assert out["all"]["new"]["first"] == 1.0 and out["all"]["shipped"]["first"] == 0.0
    with pytest.raises(SystemExit):
        sc.main(["test", "--data", str(tmp_path), "--json", str(tmp_path / "X.zip")])
