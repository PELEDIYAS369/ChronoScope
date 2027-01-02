"""EXP-080's comparison of channels that measure the same, on made-up data."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import same_thing as st
from src.chronoscope.spacecraft import solar_wind as sw

START = pd.Timestamp("2027-01-01")
A = START + pd.Timedelta("40h")
GROUP = ["a", "b", "c"]


def _three(n: int = 2600, seed: int = 0) -> dict[str, pd.Series]:
    rng = np.random.default_rng(seed)
    thing = np.cumsum(rng.normal(0, 0.1, n))
    at = pd.date_range(START, periods=n, freq="min")
    return {c: pd.Series(k + thing + rng.normal(0, 0.1, n), at) for k, c in enumerate(GROUP)}


def _score(series: dict[str, pd.Series]) -> dict[str, float]:
    return st.group_score(series, GROUP, A, A + sw.EVENT)


@pytest.mark.parametrize("kind", sw.FAULTS)
@pytest.mark.parametrize("channel", GROUP)
def test_the_broken_channel_comes_first(kind, channel):
    series = _three()
    series[channel] = sw.broken(series[channel], A, kind, 1.5, np.random.default_rng(1))
    score = _score(series)
    assert max(score, key=score.get) == channel and score[channel] > 2


def test_what_all_channels_show_is_no_fault():
    series = _three()
    quiet = _score(series)
    moved = {c: s + 5.0 * ((s.index >= A) & (s.index <= A + sw.EVENT)) for c, s in series.items()}
    one = {**series, "a": moved["a"]}
    assert max(_score(moved).values()) < max(quiet.values()) + 2 < _score(one)["a"]


def test_the_unit_does_not_matter():
    series = _three()
    series["b"] = sw.broken(series["b"], A, "shift", 1.5, np.random.default_rng(1))
    scaled = {c: s * 1e5 for c, s in series.items()}
    assert _score(scaled) == pytest.approx(_score(series), rel=1e-3)


def test_nothing_after_the_event_is_used():
    series = _three()
    later = {c: s.where(s.index <= A + sw.EVENT, 1e6) for c, s in series.items()}
    assert _score(later) == _score(series)


def test_a_silent_channel_or_a_short_past_gives_no_score():
    series = _three()
    silent = {**series, "a": series["a"].loc[:A - pd.Timedelta("2h")]}
    assert set(_score(silent).values()) == {0.0}
    assert set(_score({c: s.loc[A - pd.Timedelta("3h"):] for c, s in series.items()}).values()) == {0.0}


def test_the_whole_run_on_made_up_wind(tmp_path, capsys):
    n, rng = 5 * 1440, np.random.default_rng(3)
    at, rows = pd.date_range(START, periods=n, freq="min"), []
    for q in sw.QUANTITIES:
        wind = np.cumsum(rng.normal(0, 0.05, n))
        rows += [pd.DataFrame({"time_utc": at, "channel": f"{c}_{q}", "value": wind + rng.normal(0, 0.1, n)}) for c in sw.CRAFT]
    pd.concat(rows).to_csv(tmp_path / "feed.csv", index=False)
    out = tmp_path / "out.json"
    args = ["--feed", str(tmp_path / "feed.csv"), "--since", "2027-01-05", "--until", "2027-01-06", "--repeats", "1", "--json", str(out)]
    st.main(args)
    got = json.loads(out.read_text())
    assert got["faults"]["events"] == 84 and got["question 1"]["verdict"] in ("PASS", "FAIL")
    assert got["faults"]["in3"]["new"] > 0.9 > got["faults"]["in3"]["vote"]
    capsys.readouterr()
    with pytest.raises(SystemExit):
        st.main(args)  # once only
