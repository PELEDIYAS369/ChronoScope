"""
A team's own alarms start ChronoScope's report: Grafana (webhook) and Yamcs (polled by ``pilot watch``).

An alarm only marks a time, as ``pilot mark`` does; a running ``pilot watch`` writes the report once the
data have arrived. Alarms within 30 minutes of a marked time are taken as the same problem.

    chronoscope pilot listen --store STORE      (token in CHRONOSCOPE_HOOK_TOKEN, sent as "Bearer TOKEN")
        POST /grafana   a Grafana or Alertmanager webhook
        POST /alarm     any system: {"time": "...", "end": "..." optional}
        GET  /answers   ranked channels of each report written by 'pilot watch' (?since=...)
"""

from __future__ import annotations

import hmac
import json
import os
import threading
from urllib.parse import quote

import pandas as pd

from src.chronoscope.pilot.config import PilotError, utc
from src.chronoscope.pilot.sources import _auth, _call, _iso, _json, _session, now
from src.chronoscope.pilot.store import Store
from src.chronoscope.pilot.watch import mark, marked

SAME = pd.Timedelta(minutes=30)
PAST = pd.Timedelta(days=30)  # older alarms are refused: more likely a wrong clock than news
MAX_BODY = 1_000_000
MIN_TOKEN = 16
TOKEN_ENV = "CHRONOSCOPE_HOOK_TOKEN"
SEVERITY = ("WATCH", "WARNING", "DISTRESS", "CRITICAL", "SEVERE")
NOT_ANOMALIES = {"DatasourceNoData", "DatasourceError"}  # Grafana about itself
_lock = threading.Lock()


def mark_alarm(store: Store, start) -> bool:
    """Mark the time unless it is already marked; True if new."""
    t = utc(start)
    if not now() - PAST <= t <= now() + pd.Timedelta(minutes=10):
        raise PilotError(f"alarm time {t} UTC is in the future or over {PAST.days} days old")
    with _lock:
        if any(abs(t - a) <= SAME for a, _ in marked(store)):
            return False
        mark(store, t)
    return True


# -- Grafana ------------------------------------------------------------------ #


def grafana(store: Store, payload) -> dict:
    """Mark the firing alerts of one Grafana (or Alertmanager) webhook message."""
    if not isinstance(payload, dict) or not isinstance(payload.get("alerts"), list):
        raise PilotError("not a Grafana alert message")
    new, errors = [], []
    for a in payload["alerts"]:
        if not isinstance(a, dict) or a.get("status") != "firing":
            continue
        labels = a.get("labels") if isinstance(a.get("labels"), dict) else {}
        if labels.get("alertname") in NOT_ANOMALIES:
            continue
        try:
            if mark_alarm(store, a.get("startsAt")):
                new.append(str(utc(a["startsAt"])))
        except PilotError as e:
            errors.append(str(e))
    return {"marked": new, "errors": errors}


def build_app(store: Store, token: str):
    from starlette.applications import Starlette
    from starlette.exceptions import HTTPException
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    def check(request):
        given = request.headers.get("authorization", "")
        if not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "wrong or missing token")

    async def read(request):
        check(request)
        body = b""
        async for part in request.stream():
            body += part
            if len(body) > MAX_BODY:
                raise HTTPException(413, "message too large")
        try:
            return json.loads(body)
        except (ValueError, RecursionError):
            raise HTTPException(400, "not JSON") from None

    async def hook(request):
        payload = await read(request)
        try:
            return JSONResponse(grafana(store, payload))
        except PilotError:
            raise HTTPException(400, "not a Grafana alert message") from None

    async def alarm(request):
        """Any system: {"time": "2026-03-01T12:00:00Z", "end": optional, "name": optional}."""
        payload = await read(request)
        if not isinstance(payload, dict) or "time" not in payload:
            raise HTTPException(400, 'send {"time": "...", "end": "..." (optional)}')
        try:
            t = utc(payload["time"])
            if payload.get("end") is not None:
                e = utc(payload["end"])
                if not t <= e <= t + pd.Timedelta(days=2):
                    raise PilotError("end must be after time, and within 2 days of it")
                if not now() - PAST <= t <= now() + pd.Timedelta(minutes=10):
                    raise PilotError(f"alarm time {t} UTC is in the future or over {PAST.days} days old")
                with _lock:
                    new = not any(abs(t - a) <= SAME for a, _ in marked(store))
                    if new:
                        mark(store, t, e)
            else:
                new = mark_alarm(store, t)
        except PilotError as err:
            raise HTTPException(400, str(err)) from None
        return JSONResponse({"marked": [str(t)] if new else [], "already_marked": not new})

    async def answers(request):
        """The answers written so far, newest last; ?since=2026-03-01T00:00:00Z for newer ones only."""
        check(request)
        path = store.root / "answers.jsonl"
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] \
            if path.exists() else []
        since = request.query_params.get("since")
        if since:
            try:
                s = utc(since)
            except PilotError as err:
                raise HTTPException(400, str(err)) from None
            rows = [r for r in rows if utc(r["sent_at"]) > s]
        for r in rows:
            r["report"] = r["report"].replace("\\", "/").rsplit("/", 1)[-1]  # the file's name, not where it is
        return JSONResponse({"answers": rows[-200:]})

    return Starlette(routes=[Route("/grafana", hook, methods=["POST"]), Route("/alarm", alarm, methods=["POST"]),
                             Route("/answers", answers, methods=["GET"])])


def listen(store: Store, host: str, port: int) -> None:
    import uvicorn

    token = os.environ.get(TOKEN_ENV, "")
    if len(token) < MIN_TOKEN:
        raise PilotError(f"set the environment variable {TOKEN_ENV} to a secret of at least {MIN_TOKEN} characters")
    uvicorn.run(build_app(store, token), host=host, port=port, log_level="warning")


# -- Yamcs -------------------------------------------------------------------- #


def yamcs_alarms(src: dict, start: pd.Timestamp, stop: pd.Timestamp, session=None) -> list[tuple[pd.Timestamp, str]]:
    """(trigger time, name) of the archived alarms of at least the severity in source.alarms."""
    session, base = _session(session), str(src["url"]).rstrip("/")
    lowest = SEVERITY.index(src["alarms"])
    url = f"{base}/api/archive/{quote(str(src['instance']), safe='')}/alarms"
    params, out, seen = {"start": _iso(start), "stop": _iso(stop), "order": "asc", "limit": 500}, [], set()
    auth = _auth(src, "Bearer")
    while True:
        data = _json(_call(session, "GET", url, params=params, **auth))
        for a in data.get("alarms", []):
            rank = SEVERITY.index(a["severity"]) if a.get("severity") in SEVERITY else 0
            if rank >= lowest and a.get("triggerTime"):
                n = a.get("id") or {}
                out.append((utc(a["triggerTime"]), "/".join(x for x in (n.get("namespace"), n.get("name")) if x)))
        token = data.get("continuationToken")
        if not token or token in seen:
            return out
        seen.add(token)
        params = {**params, "next": token}


def poll_yamcs(src: dict, store: Store, session=None, log=print) -> None:
    """Mark alarms since the last successful poll (the first time: the last hour)."""
    stop = now()
    path = store.root / "alarms_polled.txt"
    last = utc(path.read_text()) if path.exists() else stop
    for t, name in yamcs_alarms(src, last - pd.Timedelta(hours=1), stop, session):
        try:
            if mark_alarm(store, t):
                log(f"Yamcs alarm {name} at {t} UTC: report requested")
        except PilotError as e:
            log(f"Yamcs alarm {name} ignored: {e}")
    path.write_text(str(stop))
