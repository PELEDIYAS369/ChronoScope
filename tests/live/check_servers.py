"""
Real InfluxDB, Grafana, Yamcs, TimescaleDB, Kafka, MQTT and mail servers against the pilot readers, alarm hookups
and 'pilot try'. Started by .github/workflows/pilot.yml; pytest does not collect it. Needs: InfluxDB 2 over HTTPS
on :8086 (or InfluxDB 1.8 with logins, influx1; or InfluxDB 3 Core over HTTPS on :8181 with the admin token
I3_TOKEN, a query file limit of 50 and a snapshot after every WAL file, influx3), Grafana on :3000, Yamcs's
example simulation on :8090
(yamcs-login: with tests/live/servers/yamcs), TimescaleDB on :5432 with TLS and tests/live/servers/pg_hba.conf,
Kafka with tests/live/servers/kafka.properties, Mosquitto with tests/live/servers/mosquitto.conf, Mailpit on :1025
(SMTP, STARTTLS required, a login) and :8025 (its API). Certificates: tests/certs.py in CERTS (default
/tmp/certs). The passwords are throwaway ones for those containers.

    python tests/live/check_servers.py influx|influx1|influx3|grafana|yamcs|yamcs-login|timescale|kafka|mqtt|email|...

dashboard: Grafana 12 with the Infinity plugin and integrations/grafana provisioned (see pilot.yml), started with
CHRONOSCOPE_URL=http://127.0.0.1:8787 and CHRONOSCOPE_READ_TOKEN=live-test-read-token.
openmct: needs node with playwright and Chromium, and OPENMCT_DIST = the dist folder of the openmct npm package.
"""

import contextlib
import io
import json
import os
import re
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
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.alarms import yamcs_alarms
from src.chronoscope.pilot.cli import main
from src.chronoscope.pilot.store import Store

TMP = Path(tempfile.mkdtemp())
CERTS = Path(os.environ.get("CERTS", "/tmp/certs"))
CA, CLIENT = str(CERTS / "ca.pem"), {"cert_file": str(CERTS / "client.pem"), "key_file": str(CERTS / "client.key")}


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


def refused(what, pattern):
    """what() must fail with a PilotError that matches pattern; returns the message."""
    try:
        what()
    except PilotError as e:
        say("refused as expected:", e)
        assert re.search(pattern, str(e)), str(e)
        return str(e)
    raise AssertionError(f"not refused (expected {pattern!r})")


