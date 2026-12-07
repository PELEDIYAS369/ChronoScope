import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import hints as hi
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.ranking import ChannelResult, RankResult, rank
from src.chronoscope.pilot.report import html, markdown
from src.chronoscope.pilot.sources import ingest
from src.chronoscope.pilot.store import Store

T0, AT, MIN = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-03-20 12:02"), pd.Timedelta(minutes=1)


@pytest.fixture
def sat(tmp_path):
    idx = pd.date_range(T0, AT + 60 * MIN, freq="5min")
    df = pd.DataFrame({f"c{k}": np.random.default_rng(k).normal(size=len(idx)) for k in range(4)}, index=idx)
    df.loc[AT:, "c2"] += 30
    df.to_csv(tmp_path / "t.csv", index_label="time")
    t = list(pd.date_range(T0, AT, freq="10min"))
    pd.DataFrame({"t": [*t, AT - 10 * MIN, T0], "cmd": [*["ping"] * len(t), "reboot", None]}).to_csv(tmp_path / "c.csv", index=False)
    (tmp_path / "s.yaml").write_text("source: {type: csv, path: t.csv, time_column: time}\n"
                                     "channels: {groups: {c2: power, c1: power, c3: radio}}\n"
                                     "commands: {path: c.csv, time_column: t, name_column: cmd}\n")
    store = Store(tmp_path / "st", create=True)
    ingest(load_config(tmp_path / "s.yaml"), store, log=lambda x: None)
    return store


def test_hints_reach_the_report(sat):
    r = rank(sat, AT)
    h = hi.hints(sat, r)
    assert h[0].startswith("Command-linked: reboot") and h[-1].endswith("power 1 of 2.")
    for text in (markdown(sat, r), html(sat, r)):
        assert "Command-linked: reboot" in text and "not causes" in text


def test_routine_commands_are_not_a_hint(sat):
    assert hi.command_hint(sat, AT - pd.Timedelta(days=5), T0).startswith("Not command-linked")


def test_no_hint_without_enough_log(sat):
    assert "too little" in hi.command_hint(sat, T0 + pd.Timedelta(days=10), T0)
    assert "ends before" in hi.command_hint(sat, AT + pd.Timedelta(days=5), T0)
    sat.meta["known_events"] = [[str(T0), str(AT - 30 * MIN)]]
    assert "too little" in hi.command_hint(sat, AT, T0)
    (sat.root / hi.FILE).unlink()
    assert hi.command_hint(sat, AT, T0) is None


def test_first_movers_admit_uncertainty():
    def res(*spans):
        ch = [ChannelResult(f"c{i}", "numeric", 5.0, 1.0, AT + a * MIN, "", None if b is None else AT + b * MIN)
              for i, (a, b) in enumerate(spans)]
        return RankResult(AT, AT, (AT, AT + 60 * MIN), (T0, AT), ch)

    assert hi.first_movers(res((0, 5))) is None
    assert hi.first_movers(res((0, 5), (20, 30))) == "May have moved first: c0 (of 2 unusual channels)."
    assert "cannot be told" in hi.first_movers(res((0, None), (20, 30)))


def test_command_settings_are_checked(tmp_path):
    f = tmp_path / "s.yaml"
    f.write_text("source: {type: csv, path: t.csv, time_column: time}\ncommands: {path: c.csv}\n")
    with pytest.raises(PilotError, match="name_column"):
        load_config(f)


def test_a_useless_command_log_is_not_called_missing():
    from src.chronoscope.pilot.report import cause_hint

    for text in ("The command log ends before the anomaly, or is empty, so it gives no hint.",
                 "There is too little normal history in the command log for a hint."):
        assert cause_hint([text]) == text
    assert "Add a command log" in cause_hint(["May have moved first: a (of 2 unusual channels)."])
