"""
Where telemetry comes from. ``fetch_*`` yield batches {channel: values indexed by naive-UTC time}.

CI tests the InfluxDB 1 and 2 and Yamcs readers on real servers (tests/live), with logins, and InfluxDB 2
over HTTPS with a certificate from the team's own authority (ca_file, pilot/tls.py). OpenC3 COSMOS: export
with its Data Extractor and use the csv source. Raw CCSDS packet files: the ccsds source, decoded with the
team's XTCE file (pilot/ccsds.py). PostgreSQL/TimescaleDB, Kafka and MQTT: pilot/streams.py.

All readers only read. Passwords and tokens come from environment variables that the mapping file
names (token_env, ...); they are never written to disk or printed.
"""

from __future__ import annotations

import csv
import io
import json
import os
import time
from typing import Iterator
from urllib.parse import quote, urlparse

import pandas as pd

from src.chronoscope.pilot import tls
from src.chronoscope.pilot.config import PilotConfig, PilotError, utc
from src.chronoscope.pilot.files import parse_times, read_csv_new, read_file, source_files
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


def _session(session):
    if session is None:
        import requests
        session = requests.Session()
    return session


def _call(session, method: str, url: str, **kw):
    import requests

    host = urlparse(url).netloc.split("@")[-1]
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
        raise PilotError(f"{host} refused access ({resp.status_code}): check the token or password")
    if resp.status_code != 200:
        raise PilotError(f"{host} answered {resp.status_code}: {resp.text[:200]}")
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


def flux_query(src: dict, a: pd.Timestamp, b: pd.Timestamp) -> str:
    def q(x):
        return json.dumps(str(x), ensure_ascii=False).replace("${", "\\${")  # ${ would interpolate in Flux

    which = " or ".join(f"r._measurement == {q(m)}" for m in src["measurements"])
    return f"from(bucket: {q(src['bucket'])}) |> range(start: {_iso(a)}, stop: {_iso(b)}) |> filter(fn: (r) => {which})"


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


def parse_influxql(payload: dict, tags: list[str]) -> dict[str, list[tuple]]:
    """InfluxDB 1 JSON answer, times in milliseconds."""
    rows: dict[str, list[tuple]] = {}
    for res in [payload, *payload.get("results", [])]:
        if res.get("error"):
            raise PilotError(f"InfluxDB error: {res['error']}")
        if res.get("partial") or any(s.get("partial") for s in res.get("series", [])):
            raise PilotError("InfluxDB cut the answer short: lower source.chunk_days")
        for s in res.get("series", []):
            extra = [str(s.get("tags", {})[t]) for t in tags if s.get("tags", {}).get(t)]
            ti = s["columns"].index("time")
            for k, name in enumerate(s["columns"]):
                got = [(str(pd.Timestamp(v[ti], unit="ms")), v[k]) for v in s.get("values", []) if v[k] is not None]
                if k != ti and got:
                    rows.setdefault(".".join([s["name"], name, *extra]), []).extend(got)
    return rows


def fetch_influxdb(src: dict, start: pd.Timestamp, stop: pd.Timestamp, session=None) -> Iterator[Batch]:
    session, base, version = _session(session), str(src["url"]).rstrip("/"), int(src.get("version", 2))
    need = {1: ["database"], 2: ["org", "bucket"]}.get(version)
    if need is None:
        raise PilotError("source.version must be 1 or 2")
    if any(k not in src for k in need):
        raise PilotError(f"InfluxDB {version} needs: {', '.join('source.' + k for k in need)}")
    if not isinstance(src["measurements"], list) or not src["measurements"]:
        raise PilotError("source.measurements must be a list")
    tags, step = src.get("channel_tags", []), pd.Timedelta(days=float(src.get("chunk_days", 1)))
    if step <= pd.Timedelta(0):
        raise PilotError("source.chunk_days must be above 0")
    auth = _auth(src, "Token")
    a = start
    while a < stop:
        b = min(a + step, stop)
        if version == 2:
            headers = {"Content-Type": "application/vnd.flux", "Accept": "application/csv", **auth.get("headers", {})}
            resp = _call(session, "POST", f"{base}/api/v2/query", params={"org": src["org"]},
                         data=flux_query(src, a, b).encode(), **{**auth, "headers": headers})
            rows = parse_flux_csv(resp.text, tags)
        else:
            rows = {}
            for m in src["measurements"]:
                name = '"' + str(m).replace("\\", "\\\\").replace('"', '\\"') + '"'
                q = f"SELECT * FROM {name} WHERE time >= '{_iso(a)}' AND time < '{_iso(b)}' GROUP BY *"
                resp = _call(session, "GET", f"{base}/query", params={"db": src["database"], "q": q, "epoch": "ms"}, **auth)
                rows.update(parse_influxql(_json(resp), tags))
        yield _to_batch(rows)
        a = b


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
            data = _json(_call(session, "GET", url, params=params, **auth))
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
    if src["type"] in ("csv", "parquet", "ccsds"):
        paths = source_files(cfg)
        if not paths:
            raise PilotError(f"no files found at {cfg.path(src['path'])}")
        tails = store.meta.setdefault("tails", {})  # how far each CSV file was read (files.read_csv_new)
        for p in paths:
            st = p.stat()
            mark, key, only_new = [st.st_size, st.st_mtime_ns], str(p.resolve()), False
            if store.meta["files"].get(key) == mark:
                continue
            if src["type"] == "ccsds":
                from src.chronoscope.pilot.ccsds import read_packets

                batch, bad, why = read_packets(p, cfg)
                what = "packets skipped: " + "; ".join(f"{n} x {w}" for w, n in why.items())
            elif src["type"] == "csv":
                batch, bad, tail, only_new = read_csv_new(p, cfg, tails.get(key))
                what = "rows dropped (unreadable time)"
            else:
                batch, bad = read_file(p, cfg)
                what = "rows dropped (unreadable time)"
            new, dropped, files = new + store.append(batch), dropped + bad, files + 1
            if src["type"] == "csv":  # only once its samples are stored
                tails[key] = tail
            store.meta["files"][key] = mark
            store.save()
            log(f"read {p.name}{' (new lines)' if only_new else ''}: {sum(map(len, batch.values())):,} samples "
                f"in {len(batch)} channels" + (f", {bad} {what}" if bad else ""))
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
        else:
            if src["type"] == "postgres":
                from src.chronoscope.pilot.streams import fetch_postgres as fetch
            else:
                fetch = fetch_influxdb if src["type"] == "influxdb" else fetch_yamcs
            batches = fetch(src, start, stop, session) if src["type"] != "postgres" else fetch(src, start, stop)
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
