"""Live alerts and problems reach the notify targets that ask for them: once, not every round, and not silently lost."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import notices as n
from src.chronoscope.pilot import notify as nt
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store
from tests.unit.test_pilot_notify import Posted, _answer

T0 = pd.Timestamp("2026-03-01")
ALL = "[answers, limits, unvalidated, problems]"


class Clock:
    def __init__(self):
        self.t = T0 + pd.Timedelta(days=30)

    def __call__(self):
        return self.t

    def on(self, **kw):
        self.t += pd.Timedelta(**kw)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(n, "now", c)
    return c


@pytest.fixture
def posted(monkeypatch):
    import requests

    p = Posted()
    monkeypatch.setattr(requests, "Session", lambda: p)
    return p


def _config(tmp_path, send=ALL, more=""):
    (tmp_path / "in").mkdir(exist_ok=True)
    path = tmp_path / "map.yaml"
    path.write_text(f"name: Sat\nsource: {{type: csv, path: 'in/*.csv', time_column: t}}\nchannels: {{limits: {{volt: [6, 9]}}}}\n"
                    f"notify: [{{type: webhook, url: 'https://ops.example.org/h', send: {send}}}]\n{more}", encoding="utf-8")
    return load_config(path)


def _csv(tmp_path, name, minute, volt, temp=None):
    idx = pd.date_range(T0 + pd.Timedelta(minutes=minute), periods=len(volt), freq="1min")
    pd.DataFrame({"volt": volt, "temp": temp if temp is not None else np.arange(len(volt)) % 5}, index=idx).rename_axis("t").to_csv(
        tmp_path / "in" / name)


def _round(cfg, st, log=lambda *_: None):
    w.watch(cfg, st, st.root / "reports", cycles=1, log=log)


@pytest.fixture
def started(tmp_path, clock, posted):
    cfg, st = _config(tmp_path), Store(tmp_path / "sat", create=True)
    _csv(tmp_path, "a.csv", 0, [8.0] * 200)
    _round(cfg, st)
    assert posted.calls == []
    return cfg, st


def _sent(posted):
    return [c["body"] for c in posted.calls]


def test_a_limit_and_a_range_alert_go_out_apart_and_once(tmp_path, clock, posted, started):
    cfg, st = started
    _csv(tmp_path, "b.csv", 200, [8.0, 9.5], [1, 99])
    _round(cfg, st)
    own, other = _sent(posted)
    assert own["status"] == other["status"] == "alert" and own["satellite"] == "Sat"
    assert own["alerts"] == [{"time": "2026-03-01T03:21:00Z", "channel": "volt", "own_limit": True,
                              "message": "9.5 is outside your limits (6 to 9)"}]
    assert [a["channel"] for a in other["alerts"]] == ["temp"] and "nvalidated" in other["caveat"]
    for k in range(5):  # it stays out
        clock.on(minutes=40)
        _csv(tmp_path, f"c{k}.csv", 202 + k, [9.5])
        _round(cfg, st)
    assert len(posted.calls) == 2
    clock.on(days=1)
    _csv(tmp_path, "d.csv", 210, [9.5])
    _round(cfg, st)
    assert len(posted.calls) == 3  # a reminder after a day
    assert len((st.root / "alerts.log").read_text().splitlines()) == 8  # alerts.log has them all


def test_a_channel_is_told_again_after_it_was_normal_but_not_every_minute(tmp_path, clock, posted, started):
    cfg, st = started
    for k, (minutes, volt, messages) in enumerate([(1, 9.5, 1), (1, 8, 1), (1, 9.5, 1), (30, 9.5, 2), (1, 8, 2), (60, 9.5, 3)]):
        clock.on(minutes=minutes)
        _csv(tmp_path, f"b{k}.csv", 200 + k, [volt])
        _round(cfg, st)
        assert len(posted.calls) == messages, k


def test_a_target_gets_only_what_it_asks_for(tmp_path, clock, posted, started):
    _cfg, st = started
    cfg = _config(tmp_path, "limits")
    _csv(tmp_path, "b.csv", 200, [9.5], [99])
    _round(cfg, st)
    assert [a["channel"] for m in _sent(posted) for a in m["alerts"]] == ["volt"]
    cfg = _config(tmp_path, "[answers]")
    clock.on(days=2)
    _csv(tmp_path, "c.csv", 201, [9.9], [999])
    _round(cfg, st)
    assert len(posted.calls) == 1


def test_a_failing_source_is_told_after_ten_minutes_and_when_it_is_back(tmp_path, clock, posted, started):
    cfg, st = started
    path = tmp_path / "in" / "a.csv"
    path.rename(tmp_path / "away.csv")
    for minutes, messages in ((1, 0), (5, 0), (6, 1), (60, 1)):
        clock.on(minutes=minutes)
        _round(cfg, st)
        assert len(posted.calls) == messages
    assert posted.calls[0]["body"]["status"] == "problem" and "no files found" in posted.calls[0]["body"]["summary"]
    (tmp_path / "away.csv").rename(path)
    _round(cfg, st)
    _round(cfg, st)
    assert [m["status"] for m in _sent(posted)] == ["problem", "solved"]


def test_a_short_failure_is_not_told(tmp_path, clock, posted, started):
    cfg, st = started
    path = tmp_path / "in" / "a.csv"
    for _ in range(3):
        path.rename(tmp_path / "away.csv")
        clock.on(minutes=8)
        _round(cfg, st)
        (tmp_path / "away.csv").rename(path)
        clock.on(minutes=8)
        _round(cfg, st)
    assert posted.calls == []


def test_silence_is_told_once_and_when_data_come_back(tmp_path, clock, posted, started):
    _cfg, st = started
    cfg = _config(tmp_path, more="expect_data: 3h\n")
    for minutes, messages in ((170, 0), (20, 1), (600, 1)):
        clock.on(minutes=minutes)
        _round(cfg, st)
        assert len(posted.calls) == messages
    assert "No new data have arrived for 3 h 10 min" in _sent(posted)[0]["summary"]
    _csv(tmp_path, "b.csv", 200, [8.0])
    _round(cfg, st)
    assert [m["status"] for m in _sent(posted)] == ["problem", "solved"]


def test_a_message_that_cannot_be_sent_waits_even_while_the_source_is_down(tmp_path, clock, posted, started, monkeypatch):
    monkeypatch.setattr(nt, "_age", lambda job: pd.Timedelta(0))  # the clock here is not the queue's
    cfg, st = started
    posted.status = 500
    _csv(tmp_path, "b.csv", 200, [9.5])
    _round(cfg, st)
    for f in list((tmp_path / "in").iterdir()):
        f.unlink()
    posted.status, posted.calls[:] = 200, []
    _round(cfg, st)
    assert [m["status"] for m in _sent(posted)] == ["alert"]
    assert json.loads((st.root / "notify_queue.json").read_text()) == []


@pytest.mark.parametrize("text", ['{"told": 3, "failing": 1, "arrived": [], "x": 1}', "{", '{"told": {"own|volt": {"sent": "?", "out": true}}}'])
def test_a_damaged_notices_file_costs_no_message(tmp_path, clock, posted, started, text):
    cfg, st = started
    (st.root / n.FILE).write_text(text)
    _csv(tmp_path, "b.csv", 200, [9.5])
    said = []
    _round(cfg, st, said.append)
    assert "outside your limits" in (st.root / "alerts.log").read_text()
    assert [m["status"] for m in _sent(posted)] == ["alert"] and any("afresh" in x for x in said)


def _message(status, count=1):
    a = [{"time": "2026-03-01T03:21:00Z", "channel": f"ch{i}", "message": "9.5 is outside your limits (6 to 9)", "own_limit": True}
         for i in range(count)]
    return _answer(top=[], report="", status=status, summary="It failed. More.", caveat="C", **({"alerts": a} if status == "alert" else {}))


@pytest.mark.parametrize("status", ["alert", "problem", "solved"])
def test_every_target_can_carry_them(status, monkeypatch):
    monkeypatch.setenv("U", "https://hooks.example.org/x")
    a, s = _message(status, 200), Posted()
    nt.send_slack({"type": "slack", "url_env": "U"}, a, s)
    nt.send_grafana({"type": "grafana", "url": "https://g.example.org", "token_env": "U"}, a, s)
    nt.send_yamcs({"type": "yamcs", "url": "http://localhost:8090", "instance": "x"}, a, s)
    slack, grafana, yamcs = _sent(s)
    assert len(slack["blocks"][0]["text"]["text"]) <= 3000
    assert grafana["tags"][-1] == status
    assert yamcs["severity"] == ("INFO" if status == "solved" else "WARNING")
    want = "ch0, ch1, ch2 and 197 more" if status == "alert" else "It failed"
    assert all(want in x for x in (slack["text"], grafana["text"], yamcs["message"]))
    assert "None" not in nt.text(a) and "anomaly at" not in nt.text(a)
    if status == "alert":
        assert "and 180 more, in alerts.log" in nt.text(a)


@pytest.mark.parametrize("send, more, why", [("[everything]", "", "send must list"), ("[]", "", "send must list"),
                                             ("problems", "expect_data: 5\n", "expect_data must be"),
                                             ("answers", "expect_data: 3h\n", "needs send")])
def test_wrong_settings_are_refused(tmp_path, send, more, why):
    with pytest.raises(PilotError, match=why):
        _config(tmp_path, send, more)
