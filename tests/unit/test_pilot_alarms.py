"""Alarm hookups, with payloads shaped like the Grafana and Yamcs documentation."""

import json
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


def test_series_for_charts(store):
    idx = pd.date_range("2026-03-01", periods=2000, freq="min")
    vals = pd.Series(range(2000), index=idx, dtype=float)
    vals.iloc[1234] = 99999.0  # a spike must survive the thinning
    with store.writer():
        store.meta["limits"] = {"v": [0, 1500]}
        store.append({"v": vals, "mode": pd.Series(["A"] * 1000 + ["B"] * 1000, index=idx)})
        store.save()
    c = TestClient(al.build_app(store, TOKEN))
    assert c.get("/series/v").status_code == 401
    d = c.get("/series/v?hours=24", headers=AUTH).json()
    assert d["kind"] == "numeric" and (d["low"], d["high"]) == (0.0, 1500.0)
    assert len(d["points"]) <= 600 and max(p[1] for p in d["points"]) == 99999.0
    assert d["points"][-1][0] == int(idx[-1].value // 1_000_000)
    assert [p[1] for p in c.get("/series/mode", headers=AUTH).json()["points"]] == ["A", "B"]
    assert c.get("/series/nope", headers=AUTH).status_code == 404
    assert c.get("/series/v?hours=-1", headers=AUTH).status_code == 400


def test_live_demo_fault_is_reported(tmp_path):
    import threading

    from src.chronoscope.pilot import demo
    from src.chronoscope.pilot import watch as wt

    now = pd.Timestamp.now(tz="UTC").floor("s")
    store_dir, feed_dir = tmp_path / "demo_store", tmp_path / "demo_store_feed"
    cfg = load_config(demo.prepare(store_dir, feed_dir, now))
    st = Store(store_dir, create=True)
    with st.writer():
        wt.watch(cfg, st, store_dir / "reports", interval=0, cycles=1, log=lambda m: None)
    assert st.meta["name"].startswith("DemoSat")
    feeder, clock = demo.Feeder(feed_dir), iter(now + pd.Timedelta(seconds=2 * k) for k in range(1, 400))
    stop = threading.Event()
    waits = iter(range(40))

    class Stop:  # a fake event: 40 steps, no real waiting
        def is_set(self):
            return False

        def wait(self, s):
            if next(waits, None) is None:
                raise StopIteration

    times = iter([0] * 5 + [10] * 20 + [30] * 15)
    import time as _time
    real = _time.monotonic
    try:
        _time.monotonic = lambda: next(times, 30)
        try:
            demo.run_feeder(feeder, store_dir, Stop(), fault_after=5, fault_for=20, log=lambda m: None,
                            clock=lambda: next(clock))
        except StopIteration:
            pass
    finally:
        _time.monotonic = real
    assert feeder.fault_steps == 20
    (start, end), = wt.marked(st)
    st = Store(store_dir)
    with st.writer():
        wt.watch(cfg, st, store_dir / "reports", interval=0, cycles=1, log=lambda m: None)
    answer = json.loads((store_dir / "answers.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert {t["channel"] for t in answer["top"][:3]} == {"mode", "radio_temp", "batt_voltage"}
    report, = (store_dir / "reports").glob("*.md")
    assert "Transmitter stuck on (" in report.read_text(encoding="utf-8")  # the example's past fault, recognised
    assert answer["top"][0]["unusual"]
    stop.set()
    with pytest.raises(PilotError):  # never wipes a folder that is not the demo's
        (tmp_path / "mine").mkdir()
        (tmp_path / "mine" / "keep.txt").write_text("x")
        demo.prepare(tmp_path / "mine", tmp_path / "mine_feed", now)
    demo.prepare(store_dir, feed_dir, now)  # but rebuilds its own


def test_live_demo_shows_an_alarm_once():
    from src.chronoscope.pilot import demo

    shown = []
    show = demo.console(shown.append)
    line = "UNVALIDATED ALERT 2026-03-01 10:00:{:02d} UTC {}: {} is outside your limits (6.8 to 8.4)"
    show("UNVALIDATED ALERT 2026-03-01 09:59:55 UTC batt_voltage: unusual change, 7.2 (mean of its last 5 samples)")
    for k in range(3):
        show("6 new samples")
        show(line.format(5 * k, "batt_voltage", 6.6 - k / 10))
    show(line.format(15, "bus_voltage", 6.1))
    show("report written: anomaly.html")
    assert [x.split(" UTC ")[-1].split(":")[0] for x in shown] == ["batt_voltage", "batt_voltage", "bus_voltage", "report written"]
    assert "6.6 is outside" in shown[1]


def test_alerts_newest_first(store):
    lines = ["UNVALIDATED ALERT 2026-03-01 10:00:00 UTC batt_voltage: 6.58 is outside your limits (6.8 to 8.4)",
             "something unreadable",
             "UNVALIDATED ALERT 2026-03-01 10:05:00 UTC mode: new state 'SAFE'"]
    c = TestClient(al.build_app(store, TOKEN))
    assert c.get("/alerts", headers=AUTH).json() == {"alerts": []}  # no alerts.log yet
    (store.root / "alerts.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert c.get("/alerts").status_code == 401
    got = c.get("/alerts", headers=AUTH).json()["alerts"]
    assert [(a["time"], a["channel"]) for a in got] == [("2026-03-01T10:05:00Z", "mode"),
                                                        ("2026-03-01T10:00:00Z", "batt_voltage")]
    assert got[1]["message"] == "6.58 is outside your limits (6.8 to 8.4)"


def test_package_download(store, monkeypatch):
    import io
    import zipfile

    monkeypatch.setattr(al, "now", lambda: pd.Timestamp("2026-03-20 12:00"))
    idx = pd.date_range("2026-03-01", periods=4000, freq="5min")
    v = pd.Series(1.0, index=idx)
    v[(idx >= "2026-03-10 10:00") & (idx < "2026-03-10 11:00")] = 9.0
    with store.writer():
        store.append({"v": v, "w": pd.Series(2.0, index=idx)})
        store.save()
    read_only = "fedcba9876543210"
    c = TestClient(al.build_app(store, TOKEN, read_token=read_only))
    body = {"time": "2026-03-10T10:00:00Z", "end": "2026-03-10T11:00:00Z"}
    assert c.post("/package", json=body, headers={"Authorization": f"Bearer {read_only}"}).status_code == 401
    res = c.post("/package", json=body, headers=AUTH)
    assert res.status_code == 200 and res.headers["content-type"] == "application/zip"
    assert res.headers["content-disposition"].startswith('attachment; filename="incident_')
    names = zipfile.ZipFile(io.BytesIO(res.content)).namelist()
    assert {"report.html", "ranking.json", "manifest.json"} <= set(names)
    assert c.post("/package", json={"end": "x"}, headers=AUTH).status_code == 400
