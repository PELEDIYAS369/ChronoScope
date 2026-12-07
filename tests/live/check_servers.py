"""
Real InfluxDB, Grafana and Yamcs servers against the pilot readers and alarm hookups. Started by
.github/workflows/pilot.yml; pytest does not collect it. Needs: InfluxDB 2 on :8086, Grafana on :3000 and Yamcs's
example simulation on :8090. The passwords are throwaway ones for those containers.

    python tests/live/check_servers.py influx|grafana|yamcs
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
        except (requests.RequestException, KeyError, ValueError) as e:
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


if __name__ == "__main__":
    try:
        {"influx": influx, "grafana": grafana, "yamcs": yamcs}[sys.argv[1]]()
        say("OK")
    except BaseException:
        say(traceback.format_exc(), level="error")
        raise
