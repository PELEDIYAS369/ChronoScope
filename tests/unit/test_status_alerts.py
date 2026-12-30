"""The status signals of EXP-077 on invented signals whose changes are known."""

from io import BytesIO

import numpy as np
import pytest

from src.chronoscope.spacecraft import rxte
from src.chronoscope.spacecraft import status_alerts as st

DAY = st.DAY


def as_runs(x):
    cut = np.r_[0, np.flatnonzero(np.diff(x)) + 1]
    return x[cut], cut, np.r_[cut[1:] - 1, len(x) - 1]


def test_a_state_never_seen_before_is_rare_and_only_the_past_counts():
    x = np.zeros(200 * DAY, int)
    x[150 * DAY + 10:150 * DAY + 20] = 7
    there = np.arange(len(x))
    e = st.changes(*as_runs(x), there)
    appears = e[(e[:, 1] == 7) & (e[:, 2] == 0)]
    assert appears[:, 0].tolist() == [150 * DAY + 10]
    assert np.isclose(appears[0, 3], np.log10(151))
    short = 151 * DAY
    assert np.array_equal(st.changes(*as_runs(x[:short]), there[:short]), e[e[:, 0] < short])


def test_routine_switching_stays_quiet():
    x = np.arange(200 * DAY) // 5 % 2
    e = st.changes(*as_runs(x), np.arange(len(x)))
    assert not len(e[e[:, 0] > 30 * DAY])


def test_a_signal_that_stops_switching_is_told_after_two_hours_of_readings():
    x = np.arange(200 * DAY) // 2 % 2
    x[120 * DAY:120 * DAY + 60] = 0
    e = st.changes(*as_runs(x), np.arange(len(x)))
    gone = e[(e[:, 2] == 1) & (e[:, 1] == 1)]
    assert len(gone) == 1 and 120 * DAY + st.MISSING - 2 <= gone[0, 0] <= 120 * DAY + st.MISSING


def test_a_counter_is_not_a_status_signal():
    x = np.arange(200 * DAY) // DAY
    e = st.changes(*as_runs(x), np.arange(len(x)))
    assert not len(e) or e[:, 0].max() < (st.STATES + 1) * DAY


def test_one_signal_counts_once_within_the_hour():
    e = np.array([[5, 1, 0, 2.0, 0], [6, 2, 0, 1.0, 0], [6, 1, 0, 1.5, 1]])
    s = st.within_an_hour(e, 0, 12)
    assert np.isclose(s[5], 2) and np.isclose(s[6], np.hypot(2, 1.5)) and s[10] == 0


def test_messages_of_several_parts_become_one():
    assert st.joined([np.array([0.0, 1e6]), np.array([3600.0]), np.zeros(0)]).tolist() == [0.0, 1e6]


def test_the_lists_are_in_order():
    for text in (rxte.TROUBLES, rxte.NEITHER):
        rows = st.jumps.noted(text)
        assert all(b > a for _, a, b in rows) and [a for _, a, _ in rows] == sorted(a for _, a, _ in rows)


def test_reader_and_runs():
    fits = pytest.importorskip("astropy.io.fits")  # the general reader, to compare with

    t = np.arange(0, 3600, 16.0) + 9e7
    mode, value = (np.arange(len(t)) // 100).astype(np.int16), np.linspace(0, 1, len(t)).astype(np.float32)
    h = fits.HDUList([fits.PrimaryHDU(), fits.BinTableHDU.from_columns([fits.Column("Time", "D", array=t), fits.Column("MODE", "I", array=mode), fits.Column("hvXE", "E", array=value)], name="XTE_HK")])
    b = BytesIO()
    h.writeto(b)
    e = next(rxte.tables(b.getvalue()))
    assert e.n == len(t) and np.array_equal(e.raw("MODE")[:, 0], mode) and np.array_equal(e.raw("hvXE")[:, 0], value)
    q = rxte._states(e, "FH5a", t)
    assert q and q[1] == ["FH5a/MODE"] and {r[0] for r in q[2][0]} == {0, 1, 2}