def ran(*args, code=0):
    """A pilot command, as a team would type it; returns what it printed."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        got = main(list(args))
    out = buf.getvalue()
    say(f"pilot {args[0]}:", out)
    assert got == code, out
    return out


def tried(path, *more, code=0):
    """'pilot try' on a mapping file, as a team would run it first; returns what it printed."""
    return ran("try", "--config", str(path), *more, code=code)


def influx():
    """InfluxDB 2 over HTTPS, its certificate signed by the team's own authority (source.ca_file)."""
    os.environ["TOK"] = "live-test-token"
    auth = {"Authorization": "Token live-test-token"}
    wait(lambda: requests.get("https://localhost:8086/health", timeout=5, verify=CA).json()["status"] == "pass")
    end = pd.Timestamp.now("UTC").floor("5min")
    idx = pd.date_range(end - pd.Timedelta(days=20), end, freq="5min")
    at = idx[-60]
    rng, lines = np.random.default_rng(0), []
    for t in idx:
        bad = t >= at
        lines.append(f"eps volt={7 + rng.normal() / 10 - 3 * bad:.4f},temp={20 + rng.normal():.3f} {int(t.timestamp())}")
        lines.append(f'obc mode="{"SAFE" if bad else "NOMINAL"}",count={rng.integers(9)}i,ok=true {int(t.timestamp())}')
    for i in range(0, len(lines), 5000):
        r = requests.post("https://localhost:8086/api/v2/write", params={"org": "o", "bucket": "b", "precision": "s"},
                          data="\n".join(lines[i:i + 5000]).encode(), headers=auth, timeout=60, verify=CA)
        assert r.status_code == 204, r.text
    cfg = TMP / "i.yaml"
    cfg.write_text("name: Live\nsource: {type: influxdb, url: 'https://localhost:8086', org: o, bucket: b, "
                   f"measurements: [eps, obc], token_env: TOK, ca_file: '{CA}', start: '{idx[0].isoformat()}'}}\n")
    assert main(["ingest", "--store", str(TMP / "i"), "--config", str(cfg)]) == 0
    st = Store(TMP / "i")
    kinds = {c: (st.load(c)[0], len(st.load(c)[1])) for c in st.channels}
    say(kinds)
    assert kinds["eps.volt"] == ("numeric", len(idx)) and kinds["obc.mode"] == ("status", len(idx)), kinds
    from src.chronoscope.pilot.ranking import rank
    top = [x.channel for x in rank(st, at).ranked[:2]]
    assert set(top) == {"eps.volt", "obc.mode"}, top
    out = tried(cfg)
    assert re.search(r"OK    source    InfluxDB 2\.7\.\d+ at https://localhost:8086", out) and "of 5 channels" in out
    src = {"url": "https://localhost:8086", "org": "o", "bucket": "b", "measurements": ["eps"], "token_env": "TOK"}
    a, b = idx[-2], idx[-1]
    first, last = idx[0].tz_localize(None), idx[-1].tz_localize(None) + pd.Timedelta(minutes=1)
    refused(lambda: list(so.fetch_influxdb({**src, "ca_file": CA, "bucket": "bb"}, first, last)),
            r"has no bucket bb in organisation o \(it has: b; did you mean b\?\)")
    refused(lambda: list(so.fetch_influxdb({**src, "ca_file": CA, "org": "oo"}, first, last)), "has no organisation oo")
    # InfluxQL through the version 1 API, as for InfluxDB 1 and 3: InfluxDB 2 answers for a bucket as a database
    v1 = {"url": "https://localhost:8086", "version": 1, "database": "b", "measurements": ["eps"], "token_env": "TOK",
          "ca_file": CA}
    got = sum(len(x) for batch in so.fetch_influxdb(v1, first, last) for c, x in batch.items() if c == "eps.volt")
    say("eps.volt read as InfluxQL from bucket b:", got)
    assert got == len(idx), got
    refused(lambda: list(so.fetch_influxdb(src, a, b)), r"not trusted .*set source\.ca_file")
    refused(lambda: list(so.fetch_influxdb({**src, "ca_file": str(CERTS / "other-ca.pem")}, a, b)), "not trusted")
    # the certificate names localhost, 127.0.0.1 and ::1, so another address of this computer is refused
    refused(lambda: list(so.fetch_influxdb({**src, "url": "https://127.0.0.2:8086", "ca_file": CA}, a, b)),
            "certificate is for another name")


def influx1():
    """InfluxDB 1.8 with logins on: ChronoScope reads as a user that may only read."""
    base, admin = "http://localhost:8086", ("admin", "live-test-admin-password")
    # The image first runs a set-up server on 127.0.0.1:8086 only (users, database), then stops it and starts the
    # real one on every address: a write in between is refused. Only the real one answers on 127.0.0.2.
    wait(lambda: requests.get("http://127.0.0.2:8086/ping", timeout=5).status_code == 204)
    wait(lambda: requests.get(f"{base}/query", params={"q": "SHOW DATABASES"}, auth=admin, timeout=5).json()
         ["results"][0]["series"][0]["values"])
    idx, at, rows = _sample_data()
    lines = []
    for t, v, temp, mode in rows:
        lines.append(f"eps,sat=SAT1 volt={v},temp={temp} {int(t.timestamp())}")
        lines.append(f'obc,sat=SAT1 mode="{mode}" {int(t.timestamp())}')
    for i in range(0, len(lines), 5000):
        r = requests.post(f"{base}/write", params={"db": "sat", "precision": "s"}, auth=admin, timeout=60,
                          data="\n".join(lines[i:i + 5000]).encode())
        assert r.status_code == 204, r.text
    os.environ.update(INFLUX_USER="reader", INFLUX_PASSWORD="live-test-read-password")
    cfg = TMP / "i1.yaml"
    cfg.write_text(f"name: Live\nsource: {{type: influxdb, version: 1, url: '{base}', database: sat, "
                   "measurements: [eps, obc], channel_tags: [sat], user_env: INFLUX_USER, password_env: INFLUX_PASSWORD, "
                   f"start: '{idx[0].isoformat()}', chunk_days: 7}}\n")
    assert main(["ingest", "--store", str(TMP / "i1"), "--config", str(cfg)]) == 0
    _check_store(TMP / "i1", at, len(idx), ("eps.volt.SAT1", "eps.temp.SAT1", "obc.mode.SAT1"))
    out = tried(cfg)
    assert "OK    source    InfluxDB 1.8." in out and "of 3 channels" in out, out
    src = {"url": base, "version": 1, "database": "sat", "measurements": ["eps"], "user_env": "INFLUX_USER",
           "password_env": "INFLUX_PASSWORD"}
    refused(lambda: list(so.fetch_influxdb({**src, "database": "sta"}, idx[-2], idx[-1])),
            r"has no database sta that this login may read \(it may read: sat; did you mean sat\?\)")
    # the mapping file of an InfluxDB 2 (Flux) on InfluxDB 1.8, whose Flux is off unless the team turned it on
    os.environ["FLUX_TOKEN"] = "reader:live-test-read-password"  # InfluxDB 1.8's Flux token: user:password
    flux = {"url": base, "org": "o", "bucket": "sat/autogen", "measurements": ["eps"], "token_env": "FLUX_TOKEN"}
    refused(lambda: list(so.fetch_influxdb(flux, idx[-2], idx[-1])),
            r"runs InfluxDB 1\.8\.\d+, with Flux turned off: set source\.version: 1 and source\.database")
    os.environ["INFLUX_PASSWORD"] = "not-the-password"
    refused(lambda: list(so.fetch_influxdb(src, idx[-2], idx[-1])), r"refused access \(401\)")
    # the reader may read but not write
    r = requests.post(f"{base}/write", params={"db": "sat"}, auth=("reader", "live-test-read-password"),
                      data=b"eps volt=1", timeout=30)
    say("write as reader:", r.status_code, r.text[:200])
    assert r.status_code == 403, r.status_code


