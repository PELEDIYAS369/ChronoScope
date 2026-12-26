"""EXP-068: the label of an answer, and the harness around the readings and marks of the two rivers."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import sure_answers as s

AT = pd.date_range("2015-01-01", periods=45 * 96, freq="15min")


def others(first_place):
    """Simple methods that put channel 0 in this place (0 is the front)."""
    x = np.arange(6, 0, -1.0)
    x[0] = 6.5 - first_place
    return {"z of the mean": x, "largest z": np.arange(6.0), "BARO": np.arange(6.0)}


def test_sure_needs_a_clear_lead_and_a_second_opinion():
    shown = np.array([10.0, 6, 5.5, 5, 1, 0])
    assert s.label(shown, others(0), short=False) == "sure"
    assert s.label(shown, others(5), short=False) == "likely"
    assert s.label(np.array([8.0, 6, 5.5, 5, 1, 0]), others(0), short=False) == "likely"
    assert s.label(np.array([7.0, 6, 5.5, 5, 1, 0]), others(0), short=False) == "not sure"


def test_a_small_score_in_a_short_event_is_never_sure():
    shown = np.array([1.9, 0.4, 0.3, 0.2, 0.1, 0])
    assert s.label(shown, others(0), short=True) == "not sure"
    assert s.label(shown + [1, 0, 0, 0, 0, 0], others(0), short=True) == "sure"


def test_the_lead_does_not_grow_without_limit_and_needs_four_channels():
    assert s.lead(np.array([3.0, 1, 1, 0])) == 3.0 / s.NOTHING
    assert s.lead(np.array([9.0, 1, 1])) == 0.0


def test_only_the_trouble_of_one_sensor_alone_is_used():
    names = ["A/x", "A/y", "B/x"]
    wrong = np.zeros((3000, 3), dtype=bool)
    wrong[500:520, 0] = wrong[530:560, 0] = True  # joined
    wrong[1000:1020, 0] = wrong[1050:1070, 1] = True  # two sensors of a station within a day
    wrong[2000:2020, 0] = wrong[2000:2020, 2] = True  # two stations
    wrong[2500:2502, 2] = True  # too short
    found = s.troubles(names, wrong, wrong)
    assert [(j["a"], j["b"], names[j["c"]]) for j in found] == [(500, 560, "A/x"), (2000, 2020, "A/x"), (2000, 2020, "B/x")]
    assert not [j for j in s.troubles(names, np.zeros_like(wrong), wrong)]  # maintenance alone is no trouble


@pytest.fixture
def root(tmp_path):
    rng = np.random.default_rng(3)
    common = np.cumsum(rng.normal(0, 0.05, len(AT)))
    for site in ("RB_1", "RB_2", "PR_1", "PR_2"):
        raw, qc = tmp_path / "raw" / site, tmp_path / "qc" / site
        raw.mkdir(parents=True)
        qc.mkdir(parents=True)
        d = pd.DataFrame({"LocalDateTime": AT, "UTCOffset": -7, "DateTimeUTC": AT})
        for k in range(8):
            v, q = 25 + common + rng.normal(0, 0.1, len(AT)), np.full(len(AT), "", dtype=object)
            if site.endswith("1") and k == 2:
                v[40 * 96:41 * 96] += np.where(np.arange(96) % 2, 30, -30)
                q[40 * 96:41 * 96] = "SM"
            d[f"S{k}"] = v
            head = "# Qualifier Codes\n# SM: Sensor Malfunction\n#\n"
            body = pd.DataFrame({"LocalDateTime": AT, "UTCOffset": -7, "DateTimeUTC": AT, f"S{k}": -9999, "CensorCode": "nc", "QualifierCode": q})
            (qc / f"{site}_S{k}_QC_1.csv").write_text(head + body.to_csv(index=False), encoding="utf-8")
        (qc / "QC1_complete.csv").write_text("another,layout\n1,2\n", encoding="utf-8")
        (raw / f"{site}_2015.csv").write_text('"# Column: S1"\n' + d.to_csv(index=False), encoding="utf-8")
    return tmp_path


def test_from_the_files_to_the_verdict(root, capsys):
    seen = s.count(root)
    assert [seen[n]["usable"] for n in s.NETWORKS.values()] == [1, 1] and seen["Provo River"]["sensors"] == 16
    out = root / "out.json"
    s.main(["--root", str(root), "--json", str(out)])
    rows = json.loads(out.read_text(encoding="utf-8"))
    assert [r["named"] for r in rows] == ["RB_1/S2", "PR_1/S2"]
    assert all(r["rank"]["in3"] == 1 and r["label"] == "sure" and r["channels"] == 16 for r in rows)
    assert all(r["calm"]["label"] in s.LABELS for r in rows)
    shown = json.loads(capsys.readouterr().out)
    assert shown["labels"]["sure"]["in3"] == 1 and shown["question 1"]["verdict"] == "FAIL"  # two answers are too few
    with pytest.raises(SystemExit):
        s.main(["--root", str(root), "--json", str(out)])
