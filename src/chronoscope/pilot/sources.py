"""
Where telemetry comes from. ``fetch_*`` yield batches {channel: values indexed by naive-UTC time}.

CI tests the InfluxDB 1, 2 and 3 and Yamcs readers on real servers (tests/live), with logins, and InfluxDB 2
and 3 over HTTPS with a certificate from the team's own authority (ca_file, pilot/tls.py). OpenC3 COSMOS: export
with its Data Extractor and use the csv source. Raw CCSDS packet files: the ccsds source, decoded with the
team's XTCE file (pilot/ccsds.py). PostgreSQL/TimescaleDB, Kafka and MQTT: pilot/streams.py.

All readers only read. Passwords and tokens come from environment variables that the mapping file
names (token_env, ...); they are never written to disk or printed.
"""

from __future__ import annotations

import csv
import difflib
import errno
import io
import json
import math
import os
import re
import time
from typing import Iterator
from urllib.parse import quote, urlparse

import pandas as pd

from src.chronoscope.pilot import tls
from src.chronoscope.pilot.config import PilotConfig, PilotError, utc
from src.chronoscope.pilot.files import NoColumn, Part, csv_parts, parse_times, read_file, source_files
from src.chronoscope.pilot.store import Store

Batch = dict[str, pd.Series]
OVERLAP = pd.Timedelta(days=1)  # satellites often send stored data hours later, so look this far back ...
LOOK_BACK = pd.Timedelta(hours=1)  # ... but only this often, to spare the team's server
SHORT_OVERLAP = pd.Timedelta(minutes=10)
RETRY_WAITS = (1, 3)  # seconds; Yamcs now and then answers 500 to a request that works the next time
PENDING = 200_000  # samples kept in memory before they are stored


def now() -> pd.Timestamp:
    return pd.Timestamp.now("UTC").tz_localize(None)


def _iso(t: pd.Timestamp) -> str:
    return t.isoformat(timespec="milliseconds") + "Z"


def _to_batch(rows: dict[str, list[tuple]]) -> Batch:
    """{channel: [(time, value), ...]} -> batch."""
    out = {}
    for c, r in rows.items():
        s = pd.Series([v for _, v in r], index=parse_times(pd.Series([t for t, _ in r], dtype=object)), dtype=object)
        s = s[s.index.notna()]
        if len(s):
            out[c] = s
    return out


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #


def _env(src: dict, key: str) -> str | None:
    if key not in src:
        return None
    value = os.environ.get(src[key])
    if not value:
        raise PilotError(f"environment variable {src[key]} (source.{key}) is not set")
    return value


def _auth(src: dict, scheme: str) -> dict:
    """Keyword arguments for requests. Secrets are refused over plain http, except to this computer."""
    kw = {"verify": tls.verify(src)}
    token, user, password = (_env(src, k) for k in ("token_env", "user_env", "password_env"))
    if not (token or user):
        return kw
    u = urlparse(src["url"])
    if u.scheme != "https" and u.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise PilotError("source.url must start with https:// when a token or password is used")
    if token:
        return {**kw, "headers": {"Authorization": f"{scheme} {token}"}}
    return {**kw, "auth": (user, password or "")}


class HttpError(PilotError):
    """An answer other than 200 OK. ``status`` and ``text`` let a reader explain it better than its code can."""

    def __init__(self, message: str, resp):
        super().__init__(message)
        self.status, self.text = resp.status_code, resp.text


def _host(url: str) -> str:
    return urlparse(url).netloc.split("@")[-1]


def _server_text(text: str) -> str:
    """A server's error text, out of its JSON if it sent JSON."""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    return str(data.get("message") or data.get("error") or text) if isinstance(data, dict) else text


def _session(session):
    if session is None:
        import requests
        session = requests.Session()
    return session


def _call(session, method: str, url: str, **kw):
    import requests

    host = _host(url)
    for wait in (*RETRY_WAITS, None):  # all calls only read, so repeating one is safe
        try:
            # no redirects: one could carry the secret to another server
            resp = session.request(method, url, timeout=60, allow_redirects=False, **kw)
        except requests.RequestException as e:
            raise PilotError(f"cannot reach {host}: {tls.explain(e) or type(e).__name__}") from None
        if resp.status_code not in (500, 502, 503, 504) or wait is None:
            break
        time.sleep(wait)
    if resp.status_code in (401, 403):
        raise HttpError(f"{host} refused access ({resp.status_code}): check the token or password", resp)
    if resp.status_code != 200:
        raise HttpError(f"{host} answered {resp.status_code}: {resp.text[:200]}", resp)
    return resp