I3_TOKEN = "apiv3_live-test-token"  # the throwaway admin token pilot.yml gives InfluxDB 3 (Core has no read-only ones)


def influx3():
    """
    InfluxDB 3 Core over HTTPS (the team's own authority), read with InfluxQL. 20 days of history in 10-minute files,
    more than its query file limit lets one request read: the reader must narrow its windows by itself.
    """
    base, auth = "https://localhost:8181", {"Authorization": f"Bearer {I3_TOKEN}"}
    os.environ["I3_TOKEN"] = I3_TOKEN
    wait(lambda: requests.get(f"{base}/health", headers=auth, timeout=5, verify=CA).status_code == 200)
    say("server:", requests.get(f"{base}/ping", headers=auth, timeout=5, verify=CA).text)
    idx, at, rows = _sample_data()
    lines = []
    for t, v, temp, mode in rows:
        lines.append(f"eps,sat=SAT1 volt={v},temp={temp} {int(t.timestamp())}")
        lines.append(f'obc,sat=SAT1 mode="{mode}" {int(t.timestamp())}')
    for i in range(0, len(lines), 5000):
        r = requests.post(f"{base}/api/v3/write_lp", params={"db": "sat", "precision": "second"}, headers=auth,
                          data="\n".join(lines[i:i + 5000]).encode(), timeout=60, verify=CA)
        assert r.status_code == 204, r.text

    def in_files():
        """Another write makes the server put the history in Parquet files; then 2 days are more than one request."""
        requests.post(f"{base}/api/v3/write_lp", params={"db": "beat", "precision": "second"}, headers=auth,
                      data=f"beat n=1i {int(time.time())}".encode(), timeout=30, verify=CA)
        q = "SELECT * FROM eps WHERE time >= now() - 2d"
        r = requests.get(f"{base}/query", params={"db": "sat", "q": q}, headers=auth, timeout=30, verify=CA)
        return "file limit" in r.text and r.text
    say("2 days in one request:", wait(in_files, seconds=300)[:300])
    cfg = TMP / "i3.yaml"
    cfg.write_text(f"name: Live\nsource: {{type: influxdb, version: 3, url: '{base}', database: sat, "
                   f"measurements: [eps, obc], channel_tags: [sat], token_env: I3_TOKEN, ca_file: '{CA}', "
                   f"start: '{idx[0].isoformat()}'}}\n")
    out = ran("ingest", "--store", str(TMP / "i3"), "--config", str(cfg))
    assert "refused 1-day requests (Query would scan" in out and "windows instead" in out, out
    _check_store(TMP / "i3", at, len(idx), ("eps.volt.SAT1", "eps.temp.SAT1", "obc.mode.SAT1"))
    so._ACCEPTED.clear()  # as a new run of the command would start
    out = tried(cfg)
    assert re.search(r"OK    source    InfluxDB 3\.\d+\.\d+ Core at https://localhost:8181", out), out
    assert "of 3 channels" in out and "avoids the refusals" in out, out
    src = {"url": base, "version": 3, "database": "sat", "measurements": ["eps"], "token_env": "I3_TOKEN",
           "ca_file": CA}
    a, b = idx[-2], idx[-1]
    refused(lambda: list(so.fetch_influxdb({**src, "database": "sta"}, a, b)),
            r"has no database sta \(it has: .*sat.*; did you mean sat\?\)")
    flux = {"url": base, "org": "o", "bucket": "sat", "measurements": ["eps"], "token_env": "I3_TOKEN", "ca_file": CA}
    refused(lambda: list(so.fetch_influxdb(flux, a, b)),
            r"runs InfluxDB 3\.\S+ Core, which reads InfluxQL, not Flux: set source\.version: 3 and source\.database")
    _, path = _cfg("i3-typo", {"type": "influxdb", **src, "measurements": ["eps", "obcc"], "start": idx[0].isoformat()})
    out = tried(path, code=1)
    assert "source.measurements names obcc, which database sat does not have (did you mean obc?)" in out, out
    refused(lambda: list(so.fetch_influxdb({k: v for k, v in src.items() if k != "ca_file"}, a, b)),
            r"not trusted .*set source\.ca_file")
    os.environ["I3_TOKEN"] = "apiv3_not-the-token"
    refused(lambda: list(so.fetch_influxdb(src, a, b)), r"refused access \(401\)")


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


