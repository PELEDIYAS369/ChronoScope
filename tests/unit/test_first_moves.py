import json
import zipfile
import zlib

import numpy as np
import pytest

from src.chronoscope.spacecraft import first_moves as fm
from src.chronoscope.spacecraft.short_faults import plant_score


class NoSeek:
    """A file that cannot go back, so that zipfile writes the sizes after the data, as in the published archive."""

    def __init__(self, f):
        self.f = f

    def write(self, b):
        return self.f.write(b)

    def flush(self):
        self.f.flush()


def test_members_reads_an_archive_that_was_cut_off(tmp_path):
    want = {"a/one.json": b"1" * 200_000, "a/two.csv": bytes(range(256)) * 900, "b/three.json": b"end" * 50_000}
    for name, streamed in (("whole.zip", False), ("streamed.zip", True)):
        with open(tmp_path / name, "wb") as f, zipfile.ZipFile(NoSeek(f) if streamed else f, "w", zipfile.ZIP_DEFLATED) as z:
            for n, b in want.items():
                z.writestr(n, b)
        assert dict(fm.members(tmp_path / name)) == want
        raw = (tmp_path / name).read_bytes()
        at = raw.index(b"b/three.json") + 40
        (tmp_path / "cut.zip").write_bytes(raw[:at])
        assert list(dict(fm.members(tmp_path / "cut.zip"))) == ["a/one.json", "a/two.csv"]


def test_injection_logs_of_both_kinds():
    text = b"Service: emailservice\nType: mem\nID: 5\nStart_Unix: 100\nEnd_Unix: 700\nStart_UTC: 2026-03-13 09:54:39\n"
    assert fm.fault("x.txt", text) == {"start": 100, "end": 700, "service": "emailservice", "fault": "mem"}
    d = {"start_unix": 1.5, "end_unix": 9, "service": "carts", "fault_type": "loss", "rep": 1}
    assert fm.fault("x.json", json.dumps(d).encode()) == {"start": 1, "end": 9, "service": "carts", "fault": "loss"}


def test_the_table_joins_files_and_fills_gaps():
    a, b = ({"pay_cpu": [[k, float(k)] for k in r], "pay_latency_50": [[r[0], 1]], "web_cpu": [[r[-1], 7.0]], "x_cpu": []}
            for r in (range(5), range(6, 9)))
    b["pay_cpu"][1][1] = "NaN"
    channels, at, v = fm.table(iter([json.dumps(a).encode(), json.dumps(b).encode()]))
    assert channels == ["pay_cpu", "web_cpu"] and at.tolist() == [0, 1, 2, 3, 4, 6, 7, 8]
    assert v[:, 0].tolist() == [0, 1, 2, 3, 4, 6, 6, 8]  # the missing one keeps the value before
    assert v[:, 1].tolist() == [0, 0, 0, 0, 7, 7, 7, 7]


def test_events_leave_out_faults_that_overlap_and_the_time_after_a_fault():
    at = np.arange(200_000)
    f = [{"start": s, "end": e, "service": "a", "fault": k} for s, e, k in
         ((1_000, 1_600, "cpu"), (2_000, 2_500, "cpu"), (2_700, 3_000, "mem"), (5_000, 5_500, "failure"), (150_000, 150_600, "cpu"))]
    used, known = fm.events(f, at)
    assert [u["start"] for u in used] == [1_000, 2_000, 150_000]  # one starts right after another, one is not ranked
    assert [u["short"] for u in used] == [True, False, True] and [u["long"] for u in used] == [False, False, True]
    assert known[1_900] and not known[1_901] and known[5_500]


