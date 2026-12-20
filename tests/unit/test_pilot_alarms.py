"""Alarm hookups, with payloads shaped like the Grafana and Yamcs documentation."""

import os

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.chronoscope.pilot import alarms as al
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotConfig, PilotError, load_config
from src.chronoscope.pilot.store import Store
from tests.unit.test_pilot_sources import Resp, Session

NOW, TOKEN = pd.Timestamp("2026-03-01 12:00"), "0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(al, "now", lambda: NOW)
    return Store(tmp_path / "s", create=True)


def _alert(start="2026-03-01T06:30:00-05:00", status="firing", name="Battery low"):
    return {"status": status, "labels": {"alertname": name, "grafana_folder": "EPS"}, "annotations": {},
            "startsAt": start, "endsAt": "0001-01-01T00:00:00Z", "fingerprint": "c6eadffa33fcdf37",
            "generatorURL": "https://grafana.example/alerting/1", "values": {"B": 6.1}}


def _msg(*alerts):
    return {"receiver": "chronoscope", "status": "firing", "alerts": list(alerts), "groupLabels": {},
            "commonLabels": {}, "version": "1", "orgId": 1, "title": "[FIRING:1]", "state": "alerting"}


def test_grafana_alert_marks_the_time_once(store):
    c = TestClient(al.build_app(store, TOKEN))
    r = c.post("/grafana", json=_msg(_alert(), _alert("2026-03-01T11:45:00Z")), headers=AUTH)
    assert r.status_code == 200 and r.json()["marked"] == ["2026-03-01 11:30:00"]
    assert c.post("/grafana", json=_msg(_alert()), headers=AUTH).json()["marked"] == []  # Grafana repeats itself
    assert [a for a, _ in w.marked(store)] == [pd.Timestamp("2026-03-01 11:30")]


def test_grafana_messages_that_are_not_anomalies(store):
    bad = [_alert(status="resolved"), _alert(name="DatasourceNoData"), _alert("2030-01-01T00:00:00Z"),
           _alert("2001-01-01T00:00:00Z"), _alert(None), _alert("soon"), "x"]
    r = al.grafana(store, _msg(*bad))
    assert r["marked"] == [] and len(r["errors"]) == 4 and w.marked(store) == []


def test_the_receiver_is_locked(store, monkeypatch):
    c = TestClient(al.build_app(store, TOKEN))
    for h in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}):
        assert c.post("/grafana", json=_msg(_alert()), headers=h).status_code == 401
    assert w.marked(store) == []
    for body, code in (("{", 400), ("[]", 400), ('{"alerts": 3}', 400), ("[" * 200_000, 400), (b"\xff", 400), ("x" * 1_000_001, 413)):
        assert c.post("/grafana", content=body, headers=AUTH).status_code == code
    assert c.get("/docs").status_code == 404
    monkeypatch.setenv(al.TOKEN_ENV, "short")
    with pytest.raises(PilotError, match="16"):
        al.listen(store, "127.0.0.1", 0)


SRC = {"type": "yamcs", "url": "http://localhost:8090", "instance": "sim", "parameters": ["/p"], "alarms": "CRITICAL"}


def _yalarm(t, sev="CRITICAL"):
    return {"seqNum": 1, "type": "PARAMETER", "triggerTime": t, "severity": sev, "processOK": False, "triggered": True,
            "acknowledged": False, "id": {"namespace": "/YSS/SIM", "name": "BatteryVoltage1"}, "violations": 1, "count": 1}


def test_yamcs_alarms(store):
    log = []
    s = Session(Resp({"alarms": [_yalarm("2026-03-01T11:30:00.123Z"), _yalarm("2026-03-01T10:00:00Z", "WARNING")],
                      "continuationToken": "n"}), Resp({"alarms": [_yalarm("2026-03-01T11:35:00Z")]}), Resp({}))
    al.poll_yamcs(SRC, store, s, log.append)
    assert len(w.marked(store)) == 1 and "/YSS/SIM/BatteryVoltage1" in log[0]
    assert s.calls[0][1] == "http://localhost:8090/api/archive/sim/alarms" and s.calls[1][2]["params"]["next"] == "n"
    al.poll_yamcs(SRC, store, s, log.append)
    assert len(log) == 1 and s.calls[2][2]["params"]["start"].startswith("2026-03-01T11:00")