def an_alert(satellite):
    """A live alert as 'pilot watch' queues it for the targets with send: [limits] (notices.py)."""
    from src.chronoscope.pilot import notices
    st = Store(TMP / f"alert-{satellite}", create=True)
    st.meta["name"] = satellite
    t = so.now()
    return notices._message(st, "alert", t, t, "1 channel outside what your team allows.", notices.OWN_LIMIT, alerts=[
        {"time": notices._z(t), "channel": "bus_volt", "message": "5.1 is outside your limits (6 to 9)", "own_limit": True}])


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
        # pilot try --send-test: a signed test message to the webhook, an annotation tagged "test" in Grafana
        tried(d / "sat.yaml", "--send-test")
        hook = wait(lambda: [g for g in got if g[1].get("status") == "test"], 30)
        assert hook[0][2]["X-ChronoScope-Signature"].startswith("sha256=") and hook[0][1]["top"] == []
        notes = wait(lambda: requests.get(f"{api}/api/annotations", params={"tags": "test"}, auth=login,
                                          timeout=10).json(), 30)
        say("test annotation:", notes[0]["tags"], notes[0]["text"][:200])
        assert notes[0]["text"].startswith("ChronoScope test") and "chronoscope" in notes[0]["tags"]
        from src.chronoscope.pilot import notify as nt
        nt.send_grafana({"type": "grafana", "url": api, "token_env": "GRAFANA_TOKEN"}, an_alert("LoopSat"), requests.Session())
        notes = wait(lambda: requests.get(f"{api}/api/annotations", params={"tags": "alert"}, auth=login,
                                          timeout=10).json(), 30)
        say("alert annotation:", notes[0]["text"][:200])
        assert "LoopSat: bus_volt" in notes[0]["text"] and "5.1 is outside your limits" in notes[0]["text"]
    finally:
        listener.terminate()
        watcher.terminate()
        srv.shutdown()


