"""
Real InfluxDB, Grafana, Yamcs, TimescaleDB, Kafka and MQTT servers against the pilot readers and alarm hookups.
Started by .github/workflows/pilot.yml; pytest does not collect it. Needs: InfluxDB 2 on :8086, Grafana on :3000,
Yamcs's example simulation on :8090, TimescaleDB on :5432, Kafka on :9092, Mosquitto on :1883. The passwords are
throwaway ones for those containers.

    python tests/live/check_servers.py influx|grafana|yamcs|timescale|kafka|mqtt|dashboard|openmct

dashboard: Grafana 12 with the Infinity plugin and integrations/grafana provisioned (see pilot.yml), started with
CHRONOSCOPE_URL=http://127.0.0.1:8787 and CHRONOSCOPE_READ_TOKEN=live-test-read-token.
openmct: needs node with playwright and Chromium, and OPENMCT_DIST = the dist folder of the openmct npm package.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from src.chronoscope.pilot import sources as so
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.alarms import yamcs_alarms
from src.chronoscope.pilot.cli import main
from src.chronoscope.pilot.store import Store

TMP = Path(tempfile.mkdtemp())


def say(*words, level="notice"):
    """Print as a GitHub annotation, which can be read without signing in."""
    text = " ".join(map(str, words)).replace("%", "%25").replace(chr(10), "%0A")
    print(f"::{level}::{text[-3500:]}", flush=True)


def wait(what, seconds=180):
    """Call until it returns something true."""
    end, last = time.time() + seconds, None
    while time.time() < end:
        try:
            got = what()
            if got:
                return got
        except Exception as e:  # servers refuse connections in many ways while they start
            last = e
        time.sleep(3)
    raise SystemExit(f"timed out: {last}")


def influx():
    os.environ["TOK"] = "live-test-token"
    auth = {"Authorization": "Token live-test-token"}
    wait(lambda: requests.get("http://localhost:8086/health", timeout=5).json()["status"] == "pass")
    end = pd.Timestamp.now("UTC").floor("5min")
    idx = pd.date_range(end - pd.Timedelta(days=20), end, freq="5min")
    at = idx[-60]
    rng, lines = np.random.default_rng(0), []
    for t in idx:
        bad = t >= at
        lines.append(f"eps volt={7 + rng.normal() / 10 - 3 * bad:.4f},temp={20 + rng.normal():.3f} {int(t.timestamp())}")
        lines.append(f'obc mode="{"SAFE" if bad else "NOMINAL"}",count={rng.integers(9)}i,ok=true {int(t.timestamp())}')
    for i in range(0, len(lines), 5000):
        r = requests.post("http://localhost:8086/api/v2/write", params={"org": "o", "bucket": "b", "precision": "s"},
                          data="\n".join(lines[i:i + 5000]).encode(), headers=auth, timeout=60)
        assert r.status_code == 204, r.text
    cfg = TMP / "i.yaml"
    cfg.write_text("name: Live\nsource: {type: influxdb, url: 'http://localhost:8086', org: o, bucket: b, "
                   f"measurements: [eps, obc], token_env: TOK, start: '{idx[0].isoformat()}'}}\n")
    assert main(["ingest", "--store", str(TMP / "i"), "--config", str(cfg)]) == 0
    st = Store(TMP / "i")
    kinds = {c: (st.load(c)[0], len(st.load(c)[1])) for c in st.channels}
    say(kinds)
    assert kinds["eps.volt"] == ("numeric", len(idx)) and kinds["obc.mode"] == ("status", len(idx)), kinds
    from src.chronoscope.pilot.ranking import rank
    top = [x.channel for x in rank(st, at).ranked[:2]]
    assert set(top) == {"eps.volt", "obc.mode"}, top


def grafana():
    token = "live-test-hook-token"
    Store(TMP / "g", create=True).save()
    p = subprocess.Popen([sys.executable, "-m", "src.chronoscope.cli", "pilot", "listen", "--store", str(TMP / "g")],
                         env={**os.environ, "CHRONOSCOPE_HOOK_TOKEN": token})
    try:
        api, login = "http://localhost:3000", ("admin", "admin")
        say("Grafana", wait(lambda: requests.get(f"{api}/api/health", timeout=5).json())["version"])
        wait(lambda: requests.post("http://localhost:8787/grafana", timeout=5).status_code == 401)
        point = {"name": "chronoscope", "type": "webhook", "settings": {
            "url": "http://localhost:8787/grafana", "httpMethod": "POST",
            "authorization_scheme": "Bearer", "authorization_credentials": token}}
        alert = {"annotations": {}, "labels": {"alertname": "Battery low"}}
        body = {"alert": alert, "receivers": [{"name": "chronoscope", "grafana_managed_receiver_configs": [
            {**point, "uid": "", "disableResolveMessage": False, "secureSettings": {}}]}]}
        r = requests.post(f"{api}/api/alertmanager/grafana/config/api/v1/receivers/test", json=body, auth=login, timeout=60)
        say(r.status_code, json.dumps(r.json())[:600])
        wait(lambda: w.marked(Store(TMP / "g")), 30)
        say("marked", w.marked(Store(TMP / "g")))
    finally:
        p.terminate()
    answer_loop(api, login, token)


def answer_loop(api, login, token):
    """Alarm to answer, end to end: Grafana alert -> pilot listen -> pilot watch -> webhook + Grafana annotation."""
    import http.server
    import threading

    got = []

    class Hook(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append((time.time(), json.loads(body), dict(self.headers)))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 8799), Hook)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    sa = requests.post(f"{api}/api/serviceaccounts", json={"name": "chronoscope", "role": "Editor"}, auth=login,
                       timeout=30).json()
    os.environ["GRAFANA_TOKEN"] = requests.post(f"{api}/api/serviceaccounts/{sa['id']}/tokens",
                                                json={"name": "t"}, auth=login, timeout=30).json()["key"]
    os.environ["HOOK_SECRET"] = "live-test-hook-secret"
    # 20 days of invented telemetry around 'now', since a Grafana test alert starts now
    now_ = pd.Timestamp.now("UTC").tz_localize(None).floor("min")
    idx = pd.date_range(now_ - pd.Timedelta(days=20), now_ + pd.Timedelta(hours=1), freq="5min")
    rng = np.random.default_rng(3)
    df = pd.DataFrame({f"c{k}": rng.normal(size=len(idx)).round(4) for k in range(4)}, index=idx)
    df["mode"] = "NOMINAL"
    hit = (idx >= now_ - pd.Timedelta(minutes=5)) & (idx <= now_ + pd.Timedelta(minutes=20))
    df.loc[hit, "c2"] += 30
    df.loc[hit, "mode"] = "SAFE"
    d = TMP / "loop"
    d.mkdir()
    df.to_csv(d / "t.csv", index_label="time")
    (d / "sat.yaml").write_text(
        "name: LoopSat\nsource: {type: csv, path: t.csv, time_column: time}\nnotify:\n"
        "  - {type: webhook, url: 'http://127.0.0.1:8799/answer', secret_env: HOOK_SECRET}\n"
        f"  - {{type: grafana, url: '{api}', token_env: GRAFANA_TOKEN}}\n")
    env = {**os.environ, "CHRONOSCOPE_HOOK_TOKEN": token}
    cli = [sys.executable, "-m", "src.chronoscope.cli", "pilot"]
    assert subprocess.run(cli + ["ingest", "--store", str(d / "s"), "--config", str(d / "sat.yaml")], env=env).returncode == 0
    listener = subprocess.Popen(cli + ["listen", "--store", str(d / "s")], env=env)
    watcher = subprocess.Popen(cli + ["watch", "--store", str(d / "s"), "--config", str(d / "sat.yaml"),
                                      "--interval", "10"], env=env)
    try:
        wait(lambda: requests.post("http://localhost:8787/grafana", timeout=5).status_code == 401)
        point = {"name": "chronoscope", "type": "webhook", "settings": {
            "url": "http://localhost:8787/grafana", "httpMethod": "POST",
            "authorization_scheme": "Bearer", "authorization_credentials": token}}
        body = {"alert": {"annotations": {}, "labels": {"alertname": "Battery low"}}, "receivers": [
            {"name": "chronoscope", "grafana_managed_receiver_configs": [
                {**point, "uid": "", "disableResolveMessage": False, "secureSettings": {}}]}]}
        fired = time.time()
        r = requests.post(f"{api}/api/alertmanager/grafana/config/api/v1/receivers/test", json=body, auth=login,
                          timeout=60)
        assert r.status_code == 200, r.text
        wait(lambda: got, 180)
        at, answer, headers = got[0]
        say(f"alarm to answer: {at - fired:.1f} s (watch round every 10 s)")
        say("answer:", json.dumps(answer)[:600])
        assert {t["channel"] for t in answer["top"][:2]} == {"c2", "mode"}, answer["top"]
        assert headers["X-ChronoScope-Signature"].startswith("sha256=")
        notes = wait(lambda: requests.get(f"{api}/api/annotations", params={"tags": "chronoscope"}, auth=login,
                                          timeout=10).json(), 60)
        say("Grafana annotation:", notes[0]["text"][:200])
        assert "c2" in notes[0]["text"]
        a = requests.get("http://localhost:8787/answers", headers={"Authorization": f"Bearer {token}"}, timeout=10)
        assert a.json()["answers"][0]["top"][0]["channel"] in ("c2", "mode")
    finally:
        listener.terminate()
        watcher.terminate()
        srv.shutdown()


def yamcs():
    base = "http://localhost:8090"
    say("Yamcs", wait(lambda: requests.get(f"{base}/api", timeout=5).json()).get("yamcsVersion"))
    inst = wait(lambda: [i["name"] for i in requests.get(f"{base}/api/instances", timeout=5).json()["instances"]
                         if i.get("state") == "RUNNING"])[0]
    names = [p["qualifiedName"] for p in requests.get(f"{base}/api/mdb/{inst}/parameters", params={"limit": 500},
                                                      timeout=30).json()["parameters"]]
    names = [n for n in names if n.startswith("/YSS/SIMULATOR/")]
    say(inst, len(names), names[:5])
    src = {"type": "yamcs", "url": base, "instance": inst, "parameters": names[:60], "alarms": "WATCH"}
    start = pd.Timestamp.now("UTC").tz_localize(None) - pd.Timedelta(hours=1)

    def got():
        n = {}
        for batch in so.fetch_yamcs(src, start, so.now() + pd.Timedelta(minutes=1)):
            for c, s in batch.items():
                n[c] = n.get(c, 0) + len(s)
        return n if sum(n.values()) > 1200 else None

    n = wait(got, 300)
    say("samples", sum(n.values()), "from", len(n), "parameters", list(n.items())[:8])
    raw = wait(lambda: requests.get(f"{base}/api/archive/{inst}/alarms", timeout=10).json().get("alarms"), 200)
    say("alarm as sent:", json.dumps(raw[0])[:700])
    found = yamcs_alarms(src, start, so.now() + pd.Timedelta(minutes=1))
    say("alarms read:", found[:3])
    assert found
    # through the command line, as a team would
    cfg = TMP / "y.yaml"
    cfg.write_text(f"name: Yamcs\nsource: {{type: yamcs, url: '{base}', instance: {inst}, parameters: {json.dumps(list(n)[:8])}, "
                   f"start: '{start.isoformat()}', alarms: WATCH}}\n")
    assert main(["watch", "--store", str(TMP / "y"), "--config", str(cfg), "--cycles", "1"]) == 0
    assert w.marked(Store(TMP / "y")), "the alarm was not marked"
    # the answer goes back into Yamcs as an event
    from src.chronoscope.pilot import notify as nt
    nt.send_yamcs({"type": "yamcs", "url": base, "instance": inst}, {
        "satellite": "Live", "anomaly_start": start.isoformat() + "Z", "anomaly_end": start.isoformat() + "Z",
        "summary": "test", "status": "written", "report": "r.html", "caveat": nt.CAVEAT, "sent_at": "",
        "top": [{"rank": 1, "channel": "/YSS/SIMULATOR/BatteryVoltage2", "unusual": True, "detail": "x"}]},
        requests.Session())
    ev = wait(lambda: [e for e in requests.get(f"{base}/api/archive/{inst}/events", params={"source": "ChronoScope"},
                                               timeout=10).json().get("events", [])], 60)
    say("Yamcs event:", json.dumps(ev[0])[:400])
    assert "BatteryVoltage2" in ev[0]["message"]


def _sample_data():
    """20 days every 5 minutes; the battery drops and the mode goes SAFE for the last 5 hours."""
    end = pd.Timestamp.now("UTC").tz_localize(None).floor("5min")
    idx = pd.date_range(end - pd.Timedelta(days=20), end, freq="5min")
    at = idx[-60]
    rng = np.random.default_rng(0)
    rows = [(t, round(7 + rng.normal() / 10 - 3 * (t >= at), 4), round(20 + rng.normal(), 3),
             "SAFE" if t >= at else "NOMINAL") for t in idx]
    return idx, at, rows


def _check_store(path, at, n, names=("volt", "temp", "mode")):
    from src.chronoscope.pilot.ranking import rank

    st = Store(path)
    kinds = {c: (st.load(c)[0], len(st.load(c)[1])) for c in st.channels}
    say(kinds)
    assert kinds[names[0]] == ("numeric", n) and kinds[names[2]] == ("status", n), kinds
    top = [x.channel for x in rank(st, at).ranked[:2]]
    say("top 2 at the anomaly:", top)
    assert set(top) == {names[0], names[2]}, top


def timescale():
    import pg8000.native

    os.environ["PGPW"] = "live-test-password"
    conn = wait(lambda: pg8000.native.Connection("postgres", password="live-test-password", database="postgres"))
    say("server:", conn.run("SELECT version()")[0][0][:80],
        "timescaledb", conn.run("SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'"))
    conn.run("CREATE TABLE hk (time timestamptz NOT NULL, volt double precision, temp real, mode text)")
    conn.run("SELECT create_hypertable('hk', 'time')")
    conn.run("CREATE TABLE hk_long (time timestamptz NOT NULL, sat text, name text, value double precision)")
    conn.run("SELECT create_hypertable('hk_long', 'time')")
    idx, at, rows = _sample_data()
    for t, v, temp, mode in rows:
        conn.run("INSERT INTO hk VALUES (:t, :v, :p, :m)", t=t.tz_localize("UTC").to_pydatetime(), v=v, p=temp, m=mode)
    for t, v, _, _ in rows[:500]:
        for sat in ("SAT1", "SAT2"):
            conn.run("INSERT INTO hk_long VALUES (:t, :s, 'volt', :v)", t=t.to_pydatetime(), s=sat, v=v)
    cfg = TMP / "pg.yaml"
    cfg.write_text("name: Live\nsource: {type: postgres, host: localhost, database: postgres, user: postgres, "
                   f"password_env: PGPW, table: hk, time_column: time, start: '{idx[0].isoformat()}', chunk_days: 7}}\n")
    assert main(["ingest", "--store", str(TMP / "pg"), "--config", str(cfg)]) == 0
    _check_store(TMP / "pg", at, len(idx))
    cfg.write_text("name: Long\nsource: {type: postgres, host: localhost, database: postgres, user: postgres, "
                   "password_env: PGPW, table: public.hk_long, time_column: time, layout: long, "
                   "channel_column: [sat, name], value_column: value, filter: {sat: SAT2}, "
                   f"start: '{idx[0].isoformat()}'}}\n")
    assert main(["ingest", "--store", str(TMP / "pgl"), "--config", str(cfg)]) == 0
    st = Store(TMP / "pgl")
    assert st.channels == ["SAT2.volt"] and len(st.load("SAT2.volt")[1]) == 500, st.channels
    # the reader's session cannot write
    from src.chronoscope.pilot.streams import _connect_postgres
    ro = _connect_postgres({"host": "localhost", "database": "postgres", "user": "postgres", "password_env": "PGPW"})
    try:
        ro.run("INSERT INTO hk VALUES (now(), 1, 1, 'x')")
        raise AssertionError("the read-only session could write")
    except pg8000.exceptions.DatabaseError as e:
        say("write refused as expected:", str(e)[:120])


def _power_packet(coarse, volt_raw, seq):
    """A 'Power' packet of tests/unit/data/testsat.xtce.xml (APID 100), without pytest's test helpers."""
    bits = (f"{coarse:032b}{32768:016b}{volt_raw:012b}{(-5) & 0xFFF:012b}{150:08b}{1:04b}{1:04b}")
    n = len(bits) // 8
    head = f"{0:03b}{0:01b}{1:01b}{100:011b}{3:02b}{seq:014b}{n - 1:016b}"
    return int(head + bits, 2).to_bytes(6 + n, "big")


