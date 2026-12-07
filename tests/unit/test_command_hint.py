import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import command_hint as ch

T0 = pd.Timestamp("2020-01-01")
HOUR = pd.Timedelta(hours=1)


def _t(*hours):
    return np.array([T0 + h * HOUR for h in hours], dtype="datetime64[ns]")


def test_counts_closed_windows():
    assert ch.counts(_t(1, 2, 3), _t(1, 4), _t(3, 5)).tolist() == [3, 0]


def test_reference_stays_clear_of_events():
    busy = [(T0 + 10 * HOUR, T0 + 50 * HOUR), (T0 + 20 * HOUR, T0 + 21 * HOUR)]
    s = pd.DatetimeIndex(ch.reference_starts(T0, T0 + 100 * HOUR, HOUR, busy, n=500))
    assert len(s) == 500 and s.min() >= T0 and s.max() < T0 + 99 * HOUR
    assert not ((s + HOUR >= T0 + 8 * HOUR) & (s <= T0 + 52 * HOUR)).any()


def test_rare_commands_surprise_and_routine_ones_do_not():
    cmds = {"routine": _t(*range(0, 1000)), "rare": _t(500.5), "unseen": _t(2000.5)}
    ref = ch.reference_starts(T0, T0 + 1000 * HOUR, HOUR, [])
    s, name = ch.CommandHint(cmds, ref, HOUR).surprise(_t(100.5, 500, 2000, 3000))
    assert s[0] > 0.9 and s[1] < 0.01 and s[2] <= s[1] and s[3] == 1
    assert name == ["routine", "rare", "unseen", None]


def test_summary():
    rare = np.array([True] * 20 + [False] * 20)
    cls = np.array([f"c{i // 2}" for i in range(40)])
    good, base = ch.summary(rare.copy(), rare, cls), ch.summary(np.ones(40, dtype=bool), rare, cls)
    assert good["balanced_accuracy"] == 1 and good["ci95"] == [1, 1] and good["fisher_p"] < 1e-6
    assert base["balanced_accuracy"] == 0.5 and base["ci95"] == [0.5, 0.5]


def test_one_repeating_class_is_not_many_events():
    rare = np.array([True] * 100 + [False] * 4)
    linked = np.array([True] * 90 + [False] * 10 + [False, True, False, True])
    few = np.array(["a"] * 90 + ["b"] * 10 + list("wxyz"))
    many = np.array([str(i) for i in range(104)])
    lo = [ch.class_bootstrap(linked, rare, c)[0] for c in (few, many)]
    assert lo[0] < lo[1]