def _json(resp) -> dict:
    try:
        data = resp.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise PilotError("the server's answer is not the JSON expected; check source.url")
    return data


# --------------------------------------------------------------------------- #
# InfluxDB
# --------------------------------------------------------------------------- #

# Version 2 reads Flux. Versions 1 and 3 read InfluxQL through the version 1 query API, which InfluxDB 1, 2 (where a
# bucket answers as a database) and 3 all serve; InfluxDB 3 has no Flux.
INFLUX_NEEDS = {1: ["database"], 2: ["org", "bucket"], 3: ["database"]}
NARROWEST = pd.Timedelta(minutes=10)  # a server that refuses this little is not refusing the window's length
_ACCEPTED: dict[tuple[str, str], pd.Timedelta] = {}  # (url, database or bucket): the narrower window a server took


class TooWide(PilotError):
    """A server refused one request as too big for it: too many files (InfluxDB 3 Core), rows or memory."""

    def __init__(self, reason: str, fix: str):
        super().__init__(reason)
        self.reason, self.fix = reason, fix


def influx_version(src: dict) -> int:
    try:
        version = int(src.get("version", 2))
    except (TypeError, ValueError):
        version = 0
    if version not in INFLUX_NEEDS:
        raise PilotError("source.version must be 1, 2 or 3")
    return version


def _flux_str(x) -> str:
    return json.dumps(str(x), ensure_ascii=False).replace("${", "\\${")  # ${ would interpolate in Flux


def flux_query(src: dict, a: pd.Timestamp, b: pd.Timestamp) -> str:
    which = " or ".join(f"r._measurement == {_flux_str(m)}" for m in src["measurements"])
    return (f"from(bucket: {_flux_str(src['bucket'])}) |> range(start: {_iso(a)}, stop: {_iso(b)}) "
            f"|> filter(fn: (r) => {which})")


def parse_flux_csv(text: str, tags: list[str]) -> dict[str, list[tuple]]:
    """InfluxDB 2 answer: CSV tables separated by blank or '#' lines, each with its own header."""
    rows: dict[str, list[tuple]] = {}
    header = None
    for line in csv.reader(io.StringIO(text)):
        if not any(line) or line[0].startswith("#"):
            header = None
        elif header is None:
            header = line
        else:
            r = dict(zip(header, line))
            if "error" in r and "_time" not in r:
                raise PilotError(f"InfluxDB error: {r['error']}")
            if r.get("_value", "") == "" or "_time" not in r:
                continue
            name = ".".join([r.get("_measurement", ""), r.get("_field", ""), *[r[t] for t in tags if r.get(t)]])
            rows.setdefault(name, []).append((r["_time"], r["_value"]))
    return rows


def _reason(text: str) -> str:
    """The server's own reason, short: its first sentence, without "datafusion error: External error: "."""
    text = re.sub(r"^(?:[\w ]*error: )+", "", _server_text(text).strip(), flags=re.IGNORECASE)
    return text.split(". ")[0].split("\n")[0].strip().rstrip(".")[:200]


def parse_influxql(payload: dict, tags: list[str]) -> dict[str, list[tuple]]:
    """InfluxDB 1 or 3 JSON answer, times in milliseconds."""
    rows: dict[str, list[tuple]] = {}
    for res in [payload, *payload.get("results", [])]:
        if res.get("error"):
            err = str(res["error"])
            if "file limit" in err:  # InfluxDB 3 Core reads at most 432 files a query: 3 days of 10-minute files
                raise TooWide(_reason(err), "raise the server's --query-file-limit")
            if "max-select-point" in err:
                raise TooWide(_reason(err), "raise the server's max-select-point")
            raise PilotError(f"InfluxDB error: {err}")
        if res.get("partial") or any(s.get("partial") for s in res.get("series", [])):
            raise TooWide("it cut the answer short", "raise the server's max-row-limit")
        for s in res.get("series", []):
            extra = [str(s.get("tags", {})[t]) for t in tags if s.get("tags", {}).get(t)]
            ti = s["columns"].index("time")
            for k, name in enumerate(s["columns"]):
                got = [(str(pd.Timestamp(v[ti], unit="ms")), v[k]) for v in s.get("values", []) if v[k] is not None]
                if k != ti and got:
                    rows.setdefault(".".join([s["name"], name, *extra]), []).extend(got)
    return rows


