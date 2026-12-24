"""
Send each new report's answer to where the team already looks: Slack, e-mail, any webhook, a Grafana
annotation, a Yamcs event. Set in the mapping file:

    notify:
      - {type: slack, url_env: SLACK_WEBHOOK_URL}
      - {type: webhook, url: https://ops.example.org/hook, secret_env: HOOK_SECRET}
      - {type: email, host: smtp.example.org, port: 587, from: chronoscope@example.org,
         to: [ops@example.org], user_env: SMTP_USER, password_env: SMTP_PASSWORD}
      - {type: grafana, url: https://grafana.example.org, token_env: GRAFANA_TOKEN}
      - {type: yamcs, url: https://yamcs.example.org, instance: myproject, token_env: YAMCS_TOKEN}

Each target gets what its ``send`` lists: ``answers`` (the default), ``limits``, ``unvalidated`` and ``problems``
(``notices.py``). ``pilot watch`` sends an answer when it writes (or rewrites) a report. A message that cannot be delivered,
whatever the reason, waits in STORE/notify_queue.json and is tried again every round, for up to a day;
messages already delivered are never sent again because a later one failed. ``pilot try --send-test`` sends
each target a test message first (webhook status "test", a Grafana annotation tagged "test", a Yamcs event
of severity INFO), so that a wrong address or password shows up before an anomaly does.

Every message says what the ranking is: channels that behaved unusually, not the cause. Webhook messages
carry an HMAC-SHA256 signature of the body (header X-ChronoScope-Signature: sha256=...) when secret_env is set.
URLs with a secret in them (Slack) come from environment variables; secrets are refused over plain http
except to this computer, and redirects are not followed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import smtplib
import time
from email.message import EmailMessage
from html import escape
from pathlib import Path
from urllib.parse import quote, urlparse

import pandas as pd

from src.chronoscope.pilot import tls
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.state import append_line, read_json, write_json
from src.chronoscope.pilot.store import Store

GIVE_UP = pd.Timedelta(days=1)
EARLY = "early"  # the status of an answer from the first minutes; the full one follows
CAVEAT = "These are the channels that behaved unusually, not the cause."
ALERT, PROBLEM, SOLVED = "alert", "problem", "solved"  # the statuses of the messages in notices.py
SEND = ("answers", "limits", "unvalidated", "problems")
MOST = 20  # alerts written out in one message
LOCAL = ("localhost", "127.0.0.1", "::1")
KEYS = {  # ca_file: the team's own certificate authority (pilot/tls.py)
    "slack": {"url_env"},
    "webhook": {"url", "url_env", "secret_env", "token_env", "ca_file"},
    "email": {"host", "port", "from", "to", "user_env", "password_env", "tls", "ca_file", "attach_report"},
    "grafana": {"url", "token_env", "ca_file", "dashboard_uid", "tags"},
    "yamcs": {"url", "instance", "token_env", "user_env", "password_env", "ca_file", "severity"},
}
NEEDED = {"slack": {"url_env"}, "webhook": set(), "email": {"host", "from", "to"}, "grafana": {"url", "token_env"},
          "yamcs": {"url", "instance"}}


def check_config(targets) -> list[dict]:
    if targets is None:
        return []
    if not isinstance(targets, list):
        raise PilotError("notify must be a list, e.g. - {type: slack, url_env: SLACK_WEBHOOK_URL}")
    for i, t in enumerate(targets):
        where = f"notify[{i}]"
        if not isinstance(t, dict) or t.get("type") not in KEYS:
            raise PilotError(f"{where}.type must be one of {', '.join(KEYS)}")
        extra = set(t) - KEYS[t["type"]] - {"type", "name", "send"}
        if extra:
            raise PilotError(f"unknown setting in {where}: {', '.join(sorted(extra))}")
        missing = NEEDED[t["type"]] - set(t)
        if missing:
            raise PilotError(f"{where} needs: {', '.join(sorted(missing))}")
        if isinstance(t.get("send"), str):
            t["send"] = [t["send"]]
        send = t.get("send", ["answers"])
        if not isinstance(send, list) or not send or any(x not in SEND for x in send):
            raise PilotError(f"{where}.send must list one or more of {', '.join(SEND)}")
        if t["type"] == "webhook" and not ({"url", "url_env"} & set(t)):
            raise PilotError(f"{where} needs url or url_env")
        if t["type"] == "email":
            if isinstance(t["to"], str):
                t["to"] = [t["to"]]
            if t.get("tls", "starttls") not in ("starttls", "ssl", "none"):
                raise PilotError(f"{where}.tls must be starttls, ssl or none")
        if t["type"] == "yamcs" and t.get("severity", "WARNING") not in ("INFO", "WATCH", "WARNING", "DISTRESS",
                                                                         "CRITICAL", "SEVERE"):
            raise PilotError(f"{where}.severity must be a Yamcs event severity, e.g. WARNING")
    return targets


def wants(t: dict, kind: str) -> bool:
    return kind in t.get("send", ["answers"])


def wanted(targets: list[dict], kind: str) -> bool:
    """Whether any target asks for messages of this kind."""
    return any(wants(t, kind) for t in targets)


# --------------------------------------------------------------------------- #
# The answer
# --------------------------------------------------------------------------- #


def answer(store: Store, res, page: Path, why: str = "written") -> dict:
    """What every message is made from; plain data, so it can wait in the queue."""
    from src.chronoscope.pilot.report import summary

    top = [{"rank": i + 1, "channel": x.channel, "score": round(float(x.shown), 3), "unusual": bool(x.flagged),
            "detail": x.detail, "unit": store.meta.get("units", {}).get(x.channel, "")}
           for i, x in enumerate(res.ranked[:5])]
    return {"satellite": store.meta.get("name", ""), "anomaly_start": f"{res.start:%Y-%m-%dT%H:%M:%S}Z",
            "anomaly_end": f"{res.end:%Y-%m-%dT%H:%M:%S}Z", "summary": summary(res), "top": top,
            "report": str(page), "status": why, "caveat": CAVEAT,
            "sent_at": f"{pd.Timestamp.now('UTC'):%Y-%m-%dT%H:%M:%S}Z"}


def test_answer(satellite: str) -> dict:
    """A message that only shows the route works (``pilot try --send-test``); its status is "test"."""
    stamp = f"{pd.Timestamp.now('UTC'):%Y-%m-%dT%H:%M:%S}Z"
    return {"satellite": satellite, "anomaly_start": stamp, "anomaly_end": stamp,
            "summary": "No anomaly: 'pilot try --send-test' sent this to check that ChronoScope's answers reach "
                       "here.", "top": [], "report": "", "status": "test", "caveat": CAVEAT, "sent_at": stamp}


def headline(a: dict) -> str:
    """One line, also when a name in the data has a line break, which an e-mail subject may not have."""
    return " ".join(_headline(a).split())


def _headline(a: dict) -> str:
    if a["status"] == "test":
        return f"ChronoScope test: answers about {a['satellite'] + ' ' if a['satellite'] else ''}anomalies will arrive here"
    if a["status"] == ALERT:
        names = list(dict.fromkeys(x["channel"] for x in a["alerts"]))
        more = f" and {len(names) - 3} more" if len(names) > 3 else ""
        kind = "limit alert" if all(x["own_limit"] for x in a["alerts"]) else "unvalidated alert"
        return f"ChronoScope {kind}: {a['satellite']}: {', '.join(names[:3])}{more}"
    if a["status"] in (PROBLEM, SOLVED):
        return f"ChronoScope {a['status']}: {a['satellite']}: {a['summary'].split('. ')[0].rstrip('.')}"
    look = ", ".join(t["channel"] for t in a["top"][:3] if t["unusual"]) or "no channel stood out"
    upd = {"written": "", EARLY: " (early, may change)"}.get(a["status"], " (updated with late data)")
    return f"ChronoScope{upd}: {a['satellite']} anomaly at {a['anomaly_start']}. Look first at: {look}"


def _alert_lines(a: dict) -> list[str]:
    out = [f"{x['time']} {x['channel']}: {x['message']}" for x in a["alerts"][:MOST]]
    return out + ([f"and {len(a['alerts']) - MOST} more, in alerts.log"] if len(a["alerts"]) > MOST else [])


def text(a: dict) -> str:
    if a["status"] == ALERT:
        return "\n".join([headline(a), "", a["summary"], "", *_alert_lines(a), "", a["caveat"]])
    if a["status"] in ("test", PROBLEM, SOLVED):
        return f"{headline(a)}\n\n{a['summary']}"
    lines = [headline(a), "", a["summary"], ""]
    for t in a["top"][:3]:
        lines.append(f"{t['rank']}. {t['channel']}{' (unusual)' if t['unusual'] else ''}: {t['detail']}")
    return "\n".join(lines + ["", a["caveat"], f"Report: {a['report']}"])


# --------------------------------------------------------------------------- #
# Sending
# --------------------------------------------------------------------------- #


def _env(t: dict, key: str) -> str | None:
    if key not in t:
        return None
    v = os.environ.get(t[key])
    if not v:
        raise PilotError(f"environment variable {t[key]} (notify {t['type']}.{key}) is not set")
    return v


def _url(t: dict) -> str:
    url = _env(t, "url_env") or str(t.get("url", ""))
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise PilotError(f"notify {t['type']}: not a web address")
    secret = any(k in t for k in ("url_env", "secret_env", "token_env", "password_env"))
    if secret and u.scheme != "https" and u.hostname not in LOCAL:
        raise PilotError(f"notify {t['type']}: a secret is used, so the address must start with https://")
    return url


def _post(t: dict, session, url: str, body: bytes, headers: dict, auth=None) -> None:
    import requests

    host, where = urlparse(url).hostname, f"notify {t['type']}"
    try:
        r = session.post(url, data=body, headers={"Content-Type": "application/json", **headers}, timeout=30,
                         allow_redirects=False, auth=auth, verify=tls.verify(t, where))
    except requests.RequestException as e:
        raise PilotError(f"cannot reach {host}: {tls.explain(e, where) or type(e).__name__}") from None
    if not 200 <= r.status_code < 300:
        raise PilotError(f"{host} answered {r.status_code}: {r.text[:200]}")


def sign(secret: str, stamp: str, body: bytes) -> str:
    """What a receiver recomputes: HMAC-SHA256 over 'timestamp.body'."""
    return "sha256=" + hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def _plain(x):
    """The texts with &, < and > written so that Slack and Grafana show them: names in the data must not become links,
    or call everyone in the channel (<!channel>)."""
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_plain(v) for v in x]
    return escape(x, quote=False) if isinstance(x, str) else x


def send_slack(t: dict, a: dict, session) -> None:
    a = _plain(a)
    if a["status"] in ("test", ALERT, PROBLEM, SOLVED):
        more = "\n" + "\n".join([*_alert_lines(a), f"_{a['caveat']}_"]) if a["status"] == ALERT else ""
        said = f"*{headline(a)}*\n{a['summary']}{more}"
        body = {"text": headline(a), "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": said if len(said) <= 3000 else said[:2990] + " ..."}}]}  # Slack's limit
        return _post(t, session, _url(t), json.dumps(body).encode(), {})
    top = "\n".join(f"{x['rank']}. *{x['channel']}*{' (unusual)' if x['unusual'] else ''}: {x['detail']}"
                    for x in a["top"][:3])
    body = {"text": headline(a), "blocks": [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{headline(a)}*\n{a['summary']}"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": top or "_no channel stood out_"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"{a['caveat']} Report: `{a['report']}`"}]}]}
    _post(t, session, _url(t), json.dumps(body).encode(), {})


def send_webhook(t: dict, a: dict, session) -> None:
    body = json.dumps(a, separators=(",", ":")).encode()
    stamp = str(int(time.time()))
    headers = {"X-ChronoScope-Timestamp": stamp}
    secret = _env(t, "secret_env")
    if secret:
        headers["X-ChronoScope-Signature"] = sign(secret, stamp, body)
    token = _env(t, "token_env")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    _post(t, session, _url(t), body, headers)


def send_grafana(t: dict, a: dict, session) -> None:
    ms = lambda s: int(pd.Timestamp(s).value // 1_000_000)  # noqa: E731
    body = {"time": ms(a["anomaly_start"]), "timeEnd": ms(a["anomaly_end"]),
            "tags": list(t.get("tags", ["chronoscope", "anomaly"])) + ([a["status"]] if a["status"] in ("test", ALERT, PROBLEM, SOLVED) else []),
            "text": text(_plain(a)).replace("\n", "<br>")}
    if t.get("dashboard_uid"):
        body["dashboardUID"] = t["dashboard_uid"]
    _post(t, session, _url(t).rstrip("/") + "/api/annotations", json.dumps(body).encode(),
          {"Authorization": f"Bearer {_env(t, 'token_env')}"})


def send_yamcs(t: dict, a: dict, session) -> None:
    base = _url(t).rstrip("/")
    test = a["status"] == "test"  # a test must not look like an alarm on the operators' console
    extra = {"test": "no anomaly"} if test else {"top": ", ".join(x["channel"] for x in a["top"][:3]), "report": a["report"],
                                                 "caveat": a["caveat"]}
    if a["status"] in (ALERT, PROBLEM, SOLVED):
        extra = {"summary": a["summary"], "alerts": "\n".join(_alert_lines(a)) if a["status"] == ALERT else "", "caveat": a["caveat"]}
    body = {"message": headline(a), "type": "ChronoScope", "source": "ChronoScope",
            "severity": "INFO" if test or a["status"] == SOLVED else t.get("severity", "WARNING"), "time": a["anomaly_start"],
            "extra": extra}
    token = _env(t, "token_env")
    user = _env(t, "user_env")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    _post(t, session, f"{base}/api/archive/{quote(str(t['instance']), safe='')}/events", json.dumps(body).encode(),
          headers, auth=(user, _env(t, "password_env") or "") if user else None)


def _login(t: dict) -> tuple[str | None, str | None]:
    user, password = _env(t, "user_env"), _env(t, "password_env")
    if password and t.get("tls", "starttls") == "none" and str(t["host"]) not in LOCAL:
        raise PilotError("notify email: a password is set, so tls must be starttls or ssl")
    return user, password


def send_email(t: dict, a: dict, session=None, smtp=None) -> None:
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = headline(a)[:200], t["from"], ", ".join(t["to"])
    m.set_content(text(a))
    page = Path(a["report"])
    if t.get("attach_report", True) and a["report"] and page.is_file():
        m.add_attachment(page.read_bytes(), maintype="text", subtype="html", filename=page.name)
    mode, host = t.get("tls", "starttls"), str(t["host"])
    user, password = _login(t)
    port = int(t.get("port", 465 if mode == "ssl" else 587 if mode == "starttls" else 25))
    ctx = tls.context(t, "notify email")
    try:
        s = smtp or (smtplib.SMTP_SSL(host, port, context=ctx, timeout=30) if mode == "ssl"
                     else smtplib.SMTP(host, port, timeout=30))
        with s:
            if mode == "starttls":
                s.starttls(context=ctx)
            if user:
                s.login(user, password or "")
            s.send_message(m)
    except smtplib.SMTPAuthenticationError as e:
        said = e.smtp_error.decode(errors="replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
        raise PilotError(f"cannot send e-mail through {host}: the server refused the login ({e.smtp_code} "
                         f"{said[:150]}): check the user name and password (environment variables "
                         f"{t.get('user_env')} and {t.get('password_env')})") from None
    except (smtplib.SMTPException, OSError) as e:
        why = tls.explain(e, "notify email") or f"{type(e).__name__}: {str(e)[:200]}"
        raise PilotError(f"cannot send e-mail through {host}: {why}") from None


SENDERS = {"slack": send_slack, "webhook": send_webhook, "email": send_email, "grafana": send_grafana,
           "yamcs": send_yamcs}


def ready(t: dict) -> None:
    """
    What can be checked without sending anything (``pilot try``): environment variables, the address, and
    the certificate files, which are loaded as they would be for a real message.
    """
    where = f"notify {t['type']}"
    if t["type"] == "email":
        _login(t)
        if t.get("tls", "starttls") != "none":
            tls.context(t, where)
        return
    _url(t)
    for key in ("secret_env", "token_env", "user_env", "password_env"):
        _env(t, key)
    if t.get("ca_file"):
        tls.context(t, where)


# --------------------------------------------------------------------------- #
# Queue
# --------------------------------------------------------------------------- #


QUEUE = "notify_queue.json"  # the watch's; the listener has its own (guard.py), as two processes must not write one file


def _load(store: Store, log=print, queue: str = QUEUE) -> list[dict]:
    return read_json(store.root / queue, [], log)


def _save(store: Store, q: list[dict], queue: str = QUEUE) -> None:
    write_json(store.root / queue, q)


def enqueue(store: Store, targets: list[dict], a: dict, log=print, kind: str = "answers", queue: str = QUEUE) -> None:
    """Queue the message for the targets that want this kind."""
    q = _load(store, log, queue)
    for i, t in enumerate(targets):
        if wants(t, kind):
            q.append({"target": i, "type": t["type"], "answer": a, "queued": a["sent_at"], "tries": 0})
    _save(store, q, queue)


def send_now(targets: list[dict], a: dict, kind: str, session=None, log=print) -> None:
    """Send without the queue, once: for when the disk cannot take the queue."""
    import requests

    for t in targets:
        if wants(t, kind):
            try:
                SENDERS[t["type"]](t, a, session or requests.Session())
            except Exception as e:  # noqa: BLE001 - the other targets still get it
                log(f"notify: {t.get('name', t['type'])} failed: {str(e)[:200]}")


def _age(job: dict) -> pd.Timedelta:
    return pd.Timestamp.now("UTC").tz_localize(None) - pd.Timestamp(job["queued"]).tz_localize(None)


def deliver(store: Store, targets: list[dict], session=None, log=print, queue: str = QUEUE) -> int:
    """
    Try everything waiting; returns how many were delivered.

    Any error while sending one message (not only the expected ones) counts against that message alone:
    it is tried again next round and given up after a day. What was delivered leaves the queue at once,
    even if the round is interrupted, so that nobody gets the same message every minute.
    """
    pending = _load(store, log, queue)
    if not pending:
        return 0
    _save(store, pending, queue)  # if the disk cannot take what is sent and what waits, sending now would repeat it every round
    if session is None:
        import requests
        session = requests.Session()
    keep, sent = [], 0
    log_path = store.root / "notify.log"
    try:
        while pending:
            job = pending[0]
            try:
                t = targets[job["target"]] if 0 <= job["target"] < len(targets) else None
                kind, anomaly = job["type"], job["answer"]["anomaly_start"]
                _age(job)
            except (KeyError, TypeError, ValueError):
                log("notify: dropped a queued message that cannot be read")
                pending.pop(0)
                continue
            if t is None or t["type"] != kind:
                log(f"notify: dropped a message for a target no longer in the mapping file ({kind})")
                pending.pop(0)
                continue
            name = t.get("name", t["type"])
            try:
                SENDERS[t["type"]](t, job["answer"], session)
            except Exception as e:  # noqa: BLE001 - whatever went wrong, only this message waits
                err = str(e) if isinstance(e, PilotError) else f"{type(e).__name__}: {str(e)[:200]}"
                job["tries"] = int(job.get("tries", 0)) + 1
                if _age(job) > GIVE_UP:
                    log(f"notify: gave up on {name} after {job['tries']} tries: {err}")
                    append_line(log_path, json.dumps({"failed": name, "anomaly": anomaly, "error": err}))
                else:
                    log(f"notify: {name} failed, will retry: {err}")
                    keep.append(job)
                pending.pop(0)
                continue
            pending.pop(0)
            sent += 1
            append_line(log_path, json.dumps({"sent": f"{pd.Timestamp.now('UTC'):%Y-%m-%dT%H:%M:%S}Z", "to": name,
                                              "anomaly": anomaly,
                                              "queued_seconds": round(_age(job).total_seconds(), 1)}))
            log(f"notify: sent to {name}")
    finally:
        _save(store, keep + pending, queue)
    return sent
