"""The memory of EXP-078 on invented changes whose weights are known."""

import numpy as np

from src.chronoscope.spacecraft import integral, rxte
from src.chronoscope.spacecraft import returning_flags as back
from src.chronoscope.spacecraft import status_alerts as status

DAY, D = back.DAY, 86400.0


def rows(*days, signal=0, state=1, kind=0):
    return np.array([[d * DAY + 40, state, kind, 2.0, signal] for d in days], float)


def of(e, d):
    return next(w for (b, *_), w in zip(e, back.weights(e, 0.0, FOUND, [(300 * D, 301 * D)])[1]) if b // DAY == d)


FOUND = [("a", 100 * D, 101 * D), ("b", 200 * D, 201 * D)]


def test_a_change_seen_in_a_trouble_counts_when_it_comes_back():
    e = rows(100, 150, 200, 250)
    assert of(e, 100) == 0 and of(e, 150) == 1 / 2  # one trouble, no other day
    assert of(e, 250) == 2 / 4  # two troubles, day 150


def test_the_note_is_not_known_before_a_week_has_passed():
    e = rows(100, 105, 110)
    assert of(e, 105) == 0 and of(e, 110) == 1 / 3


def test_other_signals_states_and_kinds_are_not_mixed():
    assert back.weights(np.r_[rows(100), rows(150, signal=1), rows(151, state=2), rows(152, kind=1)], 0.0, FOUND, [])[1].max() == 0


def test_days_of_planned_work_count_neither_for_nor_against():
    assert of(rows(100, 300, 350), 350) == 1 / 2


def test_only_the_past_decides():
    e = rows(100, 150, 200, 250, 260, 270)
    full = back.weights(e, 0.0, FOUND, [])[1]
    for n in range(1, len(e)):
        assert np.array_equal(back.weights(e[:n], 0.0, FOUND, [])[1], full[:n])


def test_messages():
    t = np.arange(400 * DAY) * 900.0
    assert (back.returning(rows(100, 150), 0.0, t, FOUND, []) == [150 * D + 36000]).all()


def test_the_lists_are_in_order():
    for text in (integral.TROUBLES, integral.NEITHER):
        noted = status.jumps.noted(text)
        assert all(b > a for _, a, b in noted) and [a for _, a, _ in noted] == sorted(a for _, a, _ in noted)


def test_the_clock_and_the_windows(monkeypatch):
    s = 113795687 * 2 ** 20
    words = np.array([[(s >> k & 65535) - 32768 for k in (48, 32, 16, 0)]], ">i2")
    assert abs(integral.clock(words)[0] - (113795687 + integral.OFFSET - 64 + 56.6)) < 1
    p = "integral/data/scw/0300/"
    monkeypatch.setattr(rxte, "listing", lambda _: [p + k + "/" for k in ("030000010010.001", "030000010010.002", "030000010021.001", "030000020012.001", "rev.001")])
    assert integral.windows(300) == [p + "030000010010.002/", p + "030000020012.001/"]


def test_more_values_can_be_kept_when_several_days_are_read_at_once():
    x = (np.arange(1000) // 100)[:, None]
    assert rxte.runs(np.arange(1000), x)[0] is None and len(rxte.runs(np.arange(1000), x, 12)[0] or []) == 10