def yamcs(login=False):
    """Yamcs's example simulation; login: with its security on, ChronoScope logs in as a user that may only read
    parameters and alarms and write events (tests/live/servers/yamcs)."""
    base = "http://localhost:8090"
    admin = ("admin", "live-test-admin-password") if login else None
    creds = {"user_env": "YAMCS_USER", "password_env": "YAMCS_PASSWORD"} if login else {}
    os.environ.update(YAMCS_USER="reader", YAMCS_PASSWORD="live-test-read-password")
    say("Yamcs", wait(lambda: requests.get(f"{base}/api", auth=admin, timeout=5).json()).get("yamcsVersion"))
    inst = wait(lambda: [i["name"] for i in requests.get(f"{base}/api/instances", auth=admin, timeout=5).json()
                         ["instances"] if i.get("state") == "RUNNING"])[0]
    names = [p["qualifiedName"] for p in requests.get(f"{base}/api/mdb/{inst}/parameters", params={"limit": 500},
                                                      auth=admin, timeout=30).json()["parameters"]]
    names = [n for n in names if n.startswith("/YSS/SIMULATOR/")]
    say(inst, len(names), names[:5])
    src = {"type": "yamcs", "url": base, "instance": inst, "parameters": names[:60], "alarms": "WATCH", **creds}
    now = so.now()
    refused(lambda: list(so.fetch_yamcs({**src, "parameters": [names[0][:-2]]}, now, now)),
            f"has no parameter {names[0][:-2]} \\(did you mean /YSS/SIMULATOR/")
    refused(lambda: list(so.fetch_yamcs({**src, "instance": inst + "x"}, now, now)),
            f"has no instance {inst}x \\(it has: .*did you mean {inst}\\?\\)")
    start = pd.Timestamp.now("UTC").tz_localize(None) - pd.Timedelta(hours=1)

    def got():
        n = {}
        for batch in so.fetch_yamcs(src, start, so.now() + pd.Timedelta(minutes=1)):
            for c, s in batch.items():
                n[c] = n.get(c, 0) + len(s)
        return n if sum(n.values()) > 1200 else None

    n = wait(got, 300)
    say("samples", sum(n.values()), "from", len(n), "parameters", list(n.items())[:8])
    raw = wait(lambda: requests.get(f"{base}/api/archive/{inst}/alarms", auth=admin, timeout=10).json().get("alarms"),
               200)
    say("alarm as sent:", json.dumps(raw[0])[:700])
    found = yamcs_alarms(src, start, so.now() + pd.Timedelta(minutes=1))
    say("alarms read:", found[:3])
    assert found
    # through the command line, as a team would
    cfg = TMP / "y.yaml"
    login_yaml = "".join(f", {k}: {v}" for k, v in creds.items())
    cfg.write_text(f"name: Yamcs\nsource: {{type: yamcs, url: '{base}', instance: {inst}, parameters: {json.dumps(list(n)[:8])}, "
                   f"start: '{start.isoformat()}', alarms: WATCH{login_yaml}}}\n")
    assert main(["watch", "--store", str(TMP / "y"), "--config", str(cfg), "--cycles", "1"]) == 0
    assert w.marked(Store(TMP / "y")), "the alarm was not marked"
    # the answer goes back into Yamcs as an event
    from src.chronoscope.pilot import notify as nt
    nt.send_yamcs({"type": "yamcs", "url": base, "instance": inst, **creds}, {
        "satellite": "Live", "anomaly_start": start.isoformat() + "Z", "anomaly_end": start.isoformat() + "Z",
        "summary": "test", "status": "written", "report": "r.html", "caveat": nt.CAVEAT, "sent_at": "",
        "top": [{"rank": 1, "channel": "/YSS/SIMULATOR/BatteryVoltage2", "unusual": True, "detail": "x"}]},
        requests.Session())
    ev = wait(lambda: [e for e in requests.get(f"{base}/api/archive/{inst}/events", params={"source": "ChronoScope"},
                                               auth=admin, timeout=10).json().get("events", [])], 60)
    say("Yamcs event:", json.dumps(ev[0])[:400])
    assert "BatteryVoltage2" in ev[0]["message"]
    # pilot try: a sample of the same parameters, and a test event that does not look like an alarm
    path = TMP / "y-try.json"
    path.write_text(json.dumps({"name": "Live", "notify": [{"type": "yamcs", "url": base, "instance": inst, **creds}],
                                "source": {"type": "yamcs", "url": base, "instance": inst, "parameters": list(n)[:8],
                                           "start": start.isoformat(), **creds}}))
    assert f"OK    source    Yamcs at {base}, instance {inst}" in tried(path, "--send-test")
    test = wait(lambda: [e for e in requests.get(f"{base}/api/archive/{inst}/events", params={"source": "ChronoScope"},
                                                 auth=admin, timeout=10).json().get("events", [])
                         if e["message"].startswith("ChronoScope test")], 60)
    say("test event:", json.dumps(test[0])[:400])
    assert test[0]["severity"] == "INFO", test[0]
    nt.send_yamcs({"type": "yamcs", "url": base, "instance": inst, **creds}, an_alert("Live"), requests.Session())
    alert = wait(lambda: [e for e in requests.get(f"{base}/api/archive/{inst}/events", params={"source": "ChronoScope"},
                                                  auth=admin, timeout=10).json().get("events", [])
                          if e["message"].startswith("ChronoScope limit alert")], 60)
    say("alert event:", json.dumps(alert[0])[:400])
    assert "bus_volt" in alert[0]["message"] and alert[0]["severity"] == "WARNING"
    if login:
        one = {**src, "parameters": names[:1]}
        refused(lambda: list(so.fetch_yamcs({k: v for k, v in one.items() if k not in creds}, start, so.now())),
                r"refused access \(401\)")
        os.environ["YAMCS_PASSWORD"] = "not-the-password"
        refused(lambda: list(so.fetch_yamcs(one, start, so.now())), r"refused access \(401\)")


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


