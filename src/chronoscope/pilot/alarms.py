"""
A team's own alarms start ChronoScope's report: Grafana (webhook) and Yamcs (polled by ``pilot watch``).

An alarm only marks a time, as ``pilot mark`` does; a running ``pilot watch`` writes the report once the
data have arrived. Alarms within 30 minutes of a marked time are taken as the same problem.

    chronoscope pilot listen --store STORE      (token in CHRONOSCOPE_HOOK_TOKEN, sent as "Bearer TOKEN")
        POST /grafana   a Grafana or Alertmanager webhook
        POST /alarm     any system: {"time": "...", "end": "..." optional}
        GET  /answers   ranked channels of each report written by 'pilot watch' (?since=..., ?format=table)
        GET  /fleet     the latest fleet.json, when started with --fleet FILE
        GET  /health    whether 'pilot watch' is running: 200 if so, else 503 (?max_data_age=3h also wants new data)
        GET  /channels  each channel's newest sample, its age, and whether it is outside the limits
        GET  /reports/NAME  a report named in /answers
        GET  /series/NAME   one channel's recent samples, thinned for a chart (?hours=72)
        GET  /alerts        the newest unvalidated alerts from alerts.log
        POST /package       a sealed incident package (zip) for {"time": ..., "end": ...}, as 'pilot package'
                            (full token only)
        GET  /          a web page showing all of the above (the token is typed into it)
        GET  /activity      who is signed in, and who marked problems, answered alerts or made packages
    Each person can have a token of their own, full or read-only: 'pilot people' (people.py).
    Dashboards can use a second, read-only token (CHRONOSCOPE_READ_TOKEN): GET only, it cannot mark alarms.
    With --tls-cert and --tls-key it speaks https, for people on other computers.
    Browser consoles on another address (OpenMCT) need --allow-origin https://that.address
"""

from __future__ import annotations

import hmac
import json
import os
import sys
import threading
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from src.chronoscope.pilot.config import PilotError, utc
from src.chronoscope.pilot.health import data_age, status
from src.chronoscope.pilot.people import SHARED, SHARED_READ, activity, find, note
from src.chronoscope.pilot.report import REPORT_POLICY
from src.chronoscope.pilot.sources import _auth, _call, _iso, _json, _session, now
from src.chronoscope.pilot.state import read_lines, write_text
from src.chronoscope.pilot.store import Store
from src.chronoscope.pilot.tls import Server
from src.chronoscope.pilot.watch import mark, marked

SAME = pd.Timedelta(minutes=30)
PAST = pd.Timedelta(days=30)  # older alarms are refused: more likely a wrong clock than news
MAX_BODY = 1_000_000
MIN_TOKEN = 16
TOKEN_ENV = "CHRONOSCOPE_HOOK_TOKEN"
READ_TOKEN_ENV = "CHRONOSCOPE_READ_TOKEN"  # optional: reads answers and the fleet view, cannot mark alarms
SEVERITY = ("WATCH", "WARNING", "DISTRESS", "CRITICAL", "SEVERE")
NOT_ANOMALIES = {"DatasourceNoData", "DatasourceError"}  # Grafana about itself
_lock = threading.Lock()
_packing = threading.Lock()  # one incident package at a time: each reads weeks of data and writes a file
HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
           "X-Frame-Options": "DENY"}  # on every answer, errors too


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


def flat(a: dict) -> dict:
    """One answer as one table row (for Grafana tables and other dashboards)."""
    top = a.get("top", [])
    look = [t["channel"] for t in top[:3] if t.get("unusual")]
    row = {"sent_at": a.get("sent_at"), "satellite": a.get("satellite"), "anomaly_start": a.get("anomaly_start"),
           "anomaly_end": a.get("anomaly_end"), "look_first": ", ".join(look) or "no channel stood out",
           "unusual_in_top3": len(look), "summary": a.get("summary"), "status": a.get("status"),
           "report": a.get("report"), "caveat": a.get("caveat")}
    for i in range(3):
        t = top[i] if i < len(top) else {}
        row[f"top{i + 1}"] = t.get("channel", "")
        row[f"top{i + 1}_score"] = t.get("score")
        row[f"top{i + 1}_detail"] = t.get("detail", "")
    return row


def _answer_row(r: dict) -> dict:
    """An answers.jsonl row, checked enough for the endpoint to use it."""
    utc(r["sent_at"])
    if not isinstance(r.get("report", ""), str) or not isinstance(r.get("top", []), list):
        raise ValueError("not an answer")
    r.setdefault("report", "")
    return r


