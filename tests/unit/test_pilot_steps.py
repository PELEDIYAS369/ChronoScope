import numpy as np
import pandas as pd

from src.chronoscope.pilot import steps
from src.chronoscope.pilot.hints import hints
from src.chronoscope.pilot.ranking import rank
from src.chronoscope.pilot.report import html, markdown
from src.chronoscope.pilot.steps import _span, late_steps
from src.chronoscope.pilot.store import Store

T0 = pd.Timestamp("2026-01-01")


def machine(n=400, stop=None, late=None, words=False, step=1):
    """A valve command, its end switch 5 to 7 s later, every minute; every ``step`` seconds a sample."""
    rng = np.random.default_rng(1)
    t = np.arange(0, n * 60, step)
    valve, switch = np.zeros(len(t)), np.zeros(len(t))
    for k in range(n):
        d = float(rng.integers(5, 8))
        if k == stop:
            valve[t >= k * 60] = 1
            break
        if k == late:
            d = 25.0
        valve[(t >= k * 60) & (t < k * 60 + 30)] = 1
        switch[(t >= k * 60 + d) & (t < k * 60 + 30 + d)] = 1
    at = T0 + pd.to_timedelta(t, unit="s")
    s = pd.Series(switch, at)
    return {"valve": pd.Series(valve, at), "switch": s.map({0.0: "OPEN", 1.0: "CLOSED"}) if words else s,
            "temperature": pd.Series(rng.normal(size=len(t)), at), "spare": pd.Series(0.0, at)}


def minute(k):
    return T0 + pd.Timedelta(minutes=k)


def test_a_step_that_does_not_come_is_named_with_the_reason():
    out = late_steps(machine(stop=390, words=True), minute(390), minute(393), [])
    assert out[0].startswith("Late step: switch should have turned to CLOSED after valve turned to 1.")
    assert "within 7 s" in out[0] and "had not come after 180 s" in out[0].replace("3 minutes", "180 s")
    assert 1 <= len(out) <= 3


def test_a_step_that_comes_late_says_how_long_it_took():
    out = late_steps(machine(late=390), minute(390), minute(391), [])
    assert any("switch should have turned to 1" in x and "this time it took 25 s" in x for x in out)


def test_silent_in_normal_operation_and_without_signals():
    m = machine()
    assert [late_steps(m, minute(k), minute(k + 3), []) for k in (100, 200, 390)] == [[], [], []]
    assert late_steps({"temperature": m["temperature"], "spare": m["spare"]}, minute(390), minute(393), []) == []
    assert late_steps({}, minute(390), minute(393), []) == []


def test_one_sample_more_is_not_a_late_step():
    m = machine(step=5)  # the answer takes one or two samples
    assert late_steps(m, minute(390), minute(393), []) == []


def test_known_events_are_not_learned_from():
    broken = machine(stop=390)
    for k in (100, 200, 300):  # the same trouble before, marked as known
        for c in ("valve", "switch"):
            broken[c].loc[minute(k):minute(k + 5)] = 1.0 if c == "valve" else 0.0
    known = [(minute(k), minute(k + 5)) for k in (100, 200, 300)]
    assert "within 7 s" in late_steps(broken, minute(390), minute(393), known)[0]
    # an event right after a known one: what began before it is no evidence
    after = late_steps(machine(), minute(201), minute(203), [(minute(200), minute(201) - pd.Timedelta(seconds=1))])
    assert after == []


def test_a_wait_that_was_overdue_long_before_is_another_trouble():
    m = machine(stop=350)
    assert late_steps(m, minute(350), minute(353), []) != []
    assert late_steps(m, minute(390), minute(393), []) == []


def test_waits_across_a_break_in_the_recording_say_nothing():
    whole = machine()
    m = {c: pd.concat([s.loc[:minute(200) + pd.Timedelta(seconds=2)], s.loc[minute(203) + pd.Timedelta(seconds=40):]]) for c, s in whole.items()}
    assert late_steps(m, minute(200), minute(205), []) == []
    # nor does the break spoil what is learned
    m = machine(stop=390)
    m = {c: pd.concat([s.loc[:minute(200) + pd.Timedelta(seconds=2)], s.loc[minute(203) + pd.Timedelta(seconds=40):]]) for c, s in m.items()}
    assert "within 7 s" in late_steps(m, minute(390), minute(393), [])[0]


def test_the_hint_reaches_every_answer(tmp_path):
    store = Store(tmp_path / "s", create=True)
    m = machine(n=8 * 1440, stop=8 * 1440 - 60, step=5)
    store.append(m)
    at = minute(8 * 1440 - 60)
    r = rank(store, at, at + pd.Timedelta(minutes=5))
    late = [h for h in hints(store, r) if h.startswith("Late step: switch should have turned to 1 after valve turned to 1.")]
    assert late and "had not come after" in late[0]
    for text in (markdown(store, r), html(store, r)):
        assert late[0] in text and "EXP-057" in text
    assert not rank(store, minute(5 * 1440), minute(5 * 1440 + 5)).steps
    assert not rank(store, at, at + pd.Timedelta(hours=3)).steps  # only for events of at most two hours


def test_more_changes_than_are_kept_do_not_break_a_rule(monkeypatch):
    m = machine()
    m["lamp"] = pd.Series((np.arange(len(m["valve"])) // 2 % 2).astype(float), m["valve"].index)  # changes all the time
    monkeypatch.setattr(steps, "MAX_CHANGES", 100)
    broken = machine(stop=390)
    broken["lamp"] = m["lamp"]
    assert any("switch should have turned to 1 after valve" in x for x in late_steps(broken, minute(390), minute(393), []))
    assert late_steps(m, minute(390), minute(393), []) == []


def test_spans_are_easy_to_read():
    assert [_span(x) for x in (0.005, 1.8, 90, 600, 86400)] == ["5 ms", "1.8 s", "90 s", "10 minutes", "24 hours"]