def _influxql(session, base: str, params: dict, auth: dict) -> dict:
    try:
        return _json(_call(session, "GET", f"{base}/query", params=params, **auth))
    except HttpError as e:
        if e.status == 429:  # InfluxDB 3.12: the query ran out of memory
            raise TooWide(_reason(e.text) or "it ran out of query memory",
                          "give the server's queries more memory") from None
        raise


def _names(payload: dict) -> list[str]:
    """The first column of a SHOW answer."""
    return [str(v[0]) for r in payload.get("results", []) for s in r.get("series", []) for v in s.get("values", [])]


def _missing(where: str, kind: str, name: str, there: list[str] | None, inside: str = "", has: str = "it has") -> str:
    """'InfluxDB at x has no database sta (it has: lab, sat; did you mean sat?)'; names with _ are the server's."""
    own = sorted(n for n in there or [] if not n.startswith("_"))
    text = f"{where} has no {kind} {name}{inside}"
    if not own:
        return text
    close = difflib.get_close_matches(str(name), own, n=1, cutoff=0.6)
    return (f"{text} ({has}: {', '.join(own[:10])}{', ...' if len(own) > 10 else ''}"
            + (f"; did you mean {close[0]}?" if close else "") + ")")


def _no_database(session, base: str, src: dict, auth: dict, login: bool = False) -> PilotError:
    """source.database is not on the server (login: or this login may not read it, as InfluxDB 1 says)."""
    try:
        there = _names(_influxql(session, base, {"q": "SHOW DATABASES"}, auth))  # InfluxDB 1: the login's only
    except PilotError:
        there = None
    return PilotError(_missing(f"InfluxDB at {_host(base)}", "database", src["database"], there,
                               " that this login may read" if login else "", "it may read" if login else "it has"))


def _flux(session, base: str, src: dict, auth: dict, query: str):
    headers = {"Content-Type": "application/vnd.flux", "Accept": "application/csv", **auth.get("headers", {})}
    return _call(session, "POST", f"{base}/api/v2/query", params={"org": src["org"]}, data=query.encode(),
                 **{**auth, "headers": headers})


def _flux_names(session, base: str, src: dict, auth: dict, query: str, column: str) -> list[str]:
    names, header = [], None
    for line in csv.reader(io.StringIO(_flux(session, base, src, auth, query).text)):
        if not any(line) or line[0].startswith("#"):
            header = None
        elif header is None:
            header = line
        elif column in header:
            names.append(line[header.index(column)])
    return names


def influx_server(src: dict, session=None) -> str | None:
    """'InfluxDB 1.8.10', 'InfluxDB 2.7.12', 'InfluxDB 3.12.4 Core': what the server's /ping says; None if nothing."""
    try:
        resp = _session(session).request("GET", f"{str(src['url']).rstrip('/')}/ping", timeout=10,
                                         allow_redirects=False, **_auth(src, "Token"))
    except Exception:  # noqa: BLE001 - only a name for messages; the requests that matter report their own problems
        return None
    version = str(resp.headers.get("X-Influxdb-Version") or "").lstrip("v")
    build = str(resp.headers.get("X-Influxdb-Build") or "")
    return f"InfluxDB {version}" + (f" {build}" if build not in ("", "OSS") else "") if version else None


def influx_measurements(src: dict, session=None) -> list[str]:
    """The measurements in source.database (versions 1 and 3) or source.bucket (2), for ``pilot try``."""
    session, base, version = _session(session), str(src["url"]).rstrip("/"), influx_version(src)
    auth = _auth(src, "Token")
    if version == 2:
        query = ('import "influxdata/influxdb/schema"\n'
                 f"schema.measurements(bucket: {_flux_str(src['bucket'])}, start: 1970-01-01T00:00:00Z)")
        return _flux_names(session, base, src, auth, query, "_value")
    return _names(_influxql(session, base, {"db": src["database"], "q": "SHOW MEASUREMENTS"}, auth))


