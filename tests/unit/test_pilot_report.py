import re
from html import escape

import numpy as np
import pandas as pd

from src.chronoscope.pilot import report as rp
from src.chronoscope.pilot.ranking import ChannelResult, RankResult, rank
from src.chronoscope.pilot.store import Store

T0, AT = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-20 12:00")
NASTY = "<script>alert(1)</script>|x"


def _store(tmp_path):
    idx = pd.date_range(T0, periods=288 * 20, freq="5min")
    rng = np.random.default_rng(1)
    data = {f"c{k}": pd.Series(rng.normal(size=len(idx)), index=idx) for k in range(4)}
    data[NASTY] = pd.Series("OK", index=idx, dtype=object)
    data[NASTY].loc[AT:] = "<b>BAD</b>"
    data["old"] = data["c0"][:100]
    s = Store(tmp_path / "s", create=True)
    s.append(data)
    s.meta["units"] = {"c0": "V"}
    return s


def test_report_files(tmp_path):
    st = _store(tmp_path)
    r = rank(st, AT)
    md, page = rp.write_report(st, r, tmp_path / "out")
    text, h = md.read_text(encoding="utf-8"), page.read_text(encoding="utf-8")
    assert md.name == "anomaly_20260120T120000.md" and r.ranked[0].channel == NASTY
    for x in rp.LIMITS:
        assert x in text and escape(x) in h
    assert h.count("<svg") == rp.TOP and "- old: no data in the window" in text
    assert "51 of 55" in h and "5 of 6" in h and "does not find the cause" in h
    first = h[:h.index("</section>")]
    assert all(x in first for x in ("What happened", "1 of 5 channels behaved unusually", "Cause hint", rp.SHORT_LIMITS))
    assert first.count("<li>") == 3 and "<li><strong>" + escape(NASTY) in first
    # self-contained, and safe whatever the channel names are
    assert "<script" not in h and "<b>BAD" not in h and "http" not in h.replace("http-equiv", "") and "<script" not in text
    row = next(x for x in text.splitlines() if x.startswith("| 1 |"))
    assert len(re.findall(r"(?<!\\)\|", row)) == 6


def _result(score):
    c = ChannelResult("volt", "numeric", score, 1.0, AT, "ranged 1 to 2 in the window")
    return RankResult(AT, AT + pd.Timedelta("30min"), (AT - pd.Timedelta("2h"), AT), (T0, AT), [c])


def test_a_short_event_names_the_first_three_channels():
    r = _result(5.0)
    r.ranked = [ChannelResult(c, "numeric", 1.0, 1.0, AT, "ranged 1 to 2 in the window", short=s)
                for c, s in (("a", 6.0), ("b", 4.0), ("c", 3.5), ("d", 3.4), ("e", 0.5))]
    text = rp.explanation(r)
    assert text.startswith("Check a, b and c first. Between 2026-01-20 12:00 and 2026-01-20 12:30 UTC they behaved most unusually")
    assert "1 other channel also stood out" in text and "next to the cause" in text
    assert rp._rows(r)[0][2] == "6.00 (unusual)" and "at most 2 hours" in rp._context(r)[-1]
    for x in r.ranked:
        x.short = 1.0
    r.reference = (AT - pd.Timedelta(days=30), r.reference[1])  # 1,440 stretches of half an hour, 1,950 are needed for the level
    assert "does not mean that nothing happened" in rp.explanation(r) and "Check a, b, c first" in rp.explanation(r)
    r.reference = (AT - pd.Timedelta(days=50), r.reference[1])
    assert "Nothing stands out" in rp.explanation(r)


def test_the_report_says_when_weak_hints_are_in_the_scores():
    r = _result(2.0)
    assert not any("weaker hints" in x for x in rp._context(r))
    r.ranked[0].hints = 1.5
    assert r.ranked[0].shown == 3.5 and not r.ranked[0].flagged
    assert any("weaker hints" in x and "without a mark" in x for x in rp._context(r))


def test_explanation_says_when_nothing_stands_out():
    assert "Nothing stands out" in rp.explanation(_result(1.0))
    assert "volt behaved most unusually" in rp.explanation(_result(5.0))
    assert "symptom rather than the cause" in rp.explanation(_result(5.0))


def test_summary_when_nothing_stands_out():
    r = _result(1.0)
    assert "no channel stood out" in rp.summary(r) and rp.top3(r)[0][1].startswith("within its usual")
    assert rp.cause_hint([]).startswith("None.") and rp.cause_hint(["x", "Command-linked: y"]) == "Command-linked: y"


def test_plots_survive_odd_data():
    r = _result(5.0)
    idx = pd.date_range(AT - pd.Timedelta("20h"), periods=40000, freq="1s")
    flat = pd.Series(3.0, index=idx, name="x")
    spike = flat.copy()
    spike.iloc[12345] = 99.0
    words = pd.Series([str(i % 9) for i in range(len(idx))], index=idx, name="x")
    for s, kind in ((flat, "numeric"), (spike, "numeric"), (flat[:1], "numeric"), (words, "status")):
        svg = rp.svg_plot(s, kind, r)
        assert svg.startswith("<svg") and "nan" not in svg and len(svg) < 60000
    assert ">99<" in rp.svg_plot(spike, "numeric", r)
    assert "No samples" in rp.svg_plot(flat[:0], "numeric", r)
    x, y = rp._thin(np.arange(40000.0), spike.to_numpy())
    assert y.max() == 99 and len(x) <= 1300


def _long_result(first, others=10.0, n=15, whole=True):
    c = [ChannelResult(f"C{i}", "numeric", 4.0, 1.0, detail="averaged 9", whole=(first if i == 0 else others) if whole else None) for i in range(n)]
    return RankResult(AT, AT + pd.Timedelta("5h"), (AT - pd.Timedelta("2h"), AT), (T0, AT), c)


def test_the_report_says_how_far_to_trust_a_long_events_answer():
    assert rp.trust(_long_result(15.0)).startswith("Clear lead") and rp.trust(_long_result(14.9)).startswith("No clear lead")


def test_nothing_is_said_about_trust_where_it_was_not_tested():
    assert rp.trust(_long_result(15.0, n=14)) == ""  # few channels
    assert rp.trust(_long_result(15.0, whole=False)) == "" and rp.trust(_result(4.0)) == ""  # not a long event
    quiet = _long_result(15.0)
    for x in quiet.ranked:
        x.score = 1.0
    assert rp.trust(quiet) == ""  # nothing stands out


def test_the_trust_note_is_in_both_files_of_a_long_event(tmp_path):
    idx = pd.date_range(T0, periods=96 * 30, freq="15min")
    rng = np.random.default_rng(2)
    data = {f"Sensor {k:02d}": pd.Series(20 + rng.normal(size=len(idx)), index=idx) for k in range(1, 19)}
    data["Sensor 07"].loc[AT:] += 9 + 6 * rng.normal(size=len(data["Sensor 07"].loc[AT:]))
    s = Store(tmp_path / "s", create=True)
    s.append(data)
    r = rank(s, AT, AT + pd.Timedelta("6h"))
    md, page = rp.write_report(s, r, tmp_path / "out")
    assert r.ranked[0].channel == "Sensor 07" and r.clear_lead
    assert rp.TRUST[True] in md.read_text(encoding="utf-8") and rp.TRUST[True] in page.read_text(encoding="utf-8")