class _Headers:
    """Adds HEADERS to every answer that does not set them itself."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        async def with_headers(message):
            if message["type"] == "http.response.start":
                there = {k.lower() for k, _ in message["headers"]}
                message["headers"] = [*message["headers"], *((k.lower().encode(), v.encode()) for k, v in HEADERS.items()
                                                             if k.lower().encode() not in there)]
            await send(message)

        await self.app(scope, receive, with_headers if scope["type"] == "http" else send)


def build_app(store: Store, token: str, fleet_json=None, origins: tuple[str, ...] = (), read_token: str = ""):
    from starlette.applications import Starlette
    from starlette.exceptions import HTTPException
    from starlette.middleware import Middleware
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import HTMLResponse, JSONResponse, Response
    from starlette.routing import Route

    from src.chronoscope.pilot.guard import room
    from src.chronoscope.pilot.harmless import mark as harmless_mark
    from src.chronoscope.pilot.page import PAGE_HTML, alerts_view, channels_view, make_package, series_view

    def check(request, read_only=False) -> str:
        """The name that the request's token belongs to; 401 if there is none, or if it may only read and that is not enough."""
        given = request.headers.get("authorization", "")
        if hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
            return SHARED
        if read_token and hmac.compare_digest(given.encode(), f"Bearer {read_token}".encode()):
            person, may_write = SHARED_READ, False
        else:
            try:
                p = find(store.root, given.removeprefix("Bearer ")) if given.startswith("Bearer ") else None
            except PilotError as err:  # shut, and said where the team sees it, not to whoever asks
                print(f"pilot listen: {err}", file=sys.stderr, flush=True)
                p = None
            if p is None:
                raise HTTPException(401, "wrong or missing token")
            person, may_write = p.name, not p.read_only
        if not (read_only or may_write):
            raise HTTPException(401, "this token can only read")
        return person

    async def read(request):
        who = check(request)
        body = b""
        async for part in request.stream():
            body += part
            if len(body) > MAX_BODY:
                raise HTTPException(413, "message too large")
        try:
            return who, json.loads(body)
        except (ValueError, RecursionError):
            raise HTTPException(400, "not JSON") from None

    async def hook(request):
        who, payload = await read(request)
        try:
            got = grafana(store, payload)
        except PilotError:
            raise HTTPException(400, "not a Grafana alert message") from None
        for t in got["marked"]:
            note(store.root, who, "marked a problem", f"{t} UTC (Grafana)")
        return JSONResponse(got)

    async def alarm(request):
        """Any system: {"time": "2026-03-01T12:00:00Z", "end": optional, "name": optional}."""
        who, payload = await read(request)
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
        if new:
            note(store.root, who, "marked a problem", f"{t} UTC")
        return JSONResponse({"marked": [str(t)] if new else [], "already_marked": not new})

    async def answers(request):
        """The answers written so far, newest last; ?since=2026-03-01T00:00:00Z for newer ones only."""
        check(request, read_only=True)
        # a line cut off by a crash is skipped, not a reason to fail every dashboard refresh
        rows, _bad = read_lines(store.root / "answers.jsonl", _answer_row)
        since = request.query_params.get("since")
        if since:
            try:
                s = utc(since)
            except PilotError as err:
                raise HTTPException(400, str(err)) from None
            rows = [r for r in rows if utc(r["sent_at"]) > s]
        for r in rows:
            r["report"] = r["report"].replace("\\", "/").rsplit("/", 1)[-1]  # the file's name, not where it is
        rows = rows[-200:]
        fmt = request.query_params.get("format", "")
        if fmt == "table":
            return JSONResponse([flat(r) for r in reversed(rows)])  # newest first, as a table reads
        if fmt:
            raise HTTPException(400, "format can only be table")
        return JSONResponse({"answers": rows})

    async def fleet(request):
        """The fleet.json that 'pilot fleet' last wrote; ?format=table for one row per satellite."""
        check(request, read_only=True)
        if fleet_json is None:
            raise HTTPException(404, "start 'pilot listen' with --fleet FLEET_JSON to serve the fleet view")
        try:
            data = json.loads(fleet_json.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise HTTPException(404, "no fleet view yet: run 'pilot fleet'") from None
        except ValueError:
            raise HTTPException(503, "the fleet view is being rewritten; try again") from None
        for r in data.get("satellites", []):
            r.pop("store", None)  # folder paths stay on the ChronoScope computer
        if request.query_params.get("format") == "table":
            rows = []
            for r in data.get("satellites", []):
                top = r.get("top3", [])
                rows.append({"satellite": r["satellite"], "stands_out": r.get("stands_out", False),
                             "unusual": r.get("unusual", 0), "expected_by_chance": r.get("expected_by_chance"),
                             "channels": r.get("channels", 0), "top": ", ".join(t["channel"] for t in top),
                             "last_data": r.get("last_data"), "error": r.get("error", ""),
                             "warnings": " ".join(r.get("warnings", [])), "made": data.get("created")})
            return JSONResponse(rows)
        return JSONResponse(data)

    async def health(request):
        """Is 'pilot watch' doing its job (health.status)? 200 if so, 503 if not, for uptime monitors."""
        check(request, read_only=True)
        try:
            age = data_age(request.query_params.get("max_data_age"))
        except PilotError as err:
            raise HTTPException(400, str(err)) from None
        st = status(store.root, age)
        return JSONResponse(st, status_code=200 if st["ok"] else 503)

    async def channels(request):
        """Each channel's newest sample and figures (page.channels_view)."""
        check(request, read_only=True)
        try:
            return JSONResponse(await run_in_threadpool(channels_view, store.root))
        except (PilotError, OSError, ValueError) as err:
            return JSONResponse({"detail": f"the store cannot be read right now: {err}"}, status_code=503)

    async def series(request):
        """One channel's recent samples for a chart (page.series_view); ?hours=72."""
        check(request, read_only=True)
        try:
            hours = float(request.query_params.get("hours", 72))
            data = await run_in_threadpool(series_view, store.root, request.path_params["name"], hours)
        except KeyError:
            return JSONResponse({"detail": "no such channel"}, status_code=404)
        except (ValueError, PilotError, OSError) as err:
            return JSONResponse({"detail": str(err)}, status_code=400)
        return JSONResponse(data)

    async def package(request):
        """A sealed incident package (zip) for {"time": ..., "end": ...}; the full token only, as it writes a file."""
        who, payload = await read(request)
        if not isinstance(payload, dict) or not payload.get("time"):
            raise HTTPException(400, 'send {"time": "...", "end": "..." (optional)}')
        disk, low = room(store.root)
        if disk.free < low:
            raise HTTPException(507, "the disk with the store is nearly full; make room before making packages")
        if not _packing.acquire(blocking=False):
            raise HTTPException(429, "another package is being made; try again in a minute", headers={"Retry-After": "60"})
        try:
            name, body = await run_in_threadpool(make_package, store.root, payload["time"], payload.get("end"))
        except PilotError as err:
            raise HTTPException(400, str(err)) from None
        finally:
            _packing.release()
        note(store.root, who, "made a package", name)
        return Response(body, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    async def alerts(request):
        """The newest unvalidated alerts from alerts.log (page.alerts_view)."""
        check(request, read_only=True)
        return JSONResponse(await run_in_threadpool(alerts_view, store.root))

    async def harmless(request):
        """{"time": ..., "channel": ... (optional), "undo": false}: an alert was harmless (harmless.mark)."""
        who, payload = await read(request)
        if not isinstance(payload, dict) or not payload.get("time"):
            raise HTTPException(400, 'send {"time": "...", "channel": "..." (optional), "undo": true or false (optional)}')
        channel = payload.get("channel")
        try:
            with _lock:
                done = harmless_mark(store.root, payload["time"], None if channel is None else str(channel), payload.get("undo") is True)
        except PilotError as err:
            raise HTTPException(400, str(err)) from None
        note(store.root, who, "took back harmless" if payload.get("undo") is True else "marked harmless",
             f"{', '.join(done)} at {utc(payload['time'])} UTC")
        return JSONResponse({"channels": done})

    async def did(request):
        """Who is signed in, and what people did lately. The shared read-only token, which dashboards show to anyone who
        opens them, gets no names."""
        who = check(request, read_only=True)
        return JSONResponse({"you": who, "activity": [] if who == SHARED_READ else activity(store.root)})

    async def report(request):
        """A report named in answers.jsonl (only those, so no other file can be asked for)."""
        check(request, read_only=True)
        name = request.path_params["name"]
        rows, _bad = read_lines(store.root / "answers.jsonl", _answer_row)
        for r in reversed(rows):
            path = Path(r["report"].replace("\\", "/"))
            if path.name == name and path.suffix == ".html":
                for where in (path, store.root / "reports" / path.name):  # a relative path may be from elsewhere
                    try:
                        return HTMLResponse(where.read_bytes(), headers={"Content-Security-Policy": REPORT_POLICY})
                    except OSError:
                        pass
                raise HTTPException(404, "the report file is no longer there")
        raise HTTPException(404, "no such report")

    async def page(request):
        return HTMLResponse(PAGE_HTML, headers={"Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; "
                                                "script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; "
                                                "form-action 'none'"})

    routes = [Route("/", page, methods=["GET"]), Route("/channels", channels, methods=["GET"]),
              Route("/reports/{name}", report, methods=["GET"]), Route("/series/{name:path}", series, methods=["GET"]),
              Route("/alerts", alerts, methods=["GET"]), Route("/activity", did, methods=["GET"]), Route("/harmless", harmless, methods=["POST"]),
              Route("/package", package, methods=["POST"]),
              Route("/grafana", hook, methods=["POST"]), Route("/alarm", alarm, methods=["POST"]),
              Route("/answers", answers, methods=["GET"]), Route("/fleet", fleet, methods=["GET"]),
              Route("/health", health, methods=["GET"])]
    middleware = [Middleware(_Headers)]
    if origins:
        from starlette.middleware.cors import CORSMiddleware

        middleware.append(Middleware(CORSMiddleware, allow_origins=list(origins), allow_methods=["GET", "POST"],
                                     allow_headers=["Authorization", "Content-Type"]))
    return Starlette(routes=routes, middleware=middleware)


def check_origins(origins) -> tuple[str, ...]:
    out = []
    for o in origins or ():
        o = o.rstrip("/")
        if o == "*" or not o.startswith(("http://", "https://")) or o.count("/") != 2:
            raise PilotError(f"--allow-origin {o!r}: give one exact address such as https://openmct.example.org "
                             "(no '*', no path)")
        out.append(o)
    return tuple(out)


CERT_ENV, KEY_ENV, KEY_PASSWORD_ENV = "CHRONOSCOPE_TLS_CERT", "CHRONOSCOPE_TLS_KEY", "CHRONOSCOPE_TLS_KEY_PASSWORD"
RENEWED = 60.0  # seconds between looks at the certificate files


def server_tls(cert=None, key=None) -> Server | None:
    """The team's certificate from the options, else from the environment (for the service setups); None: plain http."""
    cert, key = cert or os.environ.get(CERT_ENV), key or os.environ.get(KEY_ENV)
    if not cert and not key:
        return None
    if not cert or not key:
        raise PilotError(f"https needs both --tls-cert and --tls-key (or {CERT_ENV} and {KEY_ENV})")
    return Server(cert, key, os.environ.get(KEY_PASSWORD_ENV) or None, "--tls-cert")


def _keep_fresh(tls: Server, stop: threading.Event, log) -> None:
    while not stop.wait(RENEWED):
        if said := tls.refresh():
            log(f"https: {said}")


def listen(store: Store, host: str, port: int, fleet_json=None, origins=(), tls: Server | None = None, log=print,
           config_file=None, backups=None) -> None:
    import uvicorn

    token = os.environ.get(TOKEN_ENV, "")
    if len(token) < MIN_TOKEN:
        raise PilotError(f"set the environment variable {TOKEN_ENV} to a secret of at least {MIN_TOKEN} characters")
    read = os.environ.get(READ_TOKEN_ENV, "")
    if read and (len(read) < MIN_TOKEN or read == token):
        raise PilotError(f"{READ_TOKEN_ENV} must be at least {MIN_TOKEN} characters and differ from {TOKEN_ENV}")
    if tls is None and host not in ("127.0.0.1", "localhost", "::1"):
        log("Warning: this page is http only. If other computers use it, their tokens cross the network unencrypted: "
            "use --tls-cert and --tls-key, or put an https proxy in front.")
    config = uvicorn.Config(build_app(store, token, fleet_json, check_origins(origins), read), host=host, port=port, log_level="warning")
    config.load()
    stop = threading.Event()
    if tls is not None:
        config.ssl = tls.context
        threading.Thread(target=_keep_fresh, args=(tls, stop, log), daemon=True).start()
    if config_file is not None:
        from src.chronoscope.pilot.guard import Guard

        threading.Thread(target=Guard(store, config_file, log, backups, tls).run, args=(stop,), daemon=True).start()
    try:
        server = uvicorn.Server(config)
        server.run()
        if not server.started:
            raise SystemExit(3)
    except KeyboardInterrupt:  # as uvicorn.run does
        pass
    finally:
        stop.set()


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
    last = stop
    if path.exists():
        try:
            last = min(utc(path.read_text(encoding="utf-8").strip()), stop)
        except (PilotError, ValueError):  # a cut-off write must not stop the polling for good
            log("alarms_polled.txt cannot be read; asking Yamcs for the last hour again")
    for t, name in yamcs_alarms(src, last - pd.Timedelta(hours=1), stop, session):
        try:
            if mark_alarm(store, t):
                log(f"Yamcs alarm {name} at {t} UTC: report requested")
        except PilotError as e:
            log(f"Yamcs alarm {name} ignored: {e}")
    write_text(path, str(stop))