def _flux_refused(e: HttpError, session, base: str, src: dict, auth: dict) -> PilotError:
    """A Flux request's failure, explained when the answer allows better than its status code."""
    host, text = _host(base), _server_text(e.text)
    if e.status == 404 and "could not find bucket" in text:
        try:
            there = _flux_names(session, base, src, auth, "buckets()", "name")
        except PilotError:
            there = None
        return PilotError(_missing(f"InfluxDB at {host}", "bucket", src["bucket"], there,
                                   f" in organisation {src['org']}"))
    if e.status == 400 and re.search(r"organi[sz]ation name .* not found", text):
        return PilotError(f"InfluxDB at {host} has no organisation {src['org']}: check source.org")
    to_influxql = "source.database (in place of org and bucket)"
    if e.status == 403 and "Flux query service disabled" in text:
        server = influx_server(src, session) or "InfluxDB 1"
        return PilotError(f"{host} runs {server}, with Flux turned off: set source.version: 1 and {to_influxql}, or "
                          "turn Flux on (flux-enabled = true)")
    if e.status == 404:
        server = influx_server(src, session)
        if server and server.startswith("InfluxDB 3"):
            return PilotError(f"{host} runs {server}, which reads InfluxQL, not Flux: set source.version: 3 and "
                              f"{to_influxql}")
    return e


def _days(t: pd.Timedelta) -> str:
    """A chunk_days the server takes: two significant digits, rounded down."""
    x = t / pd.Timedelta(days=1)
    k = 1 - math.floor(math.log10(x))
    return f"{math.floor(x * 10 ** k) / 10 ** k:g}"


def _length(t: pd.Timedelta, adjective: bool = False) -> str:
    """1 day, 12 hours, 90 minutes; or 1-day, 12-hour, 90-minute."""
    for unit, size in (("day", pd.Timedelta(days=1)), ("hour", pd.Timedelta(hours=1))):
        n = t / size
        if n >= 1 and n == int(n):
            return f"{int(n)}-{unit}" if adjective else f"{int(n)} {unit}{'' if n == 1 else 's'}"
    n = t / pd.Timedelta(minutes=1)
    return f"{n:g}-minute" if adjective else f"{n:g} minute{'' if n == 1 else 's'}"


def _flux_window(session, base: str, src: dict, auth: dict, a, b, tags: list[str]) -> dict[str, list[tuple]]:
    try:
        return parse_flux_csv(_flux(session, base, src, auth, flux_query(src, a, b)).text, tags)
    except HttpError as e:
        raise _flux_refused(e, session, base, src, auth) from None


def _influxql_window(session, base: str, src: dict, auth: dict, a, b, tags: list[str]) -> dict[str, list[tuple]]:
    rows: dict[str, list[tuple]] = {}
    for m in src["measurements"]:
        name = '"' + str(m).replace("\\", "\\\\").replace('"', '\\"') + '"'
        q = f"SELECT * FROM {name} WHERE time >= '{_iso(a)}' AND time < '{_iso(b)}' GROUP BY *"
        try:
            payload = _influxql(session, base, {"db": src["database"], "q": q, "epoch": "ms"}, auth)
        except HttpError as e:
            if e.status == 403 and "requires READ on" in e.text:  # InfluxDB 1 with logins
                raise _no_database(session, base, src, auth, login=True) from None
            raise
        if any("database not found" in str(r.get("error")) for r in [payload, *payload.get("results", [])]):
            raise _no_database(session, base, src, auth)
        rows.update(parse_influxql(payload, tags))
    return rows


