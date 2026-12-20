"""The alarm-to-answer loop: answers sent to Slack, webhooks, e-mail, Grafana, Yamcs; the alarm/answers API."""

import hashlib
import hmac
import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.chronoscope.pilot import alarms as al
from src.chronoscope.pilot import notify as nt
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store
from tests.unit.test_pilot_cli import AT, _csv

TOKEN = "0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class Posted:
    def __init__(self, status=200):
        self.calls, self.status = [], status

    def post(self, url, data=None, headers=None, timeout=None, allow_redirects=True, auth=None, verify=None):
        assert allow_redirects is False
        self.calls.append({"url": url, "body": json.loads(data), "headers": headers, "auth": auth, "verify": verify})
        return type("R", (), {"status_code": self.status, "text": "nope"})()


def _answer(**kw):
    a = {"satellite": "DemoSat", "anomaly_start": "2026-01-20T12:00:00Z", "anomaly_end": "2026-01-20T12:30:00Z",
         "summary": "Around then, 2 of 5 channels behaved unusually.", "status": "written",
         "top": [{"rank": 1, "channel": "c2", "score": 9.1, "unusual": True, "detail": "ranged 30 to 31"},
                 {"rank": 2, "channel": "mode", "score": 5.0, "unusual": True, "detail": "never seen before: SAFE"},
                 {"rank": 3, "channel": "c0", "score": 0.4, "unusual": False, "detail": "ranged -1 to 1"}],
         "report": "/x/anomaly_20260120T120000.html", "caveat": nt.CAVEAT, "sent_at": "2026-01-20T13:00:00Z"}
    return {**a, **kw}


def test_headline_names_only_unusual_channels():
    assert nt.headline(_answer()).endswith("Look first at: c2, mode")
    assert "no channel stood out" in nt.headline(_answer(top=[]))
    assert nt.CAVEAT in nt.text(_answer())


def test_slack(monkeypatch):
    monkeypatch.setenv("SLACK", "https://hooks.slack.com/services/T/B/x")
    s = Posted()
    nt.send_slack({"type": "slack", "url_env": "SLACK"}, _answer(), s)
    body = s.calls[0]["body"]
    assert s.calls[0]["url"].startswith("https://hooks.slack.com") and "c2, mode" in body["text"]
    assert nt.CAVEAT in json.dumps(body["blocks"])


def test_webhook_is_signed_and_verifiable(monkeypatch):
    monkeypatch.setenv("SEC", "s3cret")
    s = Posted()
    nt.send_webhook({"type": "webhook", "url": "https://ops.example.org/h", "secret_env": "SEC"}, _answer(), s)
    h = s.calls[0]["headers"]
    raw = json.dumps(s.calls[0]["body"], separators=(",", ":")).encode()
    want = "sha256=" + hmac.new(b"s3cret", h["X-ChronoScope-Timestamp"].encode() + b"." + raw,
                                hashlib.sha256).hexdigest()
    assert h["X-ChronoScope-Signature"] == want
    assert s.calls[0]["body"]["top"][0]["channel"] == "c2"


def test_secrets_need_https(monkeypatch):
    monkeypatch.setenv("SEC", "s3cret")
    with pytest.raises(PilotError, match="https"):
        nt.send_webhook({"type": "webhook", "url": "http://ops.example.org/h", "secret_env": "SEC"}, _answer(), Posted())
    nt.send_webhook({"type": "webhook", "url": "http://localhost:9/h", "secret_env": "SEC"}, _answer(), Posted())
    nt.send_webhook({"type": "webhook", "url": "http://ops.example.org/h"}, _answer(), Posted())  # no secret: allowed


def test_grafana_annotation(monkeypatch):
    monkeypatch.setenv("GT", "glsa_x")
    s = Posted()
    nt.send_grafana({"type": "grafana", "url": "https://g.example.org/", "token_env": "GT", "dashboard_uid": "abc"},
                    _answer(), s)
    c = s.calls[0]
    assert c["url"] == "https://g.example.org/api/annotations" and c["headers"]["Authorization"] == "Bearer glsa_x"
    assert c["body"]["time"] == pd.Timestamp("2026-01-20T12:00:00").value // 1_000_000
    assert c["body"]["dashboardUID"] == "abc" and "chronoscope" in c["body"]["tags"]


def test_yamcs_event():
    s = Posted()
    nt.send_yamcs({"type": "yamcs", "url": "http://localhost:8090", "instance": "my sim"}, _answer(), s)
    c = s.calls[0]
    assert c["url"] == "http://localhost:8090/api/archive/my%20sim/events"
    assert c["body"]["severity"] == "WARNING" and c["body"]["extra"]["top"] == "c2, mode, c0"


def test_email(tmp_path, monkeypatch):
    page = tmp_path / "r.html"
    page.write_text("<html>report</html>")
    monkeypatch.setenv("PW", "pw")

    class Smtp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def starttls(self, context):
            self.tls = True

        def login(self, u, p):
            self.who = (u, p)

        def send_message(self, m):
            self.m = m
    s = Smtp()
    nt.send_email({"type": "email", "host": "smtp.example.org", "from": "a@x", "to": ["b@x"], "user_env": "PW",
                   "password_env": "PW"}, _answer(report=str(page)), smtp=s)
    assert s.tls and s.who == ("pw", "pw") and "c2, mode" in s.m["Subject"]
    assert [p.get_filename() for p in s.m.iter_attachments()] == ["r.html"]
    with pytest.raises(PilotError, match="tls"):
        nt.send_email({"type": "email", "host": "smtp.example.org", "from": "a", "to": ["b"], "tls": "none",
                       "password_env": "PW"}, _answer(), smtp=s)