def kafka():
    from kafka import KafkaProducer

    prod = wait(lambda: KafkaProducer(bootstrap_servers="localhost:9092"), 120)
    idx, at, rows = _sample_data()
    for t, v, temp, mode in rows:
        prod.send("sat1.hk", json.dumps({"time": t.isoformat() + "Z", "volt": v, "eps": {"temp": temp},
                                         "mode": mode}).encode())
    prod.flush()
    cfg = TMP / "k.yaml"
    cfg.write_text("name: Live\nsource: {type: kafka, servers: ['localhost:9092'], topics: [sat1.hk], "
                   "idle_seconds: 10}\n")
    assert main(["ingest", "--store", str(TMP / "k"), "--config", str(cfg)]) == 0
    _check_store(TMP / "k", at, len(idx), ("volt", "eps.temp", "mode"))
    # our place was committed: a second round reads nothing again, then only what is new
    before = sum(len(Store(TMP / "k").load(c)[1]) for c in Store(TMP / "k").channels)
    prod.send("sat1.hk", json.dumps({"time": (idx[-1] + pd.Timedelta(minutes=5)).isoformat() + "Z", "volt": 7}).encode())
    prod.flush()
    from src.chronoscope.pilot.config import load_config
    from src.chronoscope.pilot.sources import ingest as run
    out = run(load_config(cfg), Store(TMP / "k"), log=say)
    assert out["new"] == 1, out
    after = sum(len(Store(TMP / "k").load(c)[1]) for c in Store(TMP / "k").channels)
    assert after == before + 1
    # raw CCSDS packets as messages
    xtce = Path(__file__).resolve().parents[1] / "unit" / "data" / "testsat.xtce.xml"
    for i in range(20):
        prod.send("sat1.packets", _power_packet(800_000_000 + i, 500 + i, i))
    prod.flush()
    cfg.write_text("name: Packets\nsource: {type: kafka, servers: ['localhost:9092'], topics: [sat1.packets], "
                   f"group: packets, idle_seconds: 10, format: ccsds, xtce: '{xtce}', "
                   "time: {epoch: '2000-01-01T12:00:00Z', parts: {COARSE: 1, FINE: 0.0000152587890625}}}\n")
    assert main(["ingest", "--store", str(TMP / "kp"), "--config", str(cfg)]) == 0
    assert len(Store(TMP / "kp").load("batt_v")[1]) == 20


