"""The early first answer of live mode (EXP-046): from the first minutes after a marked time, before the full report."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import notify as nt
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import load_config
from src.chronoscope.pilot.ranking import rank
from src.chronoscope.pilot.store import Store

T0, AT, MIN = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-08 12:00"), pd.Timedelta("1min")
EARLY, FULL = "anomaly_20260108T120000_early.html", "anomaly_20260108T120000.html"


class Live:
    """A satellite with a sample a minute; ``to`` lets the data arrive up to a time and runs one round."""

    def __init__(self, folder, fault_after=0, fault=True, days=8):
        idx = pd.date_range(AT - pd.Timedelta(days=days - 1), AT + 60 * MIN, freq="1min")
        rng = np.random.default_rng(3)
        self.df = pd.DataFrame({f"c{k}": rng.normal(size=len(idx)).round(4) for k in range(5)}, index=idx)
        if fault:
            self.df.loc[AT + fault_after * MIN:AT + 20 * MIN, "c2"] += 40
        self.folder, self.log = folder, []
        (folder / "m.yaml").write_text("name: MySat\nsource: {type: csv, path: t.csv, time_column: time}\n"
                                       f"known_events:\n  - {{start: '{AT - pd.Timedelta(days=2)}', end: '{AT - pd.Timedelta(days=2) + 9 * MIN}'}}\n"
                                       "notify: [{type: webhook, url: 'https://ops.example.org/h'}]\n")
        self.cfg, self.store, self.state = load_config(folder / "m.yaml"), Store(folder / "s", create=True), {}

    def to(self, minutes):
        self.df.loc[:AT + minutes * MIN].to_csv(self.folder / "t.csv", index_label="time")
        w.cycle(self.cfg, self.store, self.folder / "out", log=self.log.append, state=self.state)
        return sorted(p.name for p in (self.folder / "out").glob("*.html"))

    @property
    def answers(self):
        p = self.store.root / "answers.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


@pytest.fixture(autouse=True)
def quiet_network(monkeypatch):
    monkeypatch.setattr(nt, "deliver", lambda *a, **k: 0)


def test_an_early_answer_then_the_full_one(tmp_path):
    s = Live(tmp_path)
    s.to(-10)
    w.mark(s.store, AT)
    assert s.to(1) == []  # two minutes of data are needed
    assert s.to(2) == [EARLY]
    a, = s.answers
    assert a["status"] == "early" and a["top"][0]["channel"] == "c2" and a["anomaly_end"] == "2026-01-08T12:02:00Z"
    assert "first 2 minutes" in a["summary"] and "may change" in a["summary"] and "2026-01-08 12:30 UTC" in a["summary"]
    assert "(early, may change)" in nt.headline(a) and "late data" not in nt.headline(a)
    page = (tmp_path / "out" / EARLY).read_text(encoding="utf-8")
    assert "may change" in page and "EXP-046" in page and "not compared with past events" in page
    assert s.to(12) == [EARLY] and len(s.answers) == 1  # said once
    assert s.to(31) == [FULL, EARLY]
    assert [x["status"] for x in s.answers] == ["early", "written"]
    assert "may change" not in (tmp_path / "out" / FULL).read_text(encoding="utf-8")
    assert "early" not in nt.headline(s.answers[1])


def test_the_early_answer_uses_nothing_after_its_minutes(tmp_path):
    s = Live(tmp_path, fault_after=4)
    s.to(-10)
    w.mark(s.store, AT)
    assert s.to(4) == []  # at 2 minutes nothing had happened, and the sample at 4 is not used for it
    s.to(9)
    assert s.answers[0]["anomaly_end"] == "2026-01-08T12:05:00Z"  # from the first 5 minutes, although 9 are in


def test_no_early_answer_when_nothing_stands_out(tmp_path):
    s = Live(tmp_path, fault=False)
    s.to(-10)
    w.mark(s.store, AT)
    for m in (2, 5, 10, 20):
        assert s.to(m) == []
    assert s.to(31) == [FULL] and [x["status"] for x in s.answers] == ["written"]


def test_each_moment_is_looked_at_once(tmp_path, monkeypatch):
    s, ends = Live(tmp_path, fault=False), []
    monkeypatch.setattr(w, "rank", lambda st, a, b, **k: ends.append(b) or rank(st, a, b, **k))
    s.to(-10)
    w.mark(s.store, AT)
    for m in (3, 4, 6, 7, 11, 12, 20):
        s.to(m)
    assert ends == [AT + m * MIN for m in (2, 5, 10)]


def test_data_that_are_all_in_go_straight_to_the_full_report(tmp_path):
    s = Live(tmp_path)
    w.mark(s.store, AT)
    assert s.to(40) == [FULL]


def test_a_marked_end_within_the_first_minutes(tmp_path):
    s = Live(tmp_path)
    s.to(-10)
    w.mark(s.store, AT, AT + 2 * MIN)
    assert s.to(2) == [FULL]  # the full answer is as fast


def test_too_little_history_is_said_and_does_not_stop_the_round(tmp_path):
    s = Live(tmp_path, days=2)
    s.to(-10)
    w.mark(s.store, AT)
    assert s.to(3) == []
    assert sum("no early answer" in x for x in s.log) == 1 and "waiting for data" in s.log[-1]


def test_late_data_send_a_message_only_when_the_answer_changes(tmp_path):
    s = Live(tmp_path)
    late = s.df[["c4"]].rename(columns={"c4": "slow"})  # a channel whose samples come minutes after the others
    late.loc[AT:AT + 20 * MIN, "slow"] += 80
    (tmp_path / "m.yaml").write_text((tmp_path / "m.yaml").read_text().replace("path: t.csv", "path: '*.csv'"))
    s.cfg = load_config(tmp_path / "m.yaml")

    def slow(minutes):
        late.loc[:AT + minutes * MIN].to_csv(tmp_path / "slow.csv", index_label="time")

    def queued():
        p = s.store.root / "notify_queue.json"
        return len(json.loads(p.read_text())) if p.exists() else 0

    slow(-5)
    w.mark(s.store, AT)
    s.to(31)
    assert [x["status"] for x in s.answers] == ["written"] and queued() == 1
    slow(-2)  # late, but nothing new to tell
    s.to(31)
    assert len(s.answers) == 1 or queued() == 1
    slow(12)  # now a second channel stands out
    s.to(31)
    assert queued() == 2 and {"slow", "c2"} < {t["channel"] for t in s.answers[-1]["top"][:3]}  # c4 is the twin of "slow"
    n = len(s.answers)
    slow(25)  # more of the same: the report and the API follow, no third message
    s.to(31)
    assert len(s.answers) == n + 1 and queued() == 2 and "no message is sent" in " ".join(s.log)