def fetch_influxdb(src: dict, start: pd.Timestamp, stop: pd.Timestamp, session=None, log=None) -> Iterator[Batch]:
    """
    source.chunk_days of data per request. A window the server refuses as too big (InfluxDB 3 Core reads at most
    432 files a query) is halved until it is taken, down to 10 minutes; later windows, and later rounds of
    ``pilot watch``, start at the length it took. ``log`` hears of it once, at the end.
    """
    session, base, version = _session(session), str(src["url"]).rstrip("/"), influx_version(src)
    need = INFLUX_NEEDS[version]
    if any(k not in src for k in need):
        raise PilotError(f"InfluxDB {version} needs: {', '.join('source.' + k for k in need)}")
    if not isinstance(src["measurements"], list) or not src["measurements"]:
        raise PilotError("source.measurements must be a list")
    tags, step = src.get("channel_tags", []), pd.Timedelta(days=float(src.get("chunk_days", 1)))
    if step <= pd.Timedelta(0):
        raise PilotError("source.chunk_days must be above 0")
    auth, host = _auth(src, "Token"), _host(base)
    key = (base, str(src[need[-1]]))
    step = min(step, _ACCEPTED.get(key, step))
    refused = None  # (length, reason) of the first refusal
    a = start
    while a < stop:
        b = min(a + step, stop)
        try:
            rows = (_flux_window if version == 2 else _influxql_window)(session, base, src, auth, a, b, tags)
        except TooWide as e:
            if b - a <= NARROWEST:
                raise PilotError(f"InfluxDB at {host} refuses even {_length(b - a)} of data in one request "
                                 f"({e.reason}): {e.fix}") from None
            refused = refused or (b - a, e.reason)
            step = _ACCEPTED[key] = max((b - a) / 2, NARROWEST)
            continue
        yield _to_batch(rows)
        a = b
    if refused and log:
        log(f"InfluxDB at {host} refused {_length(refused[0], True)} requests ({refused[1]}): read "
            f"{_length(step, True)} windows instead; source.chunk_days: {_days(step)} avoids the refusals")


# --------------------------------------------------------------------------- #
# Yamcs
# --------------------------------------------------------------------------- #

_YAMCS = {"FLOAT": "floatValue", "DOUBLE": "doubleValue", "UINT32": "uint32Value", "SINT32": "sint32Value",
          "UINT64": "uint64Value", "SINT64": "sint64Value", "BOOLEAN": "booleanValue", "STRING": "stringValue",
          "ENUMERATED": "stringValue"}


def yamcs_value(v: dict):
    """A Yamcs engineering value as a number, bool or word; None if it is a structure or empty."""
    kind = v.get("type")
    x = v.get(_YAMCS.get(kind, ""))
    if x is None and kind == "ENUMERATED":
        x = v.get("sint64Value")
    # 64-bit integers arrive as text
    return float(x) if isinstance(x, str) and kind in ("UINT64", "SINT64") else x


def _yamcs_missing(session, base: str, src: dict, name: str, auth: dict) -> PilotError:
    """A 404: the instance is not on the server, or the parameter not in its database (with the closest name)."""
    inst = str(src["instance"])
    try:
        there = [str(i["name"]) for i in _json(_call(session, "GET", f"{base}/api/instances", **auth)).get("instances", [])]
    except PilotError:
        there = None
    if there is not None and inst not in there:
        return PilotError(_missing(f"Yamcs at {_host(base)}", "instance", inst, there))
    path = name.strip("/")
    system = "/" + path.rsplit("/", 1)[0] if "/" in path else "/"
    try:
        data = _json(_call(session, "GET", f"{base}/api/mdb/{quote(inst, safe='')}/parameters",
                           params={"system": system, "limit": 1000}, **auth))
        names = [str(p["qualifiedName"]) for p in data.get("parameters", [])]
    except PilotError:
        names = []
    close = difflib.get_close_matches(name, names, n=1, cutoff=0.6)
    return PilotError(f"Yamcs instance {inst} has no parameter {name}" + (f" (did you mean {close[0]}?)" if close else ""))