def mqtt():
    import paho.mqtt.client as paho

    pub = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id="live-publisher")
    wait(lambda: pub.connect("localhost", 1883) == 0 or True)
    pub.loop_start()
    cfg = TMP / "m.yaml"
    cfg.write_text("name: Live\nsource: {type: mqtt, host: localhost, topics: ['sat1/#'], client_id: cs-live, "
                   "listen_seconds: 60, topic_in_name: true}\n")
    p = subprocess.Popen([sys.executable, "-m", "src.chronoscope.cli", "pilot", "ingest", "--store", str(TMP / "m"),
                          "--config", str(cfg)])
    time.sleep(8)  # ChronoScope connects and subscribes
    idx, at, rows = _sample_data()
    sent = []
    for t, v, temp, mode in rows:
        sent.append(pub.publish("sat1/eps", json.dumps({"time": t.isoformat() + "Z", "volt": v, "temp": temp}), qos=1))
        sent.append(pub.publish("sat1/obc", json.dumps({"time": t.isoformat() + "Z", "mode": mode}), qos=1))
    for m in sent:
        m.wait_for_publish(30)
    say("published", len(sent), "messages")
    assert p.wait(180) == 0
    _check_store(TMP / "m", at, len(idx), ("sat1/eps/volt", "sat1/eps/temp", "sat1/obc/mode"))
    # persistent session: what is published while ChronoScope is away waits at the broker
    for i in range(1, 101):
        pub.publish("sat1/eps", json.dumps({"time": (idx[-1] + pd.Timedelta(minutes=i)).isoformat() + "Z",
                                            "volt": 7}), qos=1).wait_for_publish(10)
    cfg.write_text(cfg.read_text().replace("listen_seconds: 60", "listen_seconds: 5"))
    assert main(["ingest", "--store", str(TMP / "m"), "--config", str(cfg)]) == 0
    n = len(Store(TMP / "m").load("sat1/eps/volt")[1])
    say("after the second round:", n)
    assert n == len(idx) + 100, n


