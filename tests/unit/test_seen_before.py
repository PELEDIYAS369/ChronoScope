"""EXP-036: matching an event with similar past events, on made-up data."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import seen_before as sb

DAY = np.timedelta64(1, "D")


def _mission(n=40, classes=4, seed=0):
    """Events of each class light up their own two channels."""
    rng = np.random.default_rng(seed)
    k = rng.integers(0, classes, n)
    score = rng.uniform(0, 2, (n, 2 * classes))
    for c in (0, 1):
        score[np.arange(n), 2 * k + c] = rng.uniform(4, 8, n)
    start = np.datetime64("2000-01-01", "ns") + np.arange(n) * 10 * DAY
    return {"id": np.array([f"id_{i}" for i in range(n)]), "category": np.array(["Anomaly", "Rare Event"] * (n // 2)),
            "class": np.array([f"class_{c}" for c in k]), "start": start, "end": start + DAY, "split": start[n // 2],
            "score": score, "up": np.ones_like(score), "command": np.array([""] * n)}


def test_weights():
    s = np.array([np.nan, -np.inf, 1.0, 5.0])
    assert sb.weights(s, "plain").tolist() == [0, 0, 1, 5]
    assert sb.weights(s, "excess").tolist() == [0, 0, 0, 5]
    assert sb.weights(s, "flag").tolist() == [0, 0, 0, 1]


@pytest.mark.parametrize("measure", ("cosine", "shared"))
def test_similarity(measure):
    past = np.array([[2.0, 0, 1], [0, 3, 0], [-2, 0, -1], [0, 0, 0]])
    assert sb.similarity(past[0], past, measure) == pytest.approx([1, 0, 0, 0])
    assert not sb.similarity(past[3], past, measure).any()


@pytest.mark.parametrize("level", sb.GRID["level"])
def test_the_nearest_event_has_the_same_class(level):
    t = sb.suggest(_mission(), True, level, False, "cosine", 0.0, 0.0)
    a = t[t["answerable"]]
    assert len(t) == 20 and len(a) > 15 and (a["S"] == a["class"]).mean() > 0.9
    r = sb.result(t, 0.5)
    assert r["rules"] == [True, True] and r["pass"] and r["best_baseline"] in "FL"


def test_only_events_that_ended_before_count():
    d = _mission()
    t = sb.suggest(d, False, "excess", False, "cosine", 0.0, 0.0)
    assert t.iloc[0][["S", "similarity", "answerable"]].tolist() == ["", 0.0, False]
    d["end"][:] = d["start"] + 1000 * DAY
    t = sb.suggest(d, True, "excess", False, "cosine", 0.0, 0.0)
    assert not t["answerable"].any() and (t["S"] == "").all()


def test_unknown_classes_are_left_out():
    d = _mission()
    d["class"][:] = np.where(np.arange(40) % 3 == 0, "unknown", d["class"])
    assert "unknown" not in set(sb.suggest(d, True, "excess", False, "cosine", 0.0, 0.0)[["class", "S"]].to_numpy().ravel())


def test_develop_and_test_commands(tmp_path):
    for i in (1, 2):
        np.savez(tmp_path / f"m{i}.npz", **_mission(seed=i))
    sb.main(["develop", "--scores", str(tmp_path / "m1.npz"), str(tmp_path / "m2.npz"), "--json", str(tmp_path / "d.json")])
    got = json.loads((tmp_path / "d.json").read_text())
    assert len(got) == 48 and got[0]["mean"] >= got[-1]["mean"] and "cuts" in got[0]
    args = ["test", "--scores", str(tmp_path / "m1.npz"), "--json", str(tmp_path / "t.json")]
    sb.main(args)
    with pytest.raises(SystemExit):
        sb.main(args)


def test_mission_scores_find_the_channel_that_changed(tmp_path):
    rng, root = np.random.default_rng(3), tmp_path / "ESA-Mission9"
    (root / "channels").mkdir(parents=True)
    (root / "telecommands").mkdir()
    t = pd.date_range("2000-01-01", periods=288 * 120, freq="5min")
    split, at = pd.Timestamp("2000-03-15"), pd.Timestamp("2000-04-10 12:00")
    for i, c in enumerate(("channel_1", "channel_2")):
        x = pd.Series(rng.normal(0, 1, len(t)), index=t, name=c)
        if i:
            x.loc[at:at + pd.Timedelta("1h")] -= 30
        x.to_frame().to_pickle(root / "channels" / f"{c}.zip")
    pd.DataFrame({"telecommand_1": 1}, index=[at - pd.Timedelta("5min")]).to_pickle(root / "telecommands/telecommand_1.zip")
    pd.DataFrame({"ID": ["id_1"], "Channel": ["channel_2"], "StartTime": [str(at)],
                  "EndTime": [str(at + pd.Timedelta("1h"))]}).to_csv(root / "labels.csv", index=False)
    pd.DataFrame({"ID": ["id_1"], "Class": ["class_7"], "Category": ["Anomaly"]}).to_csv(root / "anomaly_types.csv", index=False)
    d = sb.mission_scores(str(root), split, processes=1)
    assert d["score"].shape == (1, 2) and d["score"][0, 1] > np.log10(1000) > d["score"][0, 0]
    assert (d["up"][0, 1], d["class"][0], d["command"][0]) == (-1, "class_7", "telecommand_1")
