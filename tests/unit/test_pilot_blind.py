"""The two-step test on a team's own past anomalies: pilot blind, then pilot score."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import blind
from src.chronoscope.pilot.cli import main as pilot
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.ranking import rank
from src.chronoscope.pilot.store import Store

T0 = pd.Timestamp("2026-01-01")
FAULTS = {"wheel": ("2026-01-15 12:00", "channel_3"), "heater": ("2026-01-20 06:00", "channel_5"),
          "early": ("2026-01-01 06:00", "channel_1")}


@pytest.fixture(scope="module")
def store_dir(tmp_path_factory):
    idx = pd.date_range(T0, periods=288 * 25, freq="5min")
    rng = np.random.default_rng(0)
    data = {f"channel_{k}": pd.Series(rng.normal(size=len(idx)), index=idx) for k in range(1, 8)}
    for at, c in FAULTS.values():
        data[c].loc[pd.Timestamp(at):pd.Timestamp(at) + pd.Timedelta("20min")] += 40
    data["mode"] = pd.Series("ON", index=idx)
    root = tmp_path_factory.mktemp("blind") / "store"
    Store(root, create=True).append(data)
    return root


def _events(path, faults=FAULTS):
    path.write_text("id,start\n" + "".join(f"{i},{at}\n" for i, (at, _) in faults.items()), encoding="utf-8")
    return path


def _fill(out, channels):
    form = pd.read_csv(out / "form.csv", dtype=str, encoding="utf-8-sig")
    form["channels"] = [channels[i] for i in form["id"]]
    form.to_csv(out / "form.csv", index=False)


def test_the_two_steps_from_the_command_line(store_dir, tmp_path, capsys):
    out = tmp_path / "test"
    before = (store_dir / "meta.json").read_bytes()
    pilot(["blind", "--store", str(store_dir), "--events", str(_events(tmp_path / "e.csv")), "--out", str(out)])
    record = json.loads((out / "answers.json").read_text(encoding="utf-8"))
    said = capsys.readouterr().out
    assert record["seal"] in said and "not a blind test" not in said
    assert (store_dir / "meta.json").read_bytes() == before  # the list is used for this run only
    answers = {a["id"]: a for a in record["answers"]}
    assert answers["wheel"]["ranking"][0] == answers["wheel"]["z_score"][0] == "channel_3"
    assert answers["heater"]["ranking"][0] == "channel_5"
    assert "not enough normal history" in answers["early"]["error"]

    _fill(out, {i: c for i, (_, c) in FAULTS.items()})
    pilot(["score", "--answers", str(out / "answers.json")])
    said = capsys.readouterr().out
    assert "ChronoScope  2 of 3" in said and "1 could not be ranked" in said and "too small a sample" in said
    s = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert s["scored"] == 3 and s["luck"] == pytest.approx(2 * 3 / 8)  # 8 channels, 1 affected; the failed one adds 0
    assert "counts as a miss" in (out / "result.html").read_text(encoding="utf-8")

    with pytest.raises(PilotError, match="run once"):
        blind.answer(Store(store_dir), tmp_path / "e.csv", out)


def test_the_other_anomalies_do_not_count_as_normal(store_dir, tmp_path):
    # both faults on one channel: unless the first is left out, the second looks like something seen before
    faults = {"first": ("2026-01-15 12:00", ""), "second": ("2026-01-20 06:00", "")}
    rec = blind.answer(Store(store_dir), _events(tmp_path / "e.csv", faults), tmp_path / "o", log=lambda *_: None)
    listed = Store(store_dir)
    listed.meta["known_events"] = [[at, str(pd.Timestamp(at) + pd.Timedelta("30min"))] for at, _ in faults.values()]
    want = rank(listed, faults["second"][0])
    assert rec["answers"][1]["ranking"] == [x.channel for x in want.ranked]
    plain = {x.channel: x.score for x in rank(Store(store_dir), faults["second"][0]).ranked}
    assert {x.channel: x.score for x in want.ranked}["channel_3"] != plain["channel_3"]


def _record(n=12, hit=True, z_hit=True):
    names = [f"c{k}" for k in range(10)]
    good, bad = names, names[1:] + names[:1]
    r = {"format": blind.FORMAT, "name": "sat", "made": "2026-01-01", "software": "x", "rule": "top 3",
         "channels_named_in_the_list": False, "channels": list(names), "inputs": {},
         "answers": [{"id": str(i), "start": "t", "end": "t", "ranking": good if hit else bad,
                      "z_score": good if z_hit else bad, "unusual": 1, "not_ranked": []} for i in range(n)]}
    return r | {"seal": blind._seal(r)}


@pytest.mark.parametrize("hit,z_hit,luck,says", [
    (True, True, "Better than luck.", "could not be told apart"), (True, False, "Better than luck.", "more often than the z-score"),
    (False, True, "Not clearly better than luck.", "z-score found an affected channel more often")])
def test_the_result_says_which_was_better(hit, z_hit, luck, says):
    r = _record(hit=hit, z_hit=z_hit)
    s = blind.score(r, {a["id"]: ["c0"] for a in r["answers"]})
    assert luck in s["verdict"] and any(says in v for v in s["verdict"])


def test_unknown_channels_are_left_out_and_unranked_ones_are_misses():
    r = _record(3)
    r["channels"].append("dead")
    s = blind.score(r, {"0": ["c1", "c9"], "1": [], "2": ["dead"]})
    assert (s["scored"], s["left_out"], s["hits"], s["counted_as_misses"]) == (2, 1, 1, 1)
    assert s["per_anomaly"][0]["first_affected_rank"] == 2
    assert s["luck"] == pytest.approx(1 - 56 / 120)  # two affected of ten, then none that could be found
    nothing = blind.score(r, {"0": [], "1": [], "2": []})
    assert nothing["scored"] == 0 and "nothing to score" in blind.summary(nothing)[0]
    assert "nothing to score" in blind.page(nothing)


def test_a_list_that_names_channels_is_not_blind(tmp_path):
    (tmp_path / "e.csv").write_text("start;end;channels\n2026-01-15 12:00;2026-01-15T13:00:00+01:00;c1\n", encoding="utf-8")
    events, named = blind.read_events(tmp_path / "e.csv")
    assert named and events[0] == {"id": "1", "start": pd.Timestamp("2026-01-15 12:00"), "end": pd.Timestamp("2026-01-15 12:00")}
    r = _record(1) | {"channels_named_in_the_list": True}
    assert blind.score(r, {"0": ["c0"]})["verdict"][0].startswith("Not a blind test")


def test_changed_answers_are_refused(tmp_path):
    r = _record(2)
    path = tmp_path / "answers.json"
    path.write_text(json.dumps(r), encoding="utf-8")
    assert blind.read_answers(path) == r
    r["answers"][0]["ranking"].reverse()
    path.write_text(json.dumps(r), encoding="utf-8")
    with pytest.raises(PilotError, match="seal does not match"):
        blind.read_answers(path)


@pytest.mark.parametrize("line,want", [
    ("0,t,t,c1; c2", ["c1", "c2"]), ('0,t,t,"c1, c2"', ["c1", "c2"]), ("0,t,t,c1,c2", ["c1", "c2"]), ("0,t,t,", []),
    ('0,t,t,"volts, bus A"', ["volts, bus A"]), ('0,t,t,"volts, bus A; c1"', ["volts, bus A", "c1"])])
def test_ways_to_write_several_channels(tmp_path, line, want):
    r = _record(1)
    r["channels"].append("volts, bus A")
    (tmp_path / "f.csv").write_text(f"id,start,end,channels\n{line}\n", encoding="utf-8")
    assert blind.read_form(tmp_path / "f.csv", r) == {"0": want}


@pytest.mark.parametrize("text,says", [
    ("id,channels\n0,c1\n", "no line for anomaly 1"), ("id,channels\n0,c1\n0,c2\n", "there twice"),
    ("id,channels\n7,c1\n", "no anomaly '7'"), ("a,b\n0,c1\n", "needs the columns"),
    ("id,channels\n0,channel_c1\n1,c11\n", "did you mean 'c1'")])
def test_a_form_with_a_mistake_is_not_scored(tmp_path, text, says):
    (tmp_path / "f.csv").write_text(text, encoding="utf-8")
    with pytest.raises(PilotError, match=says):
        blind.read_form(tmp_path / "f.csv", _record(2))


@pytest.mark.parametrize("text,says", [
    ("time\n2026-01-01\n", "header line"), ("", "header line"), ("start,end\n2026-01-02,2026-01-01\n", "before the start"),
    ("id,start\na,2026-01-02\na,2026-01-03\n", "used twice"), ("id,start\na,soon\n", "cannot read the time"),
    ("id,start\na,\n", "a time is empty")])
def test_a_list_with_a_mistake_is_refused(tmp_path, text, says):
    (tmp_path / "e.csv").write_text(text, encoding="utf-8")
    with pytest.raises(PilotError, match=says):
        blind.read_events(tmp_path / "e.csv")