def _fleet_sats(root, n=3, hit=(0, 1)):
    """Small invented stores, c2 and mode changed at AT on the satellites in hit."""
    at = pd.Timestamp("2026-01-20 12:00")
    stores = []
    for i in range(n):
        d = root / f"SAT-{i}"
        d.mkdir(parents=True)
        idx = pd.date_range("2026-01-01", periods=288 * 20, freq="5min")
        rng = np.random.default_rng(i + 1)
        df = pd.DataFrame({f"c{k}": rng.normal(size=len(idx)).round(4) for k in range(4)}, index=idx)
        df["mode"] = "NOMINAL"
        if i in hit:
            df.loc[at:at + pd.Timedelta(minutes=20), "c2"] += 30
            df.loc[at:at + pd.Timedelta(minutes=20), "mode"] = "SAFE"
        df.to_csv(d / "t.csv", index_label="time")
        (d / "sat.yaml").write_text(f"name: SAT-{i}\nsource: {{type: csv, path: t.csv, time_column: time}}\n")
        assert main(["ingest", "--store", str(d / "s"), "--config", str(d / "sat.yaml")]) == 0
        stores.append(d / "s")
    return stores, at


def _demo_answers():
    """Three invented satellites, two answers and a fleet view; returns (store that holds the answers, fleet.json)."""
    from src.chronoscope.pilot.notify import answer
    from src.chronoscope.pilot.ranking import rank
    from src.chronoscope.pilot.report import write_report

    stores, at = _fleet_sats(TMP / "fleet")
    for s in stores[:2]:
        st = Store(s)
        r = rank(st, at)
        _, page = write_report(st, r, s / "reports")
        with open(stores[0] / "answers.jsonl", "a") as fh:
            fh.write(json.dumps(answer(st, r, page)) + "\n")
    assert main(["fleet", "--stores", *map(str, stores), "--time", f"{at}Z", "--out", str(TMP / "fl")]) == 0
    return stores, TMP / "fl" / "fleet.json"


