"""The memory of earlier troubles that keeps an eye on its own wrong messages (EXP-079), and Hubble's files."""

import zlib

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import hubble, status_alerts
from src.chronoscope.spacecraft import strict_memory as strict

DAY, START = strict.DAY, strict.START


def grid(days):
    t = np.arange(days * DAY) * 900.0
    return t, np.ones(len(t), bool)


def changes(at, signals):
    return np.array([[at, 1, 0, 2.0, s] for s in signals], float)


def test_few_signs_count_less_than_many():
    t, _ = grid(100)
    a = START + 10
    for signals, high in ((range(1), 0.85 * 0.6), (range(2), 0.85 * 0.6), (range(3), 0.6)):
        e = changes(a, signals)
        out = strict.signs(e, 900.0 * e[:, 0], np.full(len(e), 0.6), t)
        assert np.isclose(out[a], high) and np.count_nonzero(out) == 1


def test_signs_of_the_last_hour_are_taken_together_but_none_from_later():
    t, _ = grid(100)
    a = START + 10
    e = np.r_[changes(a, [0, 1]), changes(a + 3, [2]), changes(a + 8, [3])]
    out = strict.signs(e, 900.0 * e[:, 0], np.full(len(e), 0.6), t)
    assert np.allclose(out[[a, a + 3, a + 8]], [0.51, 0.6, 0.51])


def spikes(t, every, height):
    high = np.zeros(len(t))
    high[START + 5::every * DAY] = height
    return high


def test_the_level_rises_when_messages_are_wrong_and_falls_when_they_are_right():
    t, there = grid(600)
    high, none = spikes(t, 4, 0.62), np.zeros(0)
    wrong, levels = strict.strict(high, t, there, none, [], [])
    assert levels[0] == strict.FIRST and levels[-1] == 0.65 and not (wrong > t[START + 70 * DAY]).any()
    notes = [("", s, s + 3600.0) for s in t[high > 0]]
    right, levels = strict.strict(high, t, there, none, notes, [])
    assert levels[-1] == strict.LEVELS[0] and len(right) == np.count_nonzero(high)


def test_wrong_messages_of_the_other_parts_leave_less_for_the_memory():
    t, there = grid(600)
    high = spikes(t, 100, 0.62)  # 0.3 wrong messages a month
    assert strict.strict(high, t, there, np.zeros(0), [], [])[1][-1] < 0.62
    others = t[START + 40 * DAY::20 * DAY]  # 1.5 a month
    assert strict.strict(high, t, there, others, [], [])[1][-1] > 0.62


def test_only_the_past_sets_the_level():
    t, there = grid(600)
    high, notes = spikes(t, 9, 0.62), [("", 300 * 86400.0, 301 * 86400.0)]
    full, n = strict.strict(high, t, there, np.zeros(0), notes, [])[1], 400 * DAY
    part = strict.strict(high[:n], t[:n], there[:n], np.zeros(0), notes, [])[1]
    assert np.array_equal(part, full[:len(part)])


def test_hubbles_lists_are_in_order():
    for text in (hubble.TROUBLES, hubble.NEITHER):
        noted = status_alerts.jumps.noted(text)
        assert all(b > a for _, a, b in noted) and [a for _, a, _ in noted] == sorted(a for _, a, _ in noted)


def card(text):
    return text.ljust(80).encode()


def unit(*cards, data=b""):
    head = b"".join(card(c) for c in (*cards, "END"))
    return head.ljust(-(-len(head) // 2880) * 2880) + data.ljust(-(-len(data) // 2880) * 2880, b"\0")


def test_headers_skip_the_data_between_them():
    raw = unit("NAXIS   =                    0", "PSTPTIME= '2010.098:18:40:38'  / end") + unit(
        "BITPIX  =                   16", "NAXIS   =                    1", "NAXIS1  =                 1500", "EXTNAME = 'UDL     '", "LAMP    = 'on / off'", "T1      =                 21.5 / dgC", "COUNT   =                   -7",
        "OK      =                    T", data=b"END     " * 375) + unit("NAXIS   =                    0", "EXTNAME = 'SNAP1   '")
    first, second, third = hubble.headers(raw)
    assert hubble.when(first["PSTPTIME"]) == (97 * 86400 + 18 * 3600 + 40 * 60 + 38) and third["EXTNAME"] == "SNAP1"
    whole, real = hubble.split(second)
    assert whole == {"LAMP": zlib.crc32(b"on / off") & 0x3FFFFFFF, "COUNT": -7, "OK": 1} and real == {"T1": 21.5}


def test_single_exposures_and_pointing_files_are_taken_once():
    p = "hst/public/ib3p/"
    keys = [p + k for k in ("ib3p01010/ib3p01010_spt.fits", "ib3p01r9q/ib3p01r9q_spt.fits", "ib3p01r9q/ib3p01r9q_raw.fits", "ib3p01010/ib3p01010_jif.fits", "x/ib3p01010_jif.fits")]
    assert [k.rsplit("/", 1)[-1] for k in hubble.wanted(keys)] == ["ib3p01r9q_spt.fits", "ib3p01010_jif.fits"]


def test_two_programs_in_the_same_days_become_one_table(tmp_path):
    day = 200 * 86400.0
    for name, second, state in (("a", 0.0, 1), ("b", 1800.0, 2)):
        np.savez(tmp_path / f"{name}.npz", **{"t:I-UDL": np.array([day + second]), "wc:I-UDL": np.array(["S", name]), "w:I-UDL": np.array([[state, 5]]), "wn:I-UDL": np.ones((1, 2), bool), "rc:I-UDL": np.array(["V"]),
                                             "r:I-UDL": np.array([[state]], np.float32)})
    with np.load(tmp_path / "b.npz") as z:  # the second program has a signal without a value in these days
        b = dict(z)
    b |= {"wc:I-UDL": np.array(["S", "b", "never"]), "w:I-UDL": np.array([[2, 5, 0]]), "wn:I-UDL": np.array([[True, True, False]])}
    np.savez(tmp_path / "b.npz", **b)
    number = int(day // (hubble.DAYS * 86400))
    hubble._days((number, [(str(tmp_path / f"{n}.npz"), "I-UDL") for n in "ab"], tmp_path))
    with np.load(tmp_path / f"{number:05d}.npz") as z:
        assert z["lab"].tolist() == ["I-UDL/S", "I-UDL/a", "I-UDL/b"] and (z["b:I-UDL"] == [200 * 96, 200 * 96 + 2]).all()
        assert z["rows"].tolist() == [[0, 1, 19200, 19200], [0, 2, 19202, 19202], [1, 5, 19200, 19200], [2, 5, 19202, 19202]]
        assert z["v:I-UDL"][0].ravel().tolist() == [1, 2]
    assert pd.Timestamp(hubble.ZERO, unit="s") == pd.Timestamp("2010-01-01")