def fetch_yamcs(src: dict, start: pd.Timestamp, stop: pd.Timestamp, session=None) -> Iterator[Batch]:
    session, base = _session(session), str(src["url"]).rstrip("/")
    if not isinstance(src["parameters"], list) or not src["parameters"]:
        raise PilotError("source.parameters must be a list")
    auth = _auth(src, "Bearer")
    for name in map(str, src["parameters"]):
        url = f"{base}/api/archive/{quote(str(src['instance']), safe='')}/parameters/{quote(name.lstrip('/'))}"
        params = {"start": _iso(start), "stop": _iso(stop), "order": "asc", "limit": 1000}
        seen: set[str] = set()
        while True:
            try:
                data = _json(_call(session, "GET", url, params=params, **auth))
            except HttpError as e:
                if e.status == 404:
                    raise _yamcs_missing(session, base, src, name, auth) from None
                raise
            rows = [(p["generationTime"], yamcs_value(p.get("engValue") or {})) for p in data.get("parameter", [])
                    if p.get("acquisitionStatus") not in ("INVALID", "NOT_RECEIVED") and "generationTime" in p]
            rows = [r for r in rows if r[1] is not None]
            if rows:
                yield _to_batch({name: rows})
            token = data.get("continuationToken")
            if not token:
                break
            if token in seen:
                raise PilotError("Yamcs keeps sending the same page")
            seen.add(token)
            params = {**params, "next": token}


# --------------------------------------------------------------------------- #
# SatNOGS
# --------------------------------------------------------------------------- #


def fetch_satnogs(cfg: PilotConfig, start: pd.Timestamp | None, stop: pd.Timestamp, session=None) -> Iterator[Batch]:
    """Recorded frames (JSON lines) or the SatNOGS DB API (SATNOGS_DB_TOKEN), decoded by satnogs-decoders."""
    import requests

    from src.chronoscope.spacecraft import satnogs

    src = cfg.source
    if "frames" in src:
        path = cfg.path(src["frames"])
        if not path.exists():
            raise PilotError(f"frames file not found: {path}")
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
    elif "norad" in src and start is not None:
        try:
            rows = list(satnogs.fetch_frames(int(src["norad"]), _iso(start), _iso(stop), session=session))
        except PermissionError as e:
            raise PilotError(str(e)) from None
        except requests.RequestException as e:
            raise PilotError(f"SatNOGS DB did not answer: {type(e).__name__}") from None
    else:
        raise PilotError("a satnogs source needs source.frames, or source.norad and source.start")
    try:
        df = satnogs.decode_frames(rows, src["decoder"])
    except ImportError:
        raise PilotError("the SatNOGS decoders are not installed: pip install satnogs-decoders (AGPL licence)") from None
    except KeyError as e:
        raise PilotError(str(e.args[0])) from None
    if df.empty:
        return
    df.index = df.index.tz_localize(None)
    yield {c: s.dropna() for c, s in df.items()}


def prune(store: Store, log=print) -> None:
    """Delete what ``keep_data`` no longer keeps, and say so."""
    if n := store.prune():
        log(f"deleted {n:,} samples from before {store.cut():%Y-%m-%d}, as keep_data ({store.meta['keep_data']}) asks")


# --------------------------------------------------------------------------- #
# All of them
# --------------------------------------------------------------------------- #