def dashboard():
    """The shipped Grafana dashboard reads real answers and a real fleet view through the Infinity plugin."""
    token, api, login = "live-test-hook-token", "http://localhost:3000", ("admin", "admin")
    stores, _ = _demo_answers()
    p = subprocess.Popen([sys.executable, "-m", "src.chronoscope.cli", "pilot", "listen", "--store", str(stores[0]),
                          "--fleet", str(TMP / "fl" / "fleet.json")],
                         env={**os.environ, "CHRONOSCOPE_HOOK_TOKEN": token, "CHRONOSCOPE_READ_TOKEN": "live-test-read-token"})
    try:
        say("Grafana", wait(lambda: requests.get(f"{api}/api/health", timeout=5).json())["version"])
        wait(lambda: requests.get("http://localhost:8787/answers", timeout=5).status_code == 401)
        plugin = wait(lambda: requests.get(f"{api}/api/plugins/yesoreyeram-infinity-datasource/settings", auth=login,
                                           timeout=10).json()["info"]["version"])
        say("Infinity plugin", plugin)
        dash = wait(lambda: requests.get(f"{api}/api/dashboards/uid/chronoscope-answers", auth=login,
                                         timeout=10).json()["dashboard"])
        frames = {}
        for panel in dash["panels"]:
            for t in panel.get("targets", []):
                r = requests.post(f"{api}/api/ds/query", auth=login, timeout=30,
                                  json={"queries": [t], "from": "now-7d", "to": "now"})
                assert r.status_code == 200, r.text[:500]
                f = r.json()["results"]["A"]["frames"][0]
                names = [x["name"] for x in f["schema"]["fields"]]
                frames[panel["title"]] = [dict(zip(names, row)) for row in zip(*f["data"]["values"])]
        say("Latest answers:", json.dumps(frames["Latest answers"])[:800])
        say("Fleet:", json.dumps(frames["Fleet"])[:800])
        assert len(frames["Latest answers"]) == 2
        assert all(set(row["Look first at"].split(", ")) == {"c2", "mode"} for row in frames["Latest answers"])
        out = sorted(row["Satellite"] for row in frames["Fleet"] if row["Stands out"])
        assert out == ["SAT-0", "SAT-1"], frames["Fleet"]
        # the same query through a data source with a wrong token must fail, not show stale or empty data
        bad = requests.post(f"{api}/api/datasources", auth=login, timeout=30, json={
            "name": "wrong token", "type": "yesoreyeram-infinity-datasource", "access": "proxy",
            "url": "http://127.0.0.1:8787", "jsonData": {"auth_method": "bearerToken",
                                                       "allowedHosts": ["http://127.0.0.1:8787"]},
            "secureJsonData": {"bearerToken": "not-the-token-at-all"}}).json()
        q = dict(dash["panels"][1]["targets"][0], datasource={"type": "yesoreyeram-infinity-datasource",
                                                              "uid": bad["datasource"]["uid"]})
        r = requests.post(f"{api}/api/ds/query", auth=login, timeout=30, json={"queries": [q], "from": "now-7d", "to": "now"})
        res = r.json()["results"]["A"]
        say("wrong token:", r.status_code, json.dumps(res)[:300])
        assert r.status_code != 200 or "error" in res, res
    finally:
        p.terminate()