def _cfg(name, source):
    """A mapping file for source, read by the same loader as the command line; returns (config, its path)."""
    from src.chronoscope.pilot.config import load_config

    path = TMP / f"{name}.json"
    path.write_text(json.dumps({"name": "Live", "source": source}))
    return load_config(path), path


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
    # TLS (tests/live/servers/pg_hba.conf): "reader" logs in with a password, "chronoscope" with its certificate
    conn.run("CREATE ROLE reader LOGIN PASSWORD 'live-test-read-password'")
    conn.run("CREATE ROLE chronoscope LOGIN")
    conn.run("GRANT SELECT ON hk TO reader, chronoscope")
    os.environ["PGREADER"] = "live-test-read-password"
    reader = {"user": "reader", "password_env": "PGREADER"}
    for who, login in (("reader", reader), ("chronoscope", {"user": "chronoscope", **CLIENT})):
        _, path = _cfg(f"pg-{who}", {"type": "postgres", "host": "localhost", "database": "postgres", "table": "hk",
                                     "time_column": "time", "start": idx[0].isoformat(), "chunk_days": 7,
                                     "tls": True, "ca_file": CA, **login})
        assert main(["ingest", "--store", str(TMP / f"pg-{who}"), "--config", str(path)]) == 0
        _check_store(TMP / f"pg-{who}", at, len(idx))
    out = tried(path)  # the client certificate's mapping file
    assert "OK    source    PostgreSQL table hk on localhost" in out and "of 3 channels" in out
    db = {"host": "localhost", "database": "postgres"}
    c = _connect_postgres({**db, "user": "chronoscope", "tls": True, "ca_file": CA, **CLIENT})
    seen = c.run("SELECT ssl, version, client_dn FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
    say("as the server saw it:", seen)
    assert seen[0][0] is True and "chronoscope" in seen[0][2], seen
    # the server refuses a login without TLS ...
    try:
        pg8000.native.Connection("reader", host="localhost", database="postgres", password="live-test-read-password",
                                 ssl_context=False)
        raise AssertionError("the server let a login in without TLS")
    except pg8000.exceptions.DatabaseError as e:
        say("without TLS, refused as expected:", e.args[0].get("M"))
        assert "no encryption" in e.args[0].get("M", "")
    # ... and without tls: true, pg8000 still encrypts when the server offers it, without checking the certificate
    seen = _connect_postgres({**db, **reader}).run("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
    assert seen[0][0] is True, seen
    refused(lambda: _connect_postgres({**db, **reader, "tls": True}), r"not trusted .*set source\.ca_file")
    refused(lambda: _connect_postgres({**db, **reader, "host": "127.0.0.2", "tls": True, "ca_file": CA}),
            "certificate is for another name")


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
    # SCRAM logins over TLS on 9093, client certificates on 9095 (tests/live/servers/kafka.properties)
    r = subprocess.run(["docker", "exec", "srv", "/opt/kafka/bin/kafka-configs.sh", "--bootstrap-server",
                        "localhost:9092", "--alter", "--add-config", "SCRAM-SHA-512=[password=live-test-read-password]",
                        "--entity-type", "users", "--entity-name", "reader"], capture_output=True, text=True)
    say("SCRAM user:", r.returncode, r.stdout[-300:], r.stderr[-300:])
    assert r.returncode == 0
    time.sleep(5)
    os.environ.update(KAFKA_USER="reader", KAFKA_PASSWORD="live-test-read-password")
    scram = {"servers": ["localhost:9093"], "user_env": "KAFKA_USER", "password_env": "KAFKA_PASSWORD"}
    mtls = {"servers": ["localhost:9095"], **CLIENT}
    paths = {}
    for name, login in (("scram", scram), ("mtls", mtls)):
        _, paths[name] = _cfg(f"k-{name}", {"type": "kafka", "topics": ["sat1.hk"], "group": name, "idle_seconds": 10,
                                            "tls": True, "ca_file": CA, **login})
        assert main(["ingest", "--store", str(TMP / f"k-{name}"), "--config", str(paths[name])]) == 0
        st = Store(TMP / f"k-{name}")
        say(name, {c: len(st.load(c)[1]) for c in st.channels})
        assert len(st.load("volt")[1]) == len(idx) + 1 and len(st.load("mode")[1]) == len(idx)
    # pilot try reads the last messages without the consumer group: the next import still gets all that is new
    for i in range(5):
        prod.send("sat1.hk", json.dumps({"time": (idx[-1] + pd.Timedelta(minutes=10 + i)).isoformat() + "Z",
                                         "volt": 7.5}).encode())
    prod.flush()
    out = tried(paths["scram"])
    assert "OK    source    Kafka topic sat1.hk (" in out and "nothing is committed" in out, out
    got = run(load_config(paths["scram"]), Store(TMP / "k-scram"), log=say)
    assert got["new"] == 5, got
    from src.chronoscope.pilot.streams import KafkaStream

    def connect(name, **source):
        cfg, _ = _cfg(name, {"type": "kafka", "topics": ["sat1.hk"], "tls": True, **source})
        KafkaStream(cfg).close()
    refused(lambda: connect("k-nocert", servers=["localhost:9095"], ca_file=CA), "client certificate .*trust")
    refused(lambda: connect("k-noca", **scram), r"not trusted .*set source\.ca_file")
    os.environ["KAFKA_PASSWORD"] = "not-the-password"
    refused(lambda: connect("k-wrong", **scram, ca_file=CA), "check the user and password")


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
    # pilot try listens with its own client and a clean session: what waits for cs-live stays queued for it
    from src.chronoscope.pilot import streams as sm

    for s in sm._MQTT.values():  # cs-live goes away, as between two runs
        s.close()
    sm._MQTT.clear()
    stamp = (idx[-1] + pd.Timedelta(hours=2)).isoformat() + "Z"
    pub.publish("sat1/beacon", json.dumps({"time": stamp, "up": 1}), qos=1, retain=True).wait_for_publish(10)
    for i in range(1, 51):
        pub.publish("sat1/eps", json.dumps({"time": (idx[-1] + pd.Timedelta(hours=3, minutes=i)).isoformat() + "Z",
                                            "volt": 7}), qos=1).wait_for_publish(10)
    out = tried(cfg, "--seconds", "5")
    assert "OK    source    MQTT broker localhost, topics sat1/#: 1 message in 5 s" in out, out
    assert main(["ingest", "--store", str(TMP / "m"), "--config", str(cfg)]) == 0
    st = Store(TMP / "m")
    say("after pilot try and a third round:", {c: len(st.load(c)[1]) for c in st.channels})
    assert len(st.load("sat1/eps/volt")[1]) == len(idx) + 150 and len(st.load("sat1/beacon/up")[1]) == 1
    # TLS: user name and password on 8883, client certificate on 8884 (tests/live/servers/mosquitto.conf)
    from src.chronoscope.pilot.streams import MqttStream

    os.environ.update(MQTT_USER="reader", MQTT_PASSWORD="live-test-read-password")
    password = {"port": 8883, "user_env": "MQTT_USER", "password_env": "MQTT_PASSWORD"}
    cert = {"port": 8884, **CLIENT}

    def stream(name, **source):
        cfg, _ = _cfg(name, {"type": "mqtt", "host": "localhost", "topics": ["sat1/#"], "client_id": name,
                             "tls": True, "listen_seconds": 3, "topic_in_name": True, **source})
        return MqttStream(cfg)
    for name, login in (("m-password", password), ("m-cert", cert)):
        s = stream(name, ca_file=CA, **login)
        try:
            time.sleep(1)  # subscribed
            stamp = (idx[-1] + pd.Timedelta(hours=1)).isoformat() + "Z"
            pub.publish("sat1/eps", json.dumps({"time": stamp, "volt": 7.25}), qos=1).wait_for_publish(10)
            got = next(s.batches())
            say(name, {c: list(v) for c, v in got.items()})
            assert list(got["sat1/eps/volt"]) == [7.25], got
        finally:
            s.close()
    refused(lambda: stream("m-nocert", port=8884, ca_file=CA), "client certificate .*trust")
    refused(lambda: stream("m-noca", **password), r"not trusted .*set source\.ca_file")
    refused(lambda: stream("m-name", **password, ca_file=CA, host="127.0.0.2"), "certificate is for another name")
    os.environ["MQTT_PASSWORD"] = "not-the-password"
    refused(lambda: stream("m-wrong", **password, ca_file=CA), "did not accept the connection")


def email():
    """E-mail through a real SMTP server (Mailpit): STARTTLS required, a login, the team's own authority."""
    from src.chronoscope.pilot import notify as nt
    from src.chronoscope.pilot.config import load_config
    from src.chronoscope.pilot.ranking import rank
    from src.chronoscope.pilot.report import write_report

    api = "http://localhost:8025/api/v1"
    wait(lambda: requests.get(f"{api}/messages", timeout=5).json()["messages"] is not None)
    os.environ.update(MAIL_USER="chronoscope", MAIL_PASSWORD="live-test-mail-password")
    target = {"type": "email", "host": "localhost", "port": 1025, "from": "chronoscope@example.org",
              "to": ["ops@example.org"], "user_env": "MAIL_USER", "password_env": "MAIL_PASSWORD", "ca_file": CA}
    idx, at, rows = _sample_data()
    d = TMP / "mail"
    d.mkdir()
    pd.DataFrame(rows, columns=["time", "volt", "temp", "mode"]).to_csv(d / "hk.csv", index=False)
    path = d / "sat.json"
    path.write_text(json.dumps({"name": "MailSat", "source": {"type": "csv", "path": "hk.csv", "time_column": "time"},
                                "notify": [target]}))

    def inbox():
        return requests.get(f"{api}/messages", timeout=10).json()["messages"]
    # a test message first, as a team would send one before going live
    tried(path, "--send-test")
    m = wait(inbox, 30)[0]
    say("test message:", json.dumps(m)[:600])
    assert m["Subject"] == "ChronoScope test: answers about MailSat anomalies will arrive here", m
    assert m["Username"] == "chronoscope" and m["To"][0]["Address"] == "ops@example.org" and m["Attachments"] == 0
    # a real answer with its report attached, through the queue that 'pilot watch' sends from
    assert main(["ingest", "--store", str(d / "s"), "--config", str(path)]) == 0
    st, cfg = Store(d / "s"), load_config(path)
    r = rank(st, at)
    _, page = write_report(st, r, d / "reports")
    nt.enqueue(st, cfg.notify, nt.answer(st, r, page), log=say)
    assert nt.deliver(st, cfg.notify, log=say) == 1
    m = wait(lambda: [x for x in inbox() if "Look first at" in x["Subject"]], 30)[0]
    full = requests.get(f"{api}/message/{m['ID']}", timeout=10).json()
    say("answer:", full["Subject"], [a["FileName"] for a in full["Attachments"]], full["Username"])
    assert "volt" in full["Subject"] and "mode" in full["Subject"] and nt.CAVEAT in full["Text"]
    assert [a["FileName"] for a in full["Attachments"]] == [page.name]
    # a live alert, from a sample outside the team's limits to the mailbox
    more = json.loads(path.read_text())
    more["channels"], more["notify"] = {"limits": {"volt": [-1000, 1000]}}, [{**target, "send": ["limits", "problems"]}]
    last = pd.Timestamp(st.last_time()) + pd.Timedelta(minutes=1)
    pd.DataFrame([[str(last), 5000.0, None, None]], columns=["time", "volt", "temp", "mode"]).to_csv(d / "late.csv", index=False)
    more["source"]["path"] = "*.csv"
    path.write_text(json.dumps(more))
    assert main(["watch", "--store", str(d / "s"), "--config", str(path), "--cycles", "1"]) == 0
    m = wait(lambda: [x for x in inbox() if "limit alert" in x["Subject"]], 30)[0]
    say("alert:", m["Subject"])
    assert m["Subject"] == "ChronoScope limit alert: MailSat: volt" and m["Attachments"] == 0
    # refusals, explained
    test = nt.test_answer("MailSat")
    refused(lambda: nt.send_email({k: v for k, v in target.items() if k != "ca_file"}, test),
            r"not trusted .*set notify email\.ca_file")
    os.environ["MAIL_PASSWORD"] = "not-the-password"
    refused(lambda: nt.send_email(target, test), "refused the login .*MAIL_USER and MAIL_PASSWORD")
    assert "notify[0]" in tried(path, "--send-test", code=1)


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
        {"influx": influx, "influx1": influx1, "influx3": influx3, "grafana": grafana, "yamcs": yamcs,
         "yamcs-login": lambda: yamcs(login=True), "timescale": timescale, "kafka": kafka, "mqtt": mqtt,
         "email": email, "dashboard": dashboard, "openmct": openmct}[sys.argv[1]]()
        say("OK")
    except BaseException:
        say(traceback.format_exc(), level="error")
        raise