def test_the_long_score_equals_the_plain_one(tmp_path):
    rng = np.random.default_rng(1)
    v = np.c_[rng.normal(size=90_500), np.zeros(90_500), np.arange(90_500) % 7]
    v[90_010:, 1] = 5
    np.save(tmp_path / "ob.npy", v)
    np.save(tmp_path / "ob_at.npy", np.arange(len(v)))
    faults = [{"start": s, "end": s + 300, "service": "a", "fault": "cpu"} for s in (20_000, 90_000)]
    (tmp_path / "ob_info.json").write_text(json.dumps({"channels": ["a_cpu", "b_error", "c_mem"], "faults": faults}))
    _, known = fm.events(faults, np.arange(len(v)))
    for c in range(3):
        got = fm.channel((str(tmp_path), "ob", c))
        assert np.isnan(got[0, 1]).all()
        assert got[1, 1, 0] == pytest.approx(plant_score(v[:, c], 90_000, 90_120, known, still=0))
        assert got[1, 1, 1] == pytest.approx(plant_score(v[:, c], 90_000, 90_120, known))
        assert got[1, 0, 0] == pytest.approx(plant_score(v[89_100:, c], 900, 1_020, still=0))
    rows = fm.computers(tmp_path, ["ob"], workers=0)
    assert [r["past"] for r in rows] == ["short", "short", "long"]
    assert rows[-1]["shipped"] == 2 and rows[-1]["services"] == 3


def test_recordings_of_changes_become_one_row_a_second():
    raw = b"time_s,node,value,type\n0.0,ok,True,Binary\n0.0,mode,AUTO,String\n1.5,ok,False,Binary\n2.0,mode,MDI,String\n3.2,p,4.5,Analog\n"
    v = fm.each_second(fm.signals(raw), ["ok", "mode", "p", "alarm"], {}, {"p": 9.0})
    assert v[:, 0].tolist() == [1, 1, 0, 0] and v[:, 1].tolist() == [0, 0, 1, 1]
    assert v[:, 2].tolist() == [9, 9, 9, 9] and v[:, 3].tolist() == [0, 0, 0, 0]


def test_the_lathe_from_end_to_end(tmp_path):
    rng = np.random.default_rng(2)
    head = "time_s,node,value,type\n"
    def noise(n):
        return "".join(f"{t}.0,speed,{rng.normal():.3f},Analog\n" for t in range(n))
    with zipfile.ZipFile(tmp_path / "c.zip", "w") as z:
        z.writestr("expert_graph/all_nodes.csv", "id,label\n1,speed\n2,ok\n3,alarm\n4,flap\n5,idle\n")
        for k in range(3):
            z.writestr(f"real_op/dataset_real_op_{k}.csv", head + "0.0,ok,True,Binary\n" + noise(600)
                       + "".join(f"{t}.0,flap,{t // 9 % 2 == 0},Binary\n" for t in range(600)))
        z.writestr("dig_twin/exp_a/exp_1/exp_1_description.json", json.dumps({"manipulatedVars": ["ok"]}))
        z.writestr("dig_twin/exp_a/exp_1/run_1/causes.json", json.dumps({"cause_start_at": 100.5, "diagnosis_at": 150.2}))
        z.writestr("dig_twin/exp_a/exp_1/run_1/faultDataset_a_exp1_run_1.csv",
                   head + "0.0,ok,True,Binary\n" + noise(200) + "110.0,ok,False,Binary\n140.0,alarm,True,Binary\n")
    row, = fm.lathe(tmp_path / "c.zip")
    assert row["seconds"] == 50 and row["shipped"]["in3"] == 1.0
    assert 0.35 < row["shipped"]["first"] < 0.65  # the broken signal and its alarm look the same
    out = fm.summary([{"set": "ob", "service": s, "fault": "cpu", "past": p, "services": 10, "new": 1, "shipped": 5, "z": 1, "baro": 2}
                      for p in ("short", "long") for s in "abcd"], [row])
    assert [out[f"question {k}"]["verdict"] for k in (1, 2, 3)] == ["PASS"] * 3
    assert zlib.crc32(json.dumps(out).encode())  # can be written as JSON
