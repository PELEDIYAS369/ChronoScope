import json
import zipfile

import numpy as np
import pytest

from src.chronoscope.spacecraft import missing_step as ms

HEAD = "event_seq;ts_plc;part_id;gemma;" + ";".join(ms.SIGNALS)


def machine(cycles, rng, stuck=None, wait=600):
    """A command (0) is answered by a sensor (1), which calls the next command (2) and its sensor (3)."""
    v = np.zeros((40, 5))
    for k in range(cycles):
        lengths = 20 + rng.integers(0, 4, 5)
        for step, state in enumerate(([1, 0, 0, 0], [1, 1, 0, 0], [0, 1, 1, 0], [0, 0, 1, 1], [0, 0, 0, 0])):
            if stuck is not None and k == cycles - 1 and state[stuck]:
                return np.concatenate([v, np.repeat(v[-1:], wait, 0)])
            v = np.concatenate([v, np.tile([*state, 0], (lengths[step], 1))])
    return v


def test_rules_know_what_follows_and_how_long_it_takes():
    v = machine(20, np.random.default_rng(1))
    r = ms.rules(v)
    assert 4 not in {c for pair in r for c, _ in pair}  # never moved
    assert r[(0, 1.0), (1, 1.0)].min() >= 20 and r[(0, 1.0), (1, 1.0)].max() <= 23
    assert len(r[(0, 1.0), (1, 1.0)]) == 20
    # the last cycle has no next command, so the call at its end is left out
    assert len(r[(3, 1.0), (0, 1.0)]) == 19


def test_the_sensor_that_did_not_come_is_near_the_top():
    rng = np.random.default_rng(2)
    learned = ms.rules(machine(20, rng))
    event = machine(3, rng, stuck=1)
    s, why = ms.broken(event, len(event) - 620, learned)
    assert 1 in np.argsort(-s)[:3] and s[4] == 0
    assert why[0]["call"] == (0, 1.0) and why[0]["answer"] == (1, 1.0) and why[0]["waited"] > 500
    s, why = ms.broken(machine(3, rng), 100, learned)
    assert max((w["waited"] / w["longest before"] for w in why), default=1) < 1.2  # a normal cycle


def test_recordings_that_end_early_do_not_break_a_rule():
    rng = np.random.default_rng(3)
    a = machine(8, rng)[:-60]  # ends in the middle of a cycle
    b = machine(8, rng)
    r = ms.rules(np.concatenate([a, b]), np.array([len(a), len(a) + len(b)]))
    assert ((0, 1.0), (1, 1.0)) in r and r[(0, 1.0), (1, 1.0)].max() <= 23


def test_names_in_the_notes():
    text = "- Part 3 (c1 - YB_p)  \r\n  - Part 8 (B2)  \n - Part 11 (V2 - YA_m)\n- Part 12 (B2) \r"
    assert ms.named(text) == {3: {"c1", "YB_p"}, 8: {"B_2"}, 11: {"YA_m"}, 12: {"B_2"}}


def station(cycles, faulty, rng):
    """CSV text of a run in the station's layout; in part ``faulty`` the sensor a1 does not come and the machine stops."""
    lines, t, seq = [HEAD], 0.0, 0
    def row(part, on, gemma=1):
        nonlocal seq
        seq += 1
        s, ms_ = divmod(int(t), 1000)
        stamp = f"28/05/2026 10:{s // 60:02d}:{s % 60:02d},{ms_:03d}"
        lines.append(";".join([str(seq), stamp, str(part), str(gemma), *("1" if x in on else "0" for x in ms.SIGNALS)]))
    row(0, {"a0"})
    for p in range(1, cycles + 1):
        for on in ({"a0", "B_1"}, {"a0", "B_1", "YA_p"}, {"YA_p", "B_1"}, {"a1"}, {"a1", "YA_m"}, {"YA_m"}, {"a0"}):
            t += float(rng.integers(500, 540))
            if p == faulty and "a1" in on:
                t += 8_000
                row(p, {"YA_p", "B_1"}, 7)
                break
            row(p, on)
    return "\ufeff" + "\r\n".join(lines) + "\r\n"


def test_the_station_from_end_to_end(tmp_path):
    rng = np.random.default_rng(4)
    with zipfile.ZipFile(tmp_path / "d.zip", "w") as z:
        z.writestr("D/pn_baseline__batch01/pn_baseline_batch01.csv", station(12, None, rng))
        z.writestr("D/pn_sensor_T1_batch02/pn_sensor_T1_batch02.csv", station(6, 4, rng))
        z.writestr("D/pn_sensor_T1_batch02/README.md", "  - Part 4 (a1)  \r\n")
    ms.main(["--data", str(tmp_path / "d.zip"), "--json", str(tmp_path / "o.json")])
    out = json.loads((tmp_path / "o.json").read_text())
    case, = out["cases"]
    assert case["part"] == 4 and case["machine stopped"] and case["seconds"] == pytest.approx(9.5, abs=0.3)
    # a1, YA_p and B_1 change at the same moment, so all three are late
    assert case["why"][0]["waited"] * ms.STEP_MS > 8_000 and case["why"][0]["answer"][0] in ("a1", "YA_p", "B_1")
    assert set(case["new"]) == {"first", "in3"} and case["shipped"]["in3"] < 1
    assert [q["part"] for q in out["normal parts"]] == [1, 2, 3, 6]  # 5 comes right after the fault
    with pytest.raises(SystemExit):
        ms.main(["--data", str(tmp_path / "d.zip"), "--json", str(tmp_path / "o.json")])


def test_a_repeated_fault_counts_once():
    def case(run, right, new, shipped):
        return {"run": run, "right": [right], **{m: {"first": 0.0, "in3": x} for m, x in zip(ms.METHODS, (new, shipped, 0.0, 0.0), strict=True)}}
    out = ms.summary([case("T6", "B_2", 0.0, 1.0)] * 11 + [case("T1", s, 1.0, 0.0) for s in ms.SIGNALS[:7]])
    assert out["parts"] == 18 and out["kinds of fault"] == 8
    assert out["all"]["new"]["in3"] == pytest.approx(7 / 8) and out["question 1"]["verdict"] == "PASS"