def ingest(cfg: PilotConfig, store: Store, *, session=None, log=print) -> dict:
    """
    Bring the store up to date: files that changed, or everything since the last complete fetch.

    ``since`` in the result is the latest sample time before this call (None the first time); ``earliest``
    the earliest time of any sample read in this call (new or not), None if none was.
    """
    since, new, dropped, files = store.last_time(), 0, 0, 0
    store.same_time, store.earliest = 0, None
    if cfg.source["type"] == "ccsds":
        from src.chronoscope.pilot.ccsds import definition, units

        cfg.units = {**units(cfg), **cfg.units}  # the mapping file wins over the XTCE file
        for note in definition(cfg).notes:
            log(f"note: {note}")
    store.configure(cfg)
    if cfg.commands:
        from src.chronoscope.pilot.hints import read_commands

        log(f"read {read_commands(cfg, store):,} commands")
    src = cfg.source
    if src["type"] in ("csv", "parquet", "excel", "ccsds"):
        paths = source_files(cfg)
        if not paths:
            raise PilotError(f"no files found at {cfg.path(src['path'])}")
        tails = store.meta.setdefault("tails", {})  # how far each CSV file was read (files.csv_parts)
        others, broken = [], []
        for p in paths:
            st = p.stat()
            mark, key = [st.st_size, st.st_mtime_ns], str(p.resolve())
            if store.meta["files"].get(key) == mark:
                continue
            if src["type"] == "ccsds":
                from src.chronoscope.pilot.ccsds import read_packets

                batch, skipped, why = read_packets(p, cfg)
                what = "packets skipped: " + "; ".join(f"{n} x {w}" for w, n in why.items())
                parts = [Part(batch, skipped, None, False)]
            else:
                parts = csv_parts(p, cfg, tails.get(key)) if src["type"] == "csv" else (Part(*read_file(p, cfg), None, False) for _ in range(1))
                what = "rows dropped (unreadable)"
            samples, names, bad, only_new = 0, set(), 0, False
            try:
                for part in parts:
                    if only_new and not part.only_new:  # the new lines made no sense alone: the whole file is read
                        samples, bad = 0, 0
                    new += store.append(part.batch)
                    samples, bad, only_new = samples + sum(map(len, part.batch.values())), bad + part.bad, part.only_new
                    names |= set(part.batch)
                    if src["type"] == "csv":  # only once its samples are stored
                        tails[key] = part.tail
            except (PilotError, OSError) as e:
                if isinstance(e, NoColumn) and src.get("skip_other_files"):
                    others.append(p.name)
                    store.meta["files"][key] = mark
                    continue
                if store.arrived is None or isinstance(e, OSError) and e.errno == errno.ENOSPC:
                    raise
                broken.append(e)  # in live mode one broken file must not keep the files after it from being read
                continue
            dropped, files = dropped + bad, files + 1
            store.meta["files"][key] = mark
            store.save()
            log(f"read {p.name}{' (new lines)' if only_new else ''}: {samples:,} samples "
                f"in {len(names)} channels" + (f", {bad} {what}" if bad else ""))
        if broken:
            store.save()
            raise PilotError(str(broken[0]) + (f" (and {len(broken) - 1} more file{'s' * (len(broken) > 2)} that cannot be read)" if len(broken) > 1 else ""))
        if others:
            store.save()
            log(f"left out {len(others)} file{'s' * (len(others) > 1)} with other columns: {', '.join(others[:6])}{', ...' if len(others) > 6 else ''}")
    elif src["type"] in ("kafka", "mqtt"):
        from src.chronoscope.pilot.streams import stream

        s = stream(cfg)
        try:
            for batch in s.batches():
                new += store.append(batch)
            store.save()
            s.done()  # Kafka: only now is our place committed
        finally:
            if src["type"] == "kafka":
                s.close()
        dropped = sum(s.skipped.values())
        log(f"read {s.messages:,} messages" + (", skipped: " + "; ".join(f"{n} x {w}" for w, n in s.skipped.items())
                                               if dropped else ""))
    else:
        start = utc(src["start"]) if "start" in src else None
        stop = now()
        full = stop - utc(store.meta.get("looked_back", "1970-01-01")) >= LOOK_BACK
        looked_back = str(stop) if full else store.meta["looked_back"]
        if store.meta.get("synced_to"):
            again = utc(store.meta["synced_to"]) - (OVERLAP if full else SHORT_OVERLAP)  # re-read samples replace themselves
            start = again if start is None else max(start, again)
        if src["type"] == "satnogs":
            batches = fetch_satnogs(cfg, start, stop, session)
        elif src["type"] == "postgres":
            from src.chronoscope.pilot.streams import fetch_postgres

            batches = fetch_postgres(src, start, stop)
        elif src["type"] == "influxdb":
            batches = fetch_influxdb(src, start, stop, session, log=log)
        else:
            batches = fetch_yamcs(src, start, stop, session)
        waiting: dict[str, list[pd.Series]] = {}
        held = 0
        for batch in batches:
            for c, s in batch.items():
                if cfg.wants(c):
                    waiting.setdefault(c, []).append(s.astype(object))
                    held += len(s)
            if held >= PENDING:
                new, waiting, held = new + store.append({c: pd.concat(x) for c, x in waiting.items()}), {}, 0
        new += store.append({c: pd.concat(x) for c, x in waiting.items()})
        # only now: a fetch that failed halfway is repeated in full
        store.meta["synced_to"], store.meta["looked_back"] = str(stop), looked_back
        store.save()
    return {"new": new, "dropped_rows": dropped, "files": files, "since": since, "same_time": store.same_time,
            "earliest": store.earliest}