def test_a_failed_poll_is_repeated_and_holds_nothing_up(store, monkeypatch):
    monkeypatch.setattr(w, "ingest", lambda *a, **k: {"new": 0, "since": None})
    log = []
    cfg = PilotConfig("x", SRC, store.root)
    w.cycle(cfg, store, store.root, session=Session(Resp("", 403)), log=log.append)
    assert "cannot read the alarms" in log[0] and not (store.root / "alarms_polled.txt").exists()


def test_alarm_setting_is_checked(tmp_path):
    f = tmp_path / "s.yaml"
    f.write_text("source: {type: yamcs, url: x, instance: i, parameters: [p], start: 2026-01-01, alarms: loud}")
    with pytest.raises(PilotError, match="source.alarms"):
        load_config(f)


def test_web_page_and_channels(store):
    idx = pd.date_range("2026-03-01 10:00", periods=5, freq="min")
    with store.writer():
        store.meta["limits"] = {"temp": [0, 30]}
        store.meta["units"] = {"temp": "degC"}
        store.append({"temp": pd.Series([20.0, 21, 22, 25, 31.5], index=idx),
                      "mode": pd.Series(["SAFE", "SAFE", "NOMINAL", "NOMINAL", "NOMINAL"], index=idx)})
        store.save()
    c = TestClient(al.build_app(store, TOKEN))
    page = c.get("/")
    assert page.status_code == 200 and "<title>ChronoScope</title>" in page.text
    assert "http" not in page.text.split("<script>")[1]  # nothing loaded from another site
    assert c.get("/channels").status_code == 401
    d = c.get("/channels", headers=AUTH).json()
    rows = {r["channel"]: r for r in d["channels"]}
    assert rows["temp"]["value"] == 31.5 and rows["temp"]["out_of_limits"] is True
    assert (rows["temp"]["low"], rows["temp"]["high"], rows["temp"]["unit"]) == (0.0, 30.0, "degC")
    assert (rows["temp"]["min"], rows["temp"]["max"], rows["temp"]["rows"]) == (20.0, 31.5, 5)
    assert rows["mode"]["text"] == "NOMINAL" and rows["mode"]["kind"] == "status"
    assert rows["temp"]["last"] == d["newest_sample"] == "2026-03-01T10:04:00Z"


def test_channels_follow_a_running_watch(store):
    c = TestClient(al.build_app(store, TOKEN))
    assert c.get("/channels", headers=AUTH).json()["channels"] == []  # nothing ingested yet
    with store.writer():
        store.save()
    other = Store(store.root)  # as 'pilot watch' would, in another process
    with other.writer():
        other.append({"v": pd.Series([1.0], index=[pd.Timestamp("2026-03-01 11:00")])})
        other.save()
    assert [r["channel"] for r in c.get("/channels", headers=AUTH).json()["channels"]] == ["v"]


def test_reports_named_in_answers_only(store):
    (store.root / "reports").mkdir(parents=True)
    (store.root / "reports" / "anomaly_1.html").write_text("<p>report</p>", encoding="utf-8")
    (store.root / "secret.html").write_text("no", encoding="utf-8")
    (store.root / "answers.jsonl").write_text(
        '{"sent_at": "2026-03-01T12:00:00Z", "report": "elsewhere/reports/anomaly_1.html", "top": []}\n',
        encoding="utf-8")
    c = TestClient(al.build_app(store, TOKEN))
    assert c.get("/reports/anomaly_1.html").status_code == 401
    assert c.get("/reports/anomaly_1.html", headers=AUTH).text == "<p>report</p>"
    assert c.get("/reports/secret.html", headers=AUTH).status_code == 404
    assert c.get("/reports/..%2Fsecret.html", headers=AUTH).status_code == 404


def test_demo_builds_a_store_with_a_report_and_serves_it(tmp_path, monkeypatch):
    from src.chronoscope.pilot import cli

    served = {}
    monkeypatch.setattr(al, "listen", lambda store, host, port, *a: served.update(store=store, port=port))
    monkeypatch.setenv(al.TOKEN_ENV, "short")  # too short: the demo makes its own (restored after the test)
    assert cli.main(["demo", "--store", str(tmp_path / "d"), "--port", "8799", "--no-browser"]) == 0
    assert served["port"] == 8799 and len(os.environ[al.TOKEN_ENV]) >= 16
    c = TestClient(al.build_app(served["store"], os.environ[al.TOKEN_ENV]))
    auth = {"Authorization": f"Bearer {os.environ[al.TOKEN_ENV]}"}
    assert len(c.get("/answers", headers=auth).json()["answers"]) == 1
    assert len(c.get("/channels", headers=auth).json()["channels"]) == 7
