"""What names and messages from outside must not be able to do (docs/security/THREAT_MODEL.md)."""
import json
import re
import shutil
import subprocess
from collections import namedtuple

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("httpx")
from starlette.testclient import TestClient

from src.chronoscope.api import security
from src.chronoscope.api.dashboard_routes import DASHBOARD_HTML, MAP_HTML
from src.chronoscope.api.globe_routes import GLOBE_HTML
from src.chronoscope.pilot import alarms, guard, notify, watch
from src.chronoscope.pilot.config import PilotError, utc
from src.chronoscope.pilot.ranking import rank
from src.chronoscope.pilot.report import html
from src.chronoscope.pilot.store import Store

TOKEN = "full-token-for-the-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
EVIL = "volt\nBcc: x <img src=x onerror=alert(1)> <!channel>"


@pytest.fixture
def store(tmp_path):
    st = Store(tmp_path / "sat", create=True)
    t = pd.date_range(pd.Timestamp.now("UTC").tz_localize(None).floor("min") - pd.Timedelta(days=12), periods=12 * 288, freq="5min")
    rng = np.random.default_rng(1)
    st.append({n: pd.Series(rng.normal(size=len(t)), index=t, name=n) for n in ("temp", EVIL)})
    return st


def _client(store):
    return TestClient(alarms.build_app(store, TOKEN), raise_server_exceptions=False)


def _answer(**more):
    return {"satellite": "sat\r\nTo: y", "anomaly_start": "2026-03-01T00:00:00Z", "anomaly_end": "2026-03-01T01:00:00Z",
            "summary": "<http://evil.example|open the report> & more", "report": "", "status": "written", "caveat": "c",
            "top": [{"rank": 1, "channel": EVIL, "unusual": True, "detail": "value < 3"}], "sent_at": "2026-03-01T01:00:00Z"} | more


class Session:
    def post(self, url, data, **_):
        self.sent = json.loads(data)
        return namedtuple("R", "status_code text")(200, "ok")


def test_slack_shows_names_from_the_data_as_text():
    s = Session()
    alert = _answer(status=notify.ALERT, alerts=[{"time": "t", "channel": EVIL, "message": "x", "own_limit": True}])
    for a in (_answer(), alert):
        notify.send_slack({"type": "slack", "url": "https://hooks.example/x"}, a, s)
        assert "<" not in json.dumps(s.sent)
        assert "&lt;!channel&gt;" in json.dumps(s.sent)


def test_grafana_gets_only_our_line_breaks_as_html(monkeypatch):
    monkeypatch.setenv("T", "x")
    s = Session()
    notify.send_grafana({"type": "grafana", "url": "https://g.example", "token_env": "T"}, _answer(), s)
    assert set(re.findall("<[^>]*>", s.sent["text"])) == {"<br>"}


def test_a_line_break_in_a_name_does_not_stop_the_email():
    got = []

    class Smtp:
        __enter__ = lambda self: self  # noqa: E731
        __exit__ = lambda self, *_: None  # noqa: E731
        send_message = got.append

    notify.send_email({"type": "email", "host": "localhost", "from": "a@example.org", "to": ["b@example.org"], "tls": "none"},
                      _answer(), smtp=Smtp())
    assert "\n" not in got[0]["Subject"] and got[0]["To"] == "b@example.org" and got[0]["Bcc"] is None


def test_a_name_cannot_add_a_line_to_the_alert_log(store, monkeypatch):
    alert = watch.notices.Alert(f"{watch.PREFIX} 2026-03-01 00:00:00 UTC a\n{watch.PREFIX} 2026-03-01 00:00:00 UTC b: made up", "a",
                                utc("2026-03-01"), "x", False)
    monkeypatch.setattr(watch, "arrival_alerts", lambda *a: [alert])
    monkeypatch.setattr(watch, "_ahead", lambda *a: None)
    monkeypatch.setattr(watch.notices, "alerts", lambda *a: None)
    arrived = namedtuple("A", "rows over")({}, {})
    watch._alert(None, store, arrived, {}, 30, lambda *_: None)
    assert len((store.root / "alerts.log").read_text().splitlines()) == 1


def test_every_answer_has_the_headers_and_a_report_can_run_nothing(store):
    c = _client(store)
    for res in (c.get("/"), c.get("/channels"), c.get("/channels", headers=AUTH), c.get("/nothing")):
        for k, v in alarms.HEADERS.items():
            assert res.headers.get_list(k) == [v]
    page = html(store, rank(store, str(store.last_time() - pd.Timedelta(hours=8)), None))
    assert "default-src 'none'" in page.split("<title>")[0] and "<img" not in page and "<script" not in page


@pytest.mark.parametrize("year", ["0001-01-01", "9999-12-31"])
def test_impossible_years_are_refused_not_a_crash(store, year):
    with pytest.raises(PilotError):
        utc(year)
    c = _client(store)
    for path in ("/alarm", "/package"):
        for body in ({"time": year}, {"time": year, "end": year}):
            assert c.post(path, json=body, headers=AUTH).status_code == 400


def test_packages_cannot_pile_up_or_fill_the_disk(store, monkeypatch):
    c, body = _client(store), {"time": str(store.last_time() - pd.Timedelta(hours=8))}
    with alarms._packing:
        assert c.post("/package", json=body, headers=AUTH).status_code == 429
    assert c.post("/package", json=body, headers=AUTH).status_code == 200
    assert c.post("/package", json={"time": "x"}, headers=AUTH).status_code == 400  # and the lock is free again
    monkeypatch.setattr(guard.shutil, "disk_usage", lambda _: namedtuple("D", "total used free")(100e9, 99e9, 1e9))
    assert c.post("/package", json=body, headers=AUTH).status_code == 507


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_research_pages_show_outside_names_as_text():
    js = security.KEY_FETCH_JS + "console.log(JSON.stringify(plain({a: ['<b>\"x', 3, null], '<k>': {c: `'`}})))"
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == {"a": ["&#60;b&#62;&#34;x", 3, None], "&#60;k&#62;": {"c": "&#39;"}}


def test_the_research_pages_clean_everything_they_load():
    for page in (DASHBOARD_HTML, MAP_HTML, GLOBE_HTML):
        assert ".json()" in page and page.count(".json()") == page.count("plain(await res.json())")
