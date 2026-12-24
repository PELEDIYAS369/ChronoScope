"""channels.operating: a team names what the machine was asked to do, and rankings allow for it (EXP-047)."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.ranking import rank
from src.chronoscope.pilot.report import explanation, html, markdown, summary
from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft.operating import adjusted_score

T0, AT, MIN = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-08 12:10"), pd.Timedelta("1min")


def _store(folder, operating=("load",), load_step="1min", last=60):
    """A pump whose readings follow its load; the cooler starts to warm up slowly at AT."""
    idx = pd.date_range(T0, AT + 300 * MIN, freq="1min")
    rng = np.random.default_rng(5)
    load = pd.Series(np.repeat(rng.uniform(20, 100, len(idx) // 45 + 1), 45)[:len(idx)], index=idx)
    data = {c: k * load + rng.normal(0, 0.3, len(idx)) for c, k in (("flow", 2.0), ("power", 3.0), ("cooler", 0.5), ("vibration", 0.1), ("noise", 0.0))}
    data["cooler"] += np.clip((idx - AT) / MIN, 0, 30) * 0.1
    data["load"] = load.asfreq(load_step).round(3)
    data["mode"] = pd.Series("ON", index=idx)
    st = Store(folder / "s", create=True)
    data = {c: s.loc[:AT + last * MIN] for c, s in data.items()}
    st.append(data)
    st.meta["operating"] = list(operating)
    return st, data


def test_a_slow_fault_that_the_load_hides(tmp_path):
    st, _ = _store(tmp_path, operating=())
    before = {x.channel: x.shown for x in rank(st, AT, explain=False).ranked}
    st.meta["operating"] = ["load"]
    r = rank(st, AT)
    assert r.ranked[0].channel == "cooler" and r.ranked[0].shown > 2 > before["cooler"] + 1
    assert r.operating == ["load"] and "not ranked" in r.skipped["load"] and "load" in before
    assert "allowing for load, it moved +2" in r.ranked[0].detail
    assert "What follows load was taken out" in markdown(st, r) and "What follows load was taken out" in html(st, r)


def test_the_score_is_the_experiments(tmp_path):
    st, data = _store(tmp_path)
    r = rank(st, AT)
    v, load = data["cooler"].to_numpy(), data["load"].to_numpy()[:, None]
    i = data["cooler"].index.get_loc(AT)
    want = adjusted_score(v, load, i, i + 31, 30, np.zeros(len(v), bool))[0]
    assert next(x for x in r.ranked if x.channel == "cooler").shown == pytest.approx(want)


def test_nothing_after_the_end_counts(tmp_path):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    a, b = (rank(_store(tmp_path / n, last=m)[0], AT) for n, m in (("a", 30), ("b", 60)))
    assert [(x.channel, x.shown) for x in a.ranked] == [(x.channel, x.shown) for x in b.ranked]


def test_a_load_that_is_sampled_less_often(tmp_path):
    r = rank(_store(tmp_path, load_step="15min")[0], AT)
    assert r.ranked[0].channel == "cooler"


def test_a_name_without_numbers_is_said_and_long_events_stay_as_they_were(tmp_path):
    st, _ = _store(tmp_path, operating=("mode", "gone"), last=60 * 5)
    r = rank(st, AT)
    assert r.operating == [] and sum("was not allowed for" in w for w in r.warnings) == 2
    st.meta["operating"] = ["load"]
    long = rank(st, AT, AT + 180 * MIN)
    assert long.operating == [] and "load" in [x.channel for x in long.ranked]


def test_a_load_that_starts_after_the_fault_is_not_used(tmp_path):
    st, data = _store(tmp_path, operating=())
    plain = {x.channel: x.shown for x in rank(st, AT, explain=False).ranked}
    st.append({"late_load": data["load"].loc[AT + 5 * MIN:]})
    st.meta["operating"] = ["late_load"]
    assert {x.channel: x.shown for x in rank(st, AT).ranked} == plain


def test_a_history_too_short_for_the_level_is_said(tmp_path):
    st, _ = _store(tmp_path)
    r = rank(st, AT - 600 * MIN, AT - 510 * MIN)  # 7 days hold about 110 stretches of 90 minutes, the level needs 1,950
    assert not any(x.flagged for x in r.ranked) and r.few_stretches
    text = explanation(r) + summary(r)
    assert "does not mean that nothing happened" in text and r.ranked[0].channel in text and "Nothing stands out" not in text
    assert any("history is short" in w for w in r.warnings)
    assert not rank(st, AT, AT + 3 * MIN).few_stretches


def test_the_setting(tmp_path):
    p, base = tmp_path / "m.yaml", "source: {type: csv, path: t.csv, time_column: time}\n"
    p.write_text(base + "channels: {operating: load}\n")
    cfg = load_config(p)
    assert cfg.operating == ["load"]
    st = Store(tmp_path / "s", create=True)
    st.configure(cfg)
    assert Store(tmp_path / "s").meta["operating"] == ["load"]
    for bad, said in (("{load: 1}", "list"), ("[a, b, c, d, e, f, g]", "at most 6")):
        p.write_text(base + f"channels: {{operating: {bad}}}\n")
        with pytest.raises(PilotError, match=said):
            load_config(p)