def test_email_login_refused_says_so(monkeypatch):
    import smtplib

    monkeypatch.setenv("SMTP_U", "ops")
    monkeypatch.setenv("SMTP_PW", "wrong")

    class Smtp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def starttls(self, context):
            pass

        def login(self, u, p):
            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Authentication credentials invalid")
    with pytest.raises(PilotError) as e:
        nt.send_email({"type": "email", "host": "smtp.example.org", "from": "a@x", "to": ["b@x"], "user_env": "SMTP_U",
                       "password_env": "SMTP_PW"}, _answer(), smtp=Smtp())
    assert str(e.value) == ("cannot send e-mail through smtp.example.org: the server refused the login (535 5.7.8 "
                            "Authentication credentials invalid): check the user name and password (environment "
                            "variables SMTP_U and SMTP_PW)")


def test_queue_retries_then_gives_up(tmp_path, monkeypatch):
    st = Store(tmp_path / "s", create=True)
    targets = [{"type": "webhook", "url": "https://ops.example.org/h"}]
    nt.enqueue(st, targets, _answer(sent_at=f"{pd.Timestamp.now('UTC'):%Y-%m-%dT%H:%M:%S}Z"))
    log = []
    assert nt.deliver(st, targets, Posted(500), log.append) == 0 and "will retry" in log[-1]
    assert len(json.loads((st.root / "notify_queue.json").read_text())) == 1
    ok = Posted()
    assert nt.deliver(st, targets, ok, log.append) == 1 and json.loads((st.root / "notify_queue.json").read_text()) == []
    nt.enqueue(st, targets, _answer(sent_at="2020-01-01T00:00:00Z"))
    nt.deliver(st, targets, Posted(500), log.append)
    assert "gave up" in log[-1] and '"failed"' in (st.root / "notify.log").read_text()


def test_config(tmp_path):
    p = tmp_path / "c.yaml"
    base = "source: {type: csv, path: t.csv, time_column: time}\n"
    p.write_text(base + "notify:\n  - {type: slack, url_env: S}\n  - {type: email, host: h, from: a, to: b}\n")
    c = load_config(p)
    assert c.notify[1]["to"] == ["b"]
    for bad, msg in [("notify: {type: slack}", "list"), ("notify: [{type: pager}]", "one of"),
                     ("notify: [{type: slack}]", "url_env"), ("notify: [{type: slack, url_env: S, x: 1}]", "unknown"),
                     ("notify: [{type: webhook}]", "url"), ("notify: [{type: yamcs, url: u, instance: i, severity: X}]",
                                                            "severity")]:
        p.write_text(base + bad + "\n")
        with pytest.raises(PilotError, match=msg):
            load_config(p)


def test_watch_sends_the_answer_once(tmp_path, monkeypatch):
    _csv(tmp_path / "t.csv")
    (tmp_path / "sat.yaml").write_text("name: DemoSat\nsource: {type: csv, path: t.csv, time_column: time}\n"
                                       "notify: [{type: webhook, url: 'https://ops.example.org/h'}]\n")
    cfg, st = load_config(tmp_path / "sat.yaml"), Store(tmp_path / "s", create=True)
    sent = Posted()
    import requests
    monkeypatch.setattr(requests, "Session", lambda: sent)
    w.mark(st, AT)
    w.watch(cfg, st, tmp_path / "out", cycles=3, sleep=lambda s: None, log=lambda *_: None)
    assert len(sent.calls) == 1
    a = sent.calls[0]["body"]
    assert {t["channel"] for t in a["top"][:2]} == {"c2", "mode"} and a["anomaly_start"] == "2026-01-20T12:00:00Z"
    assert len((st.root / "answers.jsonl").read_text().splitlines()) == 1


# -- API ---------------------------------------------------------------------- #

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(al, "now", lambda: pd.Timestamp("2026-03-01 12:00"))
    return Store(tmp_path / "s", create=True)


def test_generic_alarm_endpoint(store):
    c = TestClient(al.build_app(store, TOKEN))
    assert c.post("/alarm", json={"time": "2026-03-01T10:00:00Z"}).status_code == 401
    r = c.post("/alarm", json={"time": "2026-03-01T10:00:00Z", "end": "2026-03-01T11:00:00Z"}, headers=AUTH)
    assert r.json() == {"marked": ["2026-03-01 10:00:00"], "already_marked": False}
    assert w.marked(store) == [(pd.Timestamp("2026-03-01 10:00"), pd.Timestamp("2026-03-01 11:00"))]
    assert c.post("/alarm", json={"time": "2026-03-01T10:10:00Z"}, headers=AUTH).json()["already_marked"]
    for bad in ({"end": "x"}, {"time": "2025-01-01"}, {"time": "2026-03-01T10:00:00Z", "end": "2026-02-01"}, [1]):
        assert c.post("/alarm", json=bad, headers=AUTH).status_code == 400


def test_answers_endpoint(store):
    with open(store.root / "answers.jsonl", "w") as fh:
        fh.write(json.dumps(_answer(sent_at="2026-03-01T09:00:00Z")) + "\n")
        fh.write(json.dumps(_answer(sent_at="2026-03-01T11:00:00Z", report="C:\\r\\b.html")) + "\n")
    c = TestClient(al.build_app(store, TOKEN))
    assert c.get("/answers").status_code == 401
    got = c.get("/answers", headers=AUTH).json()["answers"]
    assert len(got) == 2 and got[0]["report"] == "anomaly_20260120T120000.html" and got[1]["report"] == "b.html"
    assert len(c.get("/answers", params={"since": "2026-03-01T10:00:00Z"}, headers=AUTH).json()["answers"]) == 1