def openmct():
    """The Open MCT plugin in a real Open MCT page (OPENMCT_DIST = its dist folder) in Chromium."""
    import functools
    import http.server
    import shutil
    import threading

    stores, fleet_json = _demo_answers()
    site = TMP / "site"
    shutil.copytree(os.environ["OPENMCT_DIST"], site / "openmct")
    here = Path(__file__).resolve().parents[2] / "integrations" / "openmct"
    shutil.copy(here / "chronoscope-plugin.js", site)
    page = (here / "example.html").read_text().replace("https://chronoscope.ops.local:8787", "http://127.0.0.1:8787")
    origin, write_token, read_token = "http://127.0.0.1:8080", "live-test-hook-token", "live-test-read-token"
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8080), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    say("Open MCT", json.loads((Path(os.environ["OPENMCT_DIST"]).parent / "package.json").read_text())["version"])

    def run(token, origins):
        (site / "index.html").write_text(page.replace("PUT-THE-READ-ONLY-TOKEN-HERE", token))
        cmd = [sys.executable, "-m", "src.chronoscope.cli", "pilot", "listen", "--store", str(stores[0]),
               "--fleet", str(fleet_json)] + [x for o in origins for x in ("--allow-origin", o)]
        p = subprocess.Popen(cmd, env={**os.environ, "CHRONOSCOPE_HOOK_TOKEN": write_token,
                                       "CHRONOSCOPE_READ_TOKEN": read_token})
        try:
            wait(lambda: requests.get("http://localhost:8787/answers", timeout=5).status_code == 401)
            js = Path(__file__).with_name("check_openmct.js")
            r = subprocess.run(["node", str(js), f"{origin}/index.html"], capture_output=True, text=True, timeout=180,
                               check=False)
            assert r.returncode == 0, r.stderr[-2000:]
            return json.loads(r.stdout.strip().splitlines()[-1])
        finally:
            p.terminate()
            p.wait()

    try:
        good = run(read_token, [origin])
        say("answers view:", json.dumps(good["answers"]["rows"])[:600])
        say("fleet view:", json.dumps(good["fleet"]["rows"])[:600])
        assert len(good["answers"]["rows"]) == 2 and all(r[3] == "mode, c2" or set(r[3].split(", ")) == {"mode", "c2"}
                                                         for r in good["answers"]["rows"])
        assert sorted(r[0] for r in good["fleet"]["rows"] if r[1] == "stands out") == ["SAT-0", "SAT-1"]
        assert good["fleet"]["standing_out"] == 2 and "Not the cause" in good["fleet"]["text"]
        assert not good["errors"], good["errors"]
        no_cors = run(read_token, [])
        say("without --allow-origin:", no_cors["answers"]["text"][-300:])
        assert not no_cors["answers"]["rows"] and "Failed to fetch" in no_cors["answers"]["text"]
        wrong = run("not-the-token-at-all", [origin])
        say("wrong token:", wrong["answers"]["text"][-300:])
        assert not wrong["answers"]["rows"] and "401 (check the token)" in wrong["answers"]["text"]
    finally:
        srv.shutdown()


if __name__ == "__main__":
    try:
        {"influx": influx, "grafana": grafana, "yamcs": yamcs, "timescale": timescale, "kafka": kafka,
         "mqtt": mqtt, "dashboard": dashboard,
         "openmct": openmct}[sys.argv[1]]()
        say("OK")
    except BaseException:
        say(traceback.format_exc(), level="error")
        raise
