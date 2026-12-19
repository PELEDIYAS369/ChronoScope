"""
Live and database telemetry: PostgreSQL / TimescaleDB tables, Kafka topics and MQTT topics.

    source: {type: postgres, host: db.local, database: ops, table: telemetry, time_column: time,
             user_env: PGUSER, password_env: PGPASSWORD, start: 2026-01-01T00:00:00Z}
    source: {type: kafka, servers: [kafka.local:9092], topics: [sat1.hk], format: json}
    source: {type: mqtt, host: broker.local, topics: [sat1/#], format: json}

All three only read. Passwords come from environment variables named in the mapping file and are refused
over an unencrypted link, except to this computer. tls: true encrypts the link; ca_file trusts the team's own
certificate authority, and cert_file / key_file log in with a client certificate (pilot/tls.py):

    source: {type: mqtt, host: broker.ops.local, topics: [sat1/#], tls: true, ca_file: certs/ops-ca.pem,
             cert_file: certs/chronoscope.pem, key_file: certs/chronoscope.key}

Messages (Kafka, MQTT) are either JSON or raw CCSDS packets:

    format: json      {"time": "...", "volt": 7.1, "eps": {"temp": 20}}  -> channels volt, eps.temp
                      layout: long  ->  {"time": ..., "channel": "volt", "value": 7.1}
                      a message may also hold a list of such objects
    format: ccsds     one or more packets back to back, decoded with the XTCE file (pilot/ccsds.py);
                      needs xtce: and time: exactly as the ccsds source

Kafka: ChronoScope reads as a consumer group and commits its place only after the samples are stored, so a
crash repeats messages (harmless, same timestamps) rather than losing them.

MQTT: in ``pilot watch`` ChronoScope stays subscribed between rounds (QoS 1, persistent session) and stores
what arrived at each round. A single ``pilot ingest`` listens for ``listen_seconds``. MQTT messages are
acknowledged when received, so if ChronoScope stops before a round is stored, those messages are lost; use
Kafka where every sample counts. Brokers also cap what they keep for a client that is away (Mosquitto:
1,000 messages by default).
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections import deque
from typing import Iterator

import pandas as pd

from src.chronoscope.pilot import tls
from src.chronoscope.pilot.config import PilotConfig, PilotError
from src.chronoscope.pilot.files import parse_times

Batch = dict[str, pd.Series]
LOCAL = ("localhost", "127.0.0.1", "::1")
MAX_BUFFER = 2_000_000  # MQTT messages held between rounds; older ones are dropped beyond this
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _env(src: dict, key: str) -> str | None:
    import os

    if key not in src:
        return None
    value = os.environ.get(src[key])
    if not value:
        raise PilotError(f"environment variable {src[key]} (source.{key}) is not set")
    return value


def _secret_ok(src: dict, host: str, encrypted: bool) -> None:
    if (src.get("password_env") or src.get("token_env")) and not encrypted and host not in LOCAL:
        raise PilotError("a password is set but source.tls is off: it would cross the network unencrypted. "
                         "Set tls: true")


def _tls(src: dict):
    return tls.context(src) if src.get("tls") else None


def _said(e: BaseException) -> str:
    """An error in a line, named once (some libraries put their class name in the message already)."""
    text, name = str(e)[:200], type(e).__name__
    return text if text.startswith(name) else f"{name}: {text}" if text else name


def _need(name: str, extra: str):
    try:
        return __import__(name)
    except ImportError:
        raise PilotError(f"this source needs an optional package: pip install \"chronoscope[{extra}]\"") from None


def _rows_to_batch(rows: dict[str, tuple[list, list]], fmt: str | None, tz: str = "UTC") -> Batch:
    out = {}
    for c, (times, values) in rows.items():
        idx = parse_times(pd.Series(times, dtype=object), fmt, tz)
        s = pd.Series(values, index=idx, dtype=object)
        s = s[s.index.notna() & pd.notna(s.to_numpy())]
        if len(s):
            out[c] = s
    return out


# --------------------------------------------------------------------------- #
# PostgreSQL / TimescaleDB
# --------------------------------------------------------------------------- #


def _ident(name: str, what: str) -> str:
    """A safely quoted SQL name; schema.table allowed."""
    parts = str(name).split(".")
    if not all(_IDENT.match(p) for p in parts) or len(parts) > 2:
        raise PilotError(f"source.{what} {name!r} is not a plain table or column name")
    return ".".join(f'"{p}"' for p in parts)


def _connect_postgres(src: dict):
    pg = _need("pg8000", "postgres")
    import pg8000.native  # noqa: F401  (submodule)

    host = str(src.get("host", "localhost"))
    _secret_ok(src, host, bool(src.get("tls")))
    try:
        conn = pg.native.Connection(user=_env(src, "user_env") or src.get("user") or "postgres", host=host,
                                    port=int(src.get("port", 5432)), database=src.get("database"),
                                    password=_env(src, "password_env"), ssl_context=_tls(src), timeout=60,
                                    application_name="chronoscope")
    except Exception as e:  # pg8000 raises its own types; none should show the password
        said = e.args[0].get("M") if e.args and isinstance(e.args[0], dict) else None  # the server's own words
        why = tls.explain(e) or said or _said(e)
        raise PilotError(f"cannot connect to PostgreSQL at {host}: {why}") from None
    conn.run("SET TIME ZONE 'UTC'")
    conn.run("SET default_transaction_read_only = on")
    return conn


def postgres_query(src: dict, columns: list[str]) -> str:
    t = _ident(src["time_column"], "time_column")
    cols = ", ".join([t, *(_ident(c, "columns") for c in columns)])
    where = [f"{t} >= :a", f"{t} < :b"]
    for i, k in enumerate(src.get("filter") or {}):
        where.append(f"{_ident(k, 'filter')} = :f{i}")
    return f"SELECT {cols} FROM {_ident(src['table'], 'table')} WHERE {' AND '.join(where)} ORDER BY {t}"


def _postgres_columns(conn, src: dict) -> list[str]:
    if src.get("layout", "wide") == "long":
        ch = src["channel_column"]
        return [*(ch if isinstance(ch, list) else [ch]), src["value_column"]]
    if src.get("columns"):
        return list(src["columns"])
    table = str(src["table"]).split(".")
    schema, name = (table if len(table) == 2 else ["", table[0]])
    rows = conn.run("SELECT column_name FROM information_schema.columns WHERE table_name = :n "
                    "AND (:s = '' OR table_schema = :s) ORDER BY ordinal_position", n=name, s=schema)
    skip = {src["time_column"], *(src.get("filter") or {})}
    cols = [r[0] for r in rows if r[0] not in skip]
    if not cols:
        raise PilotError(f"table {src['table']} not found, or it has no columns besides the time")
    return cols


def fetch_postgres(src: dict, start: pd.Timestamp, stop: pd.Timestamp, conn=None) -> Iterator[Batch]:
    step = pd.Timedelta(days=float(src.get("chunk_days", 1)))
    if step <= pd.Timedelta(0):
        raise PilotError("source.chunk_days must be above 0")
    conn = conn or _connect_postgres(src)
    columns = _postgres_columns(conn, src)
    sql = postgres_query(src, columns)
    filt = {f"f{i}": v for i, v in enumerate((src.get("filter") or {}).values())}
    long = src.get("layout", "wide") == "long"
    nch = len(columns) - 1 if long else 0
    a = start
    while a < stop:
        b = min(a + step, stop)
        try:
            result = conn.run(sql, a=a.to_pydatetime(), b=b.to_pydatetime(), **filt)
        except Exception as e:
            raise PilotError(f"PostgreSQL refused the query: {str(e)[:300]}") from None
        rows: dict[str, tuple[list, list]] = {}
        for r in result:
            t = r[0]
            if long:
                name, v = ".".join(str(x) for x in r[1:1 + nch]), r[-1]
                if v is not None:
                    tt, vv = rows.setdefault(name, ([], []))
                    tt.append(t)
                    vv.append(v)
            else:
                for c, v in zip(columns, r[1:]):
                    if v is not None:
                        tt, vv = rows.setdefault(c, ([], []))
                        tt.append(t)
                        vv.append(v)
        yield _rows_to_batch({c: (t, [float(x) if _is_decimal(x) else x for x in v]) for c, (t, v) in rows.items()},
                             None)
        a = b


def _is_decimal(x) -> bool:
    from decimal import Decimal

    return isinstance(x, Decimal)


# --------------------------------------------------------------------------- #
# Messages
# --------------------------------------------------------------------------- #


def _flatten(obj: dict, prefix: str = "") -> Iterator[tuple[str, object]]:
    for k, v in obj.items():
        name = f"{prefix}{k}"
        if isinstance(v, dict):
            yield from _flatten(v, name + ".")
        elif v is None or isinstance(v, list):
            continue
        else:
            yield name, v


class Messages:
    """Turns message payloads into a batch; counts the ones it could not read."""

    def __init__(self, cfg: PilotConfig) -> None:
        self.cfg, self.src = cfg, cfg.source
        self.fmt = self.src.get("format", "json")
        self.rows: dict[str, tuple[list, list]] = {}
        self.ccsds: list[Batch] = []
        self.skipped: dict[str, int] = {}
        self.count = 0

    def _skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1

    def add(self, payload: bytes, topic: str = "", stamp: pd.Timestamp | None = None) -> None:
        self.count += 1
        prefix = f"{topic}/" if self.src.get("topic_in_name") and topic else ""
        if self.fmt == "ccsds":
            from src.chronoscope.pilot.ccsds import decode_bytes

            batch, skipped = decode_bytes(payload, self.cfg)
            for k, n in skipped.items():
                self.skipped[k] = self.skipped.get(k, 0) + n
            self.ccsds.append({prefix + c: s for c, s in batch.items()} if prefix else batch)
            return
        try:
            data = json.loads(payload)
        except (ValueError, UnicodeDecodeError):
            return self._skip("not JSON")
        items = data if isinstance(data, list) else [data]
        tkey = self.src.get("time_key", "time")
        for obj in items:
            if not isinstance(obj, dict):
                self._skip("not a JSON object")
                continue
            t = obj.get(tkey)
            if t is None:
                if stamp is not None and "time_key" not in self.src and "time_format" not in self.src:
                    t = stamp.isoformat() + "Z"  # Kafka's own timestamp, only if the mapping file names no time
                else:
                    self._skip(f"no {tkey!r} in the message")
                    continue
            if self.src.get("layout", "wide") == "long":
                ck, vk = self.src.get("channel_key", "channel"), self.src.get("value_key", "value")
                if ck not in obj or obj.get(vk) is None:
                    self._skip(f"no {ck!r} or {vk!r} in the message")
                    continue
                pairs = [(str(obj[ck]), obj[vk])]
            else:
                pairs = [(k, v) for k, v in _flatten(obj) if k != tkey]
            for name, v in pairs:
                name = prefix + name
                if self.cfg.wants(name):
                    tt, vv = self.rows.setdefault(name, ([], []))
                    tt.append(t)
                    vv.append(v)

    def batch(self) -> Batch:
        fmt = self.src.get("time_format")
        out = _rows_to_batch(self.rows, fmt, self.src.get("timezone", "UTC"))
        for b in self.ccsds:
            for c, s in b.items():
                out[c] = pd.concat([out[c], s]) if c in out else s
        self.rows, self.ccsds = {}, []
        return out


# --------------------------------------------------------------------------- #
# Kafka
# --------------------------------------------------------------------------- #


def _kafka_consumer(src: dict, topics: list, **settings):
    """A KafkaConsumer with the mapping file's servers, TLS and login; a failure says why, if it can."""
    _need("kafka", "kafka")
    from kafka import KafkaConsumer

    servers = src["servers"] if isinstance(src["servers"], list) else [src["servers"]]
    hosts = {str(s).rsplit(":", 1)[0] for s in servers}
    _secret_ok(src, next(iter(hosts)) if len(hosts) == 1 else "", bool(src.get("tls")))
    user, password = _env(src, "user_env"), _env(src, "password_env")
    kw = {"security_protocol": ("SASL_SSL" if src.get("tls") else "SASL_PLAINTEXT") if user else
          ("SSL" if src.get("tls") else "PLAINTEXT")}
    if src.get("tls"):
        kw["ssl_context"] = _tls(src)
    if user:
        kw.update(sasl_mechanism=src.get("sasl", "SCRAM-SHA-512"), sasl_plain_username=user,
                  sasl_plain_password=password or "")
    try:
        return KafkaConsumer(*topics, bootstrap_servers=servers, enable_auto_commit=False, **settings, **kw)
    except Exception as e:
        why, found = _said(e), None
        if src.get("tls"):  # the Kafka library only logs why a TLS connection failed; find out ourselves
            host, sep, port = str(servers[0]).rpartition(":")
            host, port = (host, port) if sep else (port, "9092")
            found = tls.probe(host.strip("[]"), int(port), kw["ssl_context"], client_cert="cert_file" in src)
        if found:
            why = found
        elif user:  # a refused login, too, is only logged
            why += f"; if the brokers are reachable, check the user and password ({kw['sasl_mechanism']})"
        raise PilotError(f"cannot reach Kafka at {', '.join(servers)}: {why}") from None


class KafkaStream:
    """Read what is waiting in the topics, then commit once the caller has stored it."""

    def __init__(self, cfg: PilotConfig, consumer=None) -> None:
        self.cfg, self.src = cfg, cfg.source
        self.consumer = consumer or _kafka_consumer(
            self.src, self.src["topics"], group_id=self.src.get("group", "chronoscope"),
            auto_offset_reset=self.src.get("from", "earliest"), client_id="chronoscope")

    def batches(self, idle: float | None = None, most: float | None = None) -> Iterator[Batch]:
        idle = float(self.src.get("idle_seconds", 5) if idle is None else idle)
        most = float(self.src.get("max_seconds", 120) if most is None else most)
        msgs, begun, last = Messages(self.cfg), time.monotonic(), time.monotonic()
        self.skipped = msgs.skipped
        while time.monotonic() - begun < most:
            got = self.consumer.poll(timeout_ms=1000, max_records=5000)
            if not got:
                if time.monotonic() - last >= idle:
                    break
                continue
            last = time.monotonic()
            for records in got.values():
                for r in records:
                    stamp = pd.Timestamp(r.timestamp, unit="ms") if r.timestamp and r.timestamp > 0 else None
                    msgs.add(r.value or b"", r.topic, stamp)
            if msgs.count >= 50_000:
                yield msgs.batch()
                msgs.count = 0
        self.messages = msgs.count
        yield msgs.batch()

    def done(self) -> None:
        """Everything read so far is stored: remember our place."""
        self.consumer.commit()

    def close(self) -> None:
        self.consumer.close()


def peek_kafka(cfg: PilotConfig, last: int = 100, seconds: float = 20) -> dict:
    """
    The last ``last`` messages of each partition (``pilot try``). Read without a consumer group, so nothing
    is committed and the group's place, where ``pilot watch`` goes on, does not move.
    """
    _need("kafka", "kafka")
    from kafka import TopicPartition

    src = cfg.source
    c = _kafka_consumer(src, [], group_id=None, client_id="chronoscope-try")
    try:
        have = c.topics()
        missing = [t for t in src["topics"] if t not in have]
        if missing:
            listed = sorted(t for t in have if not t.startswith("_"))
            raise PilotError(f"topic {', '.join(missing)} is not on the brokers"
                             + (f" (they have: {', '.join(listed[:20])})" if listed else ""))
        parts = [TopicPartition(t, p) for t in src["topics"] for p in sorted(c.partitions_for_topic(t) or ())]
        c.assign(parts)
        begin, end = c.beginning_offsets(parts), c.end_offsets(parts)
        left = {}
        for tp in parts:
            first = max(begin[tp], end[tp] - last)
            c.seek(tp, first)
            if end[tp] > first:
                left[tp] = end[tp]
        msgs, begun, quiet = Messages(cfg), time.monotonic(), 0
        while left and time.monotonic() - begun < seconds:
            got = c.poll(timeout_ms=1000, max_records=5000)
            quiet = 0 if got else quiet + 1
            if quiet >= 3:  # nothing more comes: the last offsets hold no message (transaction markers, compaction)
                left.clear()
            for tp, records in got.items():
                for r in records:
                    stamp = pd.Timestamp(r.timestamp, unit="ms") if r.timestamp and r.timestamp > 0 else None
                    msgs.add(r.value or b"", r.topic, stamp)
                    if r.offset + 1 >= left.get(tp, 0):
                        left.pop(tp, None)
        return {"batch": msgs.batch(), "messages": msgs.count, "skipped": msgs.skipped, "partitions": len(parts),
                "kept": sum(end[tp] - begin[tp] for tp in parts), "unread": len(left)}
    finally:
        c.close()


# --------------------------------------------------------------------------- #
# MQTT
# --------------------------------------------------------------------------- #

_MQTT: dict[str, "MqttStream"] = {}


class MqttStream:
    """Stays subscribed; each round takes what arrived since the last one."""

    def __init__(self, cfg: PilotConfig, client=None, trial: bool = False) -> None:
        self.cfg, self.src = cfg, cfg.source
        self.trial = trial  # pilot try: a fresh client id and a clean session, so 'pilot watch' loses nothing
        self.buffer: deque = deque()
        self.lock = threading.Lock()
        self.dropped = 0
        self.connected = threading.Event()
        self.answered = threading.Event()  # the broker accepted or refused the login
        self.error: str | None = None
        self.fresh = True
        self.client = client or self._client()

    def _client(self):
        _need("paho", "mqtt")
        import paho.mqtt.client as mqtt

        src = self.src
        host = str(src["host"])
        _secret_ok(src, host, bool(src.get("tls")))
        name = f"chronoscope-try-{secrets.token_hex(4)}" if self.trial else src.get("client_id", "chronoscope")
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=name, clean_session=self.trial)
        user = _env(src, "user_env")
        if user:
            c.username_pw_set(user, _env(src, "password_env"))
        ctx, port = _tls(src), int(src.get("port", 8883 if src.get("tls") else 1883))
        if ctx:
            c.tls_set_context(ctx)
        c.on_connect = self._on_connect
        c.on_message = self._on_message
        try:
            c.connect(host, port, keepalive=60)
        except Exception as e:
            why = tls.explain(e) or _said(e)
            raise PilotError(f"cannot reach MQTT broker {host}: {why}") from None
        c.loop_start()
        if not self.answered.wait(30) or not self.connected.is_set():
            c.loop_stop()
            # a broker that wants a client certificate drops the connection without an MQTT answer
            why = self.error or (ctx and tls.probe(host, port, ctx, client_cert="cert_file" in src)) or "no answer in 30 s"
            raise PilotError(f"MQTT broker {host} did not accept the connection: {why}")
        return c

    def _on_connect(self, client, userdata, flags, reason, properties=None):
        if getattr(reason, "is_failure", False):
            self.error = str(reason)
            self.answered.set()
            return
        topics = self.src["topics"] if isinstance(self.src["topics"], list) else [self.src["topics"]]
        client.subscribe([(str(t), 1) for t in topics])  # again after every reconnect
        self.connected.set()
        self.answered.set()

    def _on_message(self, client, userdata, msg):
        with self.lock:
            if len(self.buffer) >= MAX_BUFFER:
                self.buffer.popleft()
                self.dropped += 1
            self.buffer.append((msg.topic, bytes(msg.payload)))

    def batches(self, idle: float | None = None, most: float | None = None) -> Iterator[Batch]:
        if self.fresh:  # a first round listens a while, so that a single 'pilot ingest' gets something
            time.sleep(float(self.src.get("listen_seconds", 20) if most is None else most))
            self.fresh = False
        with self.lock:
            taken, self.buffer = self.buffer, deque()
            dropped, self.dropped = self.dropped, 0
        msgs = Messages(self.cfg)
        if dropped:
            msgs.skipped[f"dropped: more than {MAX_BUFFER:,} messages waited"] = dropped
        self.skipped = msgs.skipped
        for topic, payload in taken:
            msgs.add(payload, topic)
        self.messages = msgs.count
        yield msgs.batch()

    def done(self) -> None:
        pass

    def close(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()


def peek_mqtt(cfg: PilotConfig, seconds: float = 20) -> dict:
    """
    What arrives in ``seconds`` (retained messages at once), for ``pilot try``: with a client id of its own
    and a clean session, so the persistent session of ``pilot watch`` keeps the messages queued for it.
    """
    s = MqttStream(cfg, trial=True)
    try:
        batch = next(s.batches(most=seconds))
        return {"batch": batch, "messages": s.messages, "skipped": s.skipped}
    finally:
        s.close()


def stream(cfg: PilotConfig):
    """The stream for this mapping file, kept open between rounds of 'pilot watch' (MQTT)."""
    if cfg.source["type"] == "kafka":
        return KafkaStream(cfg)
    key = json.dumps(cfg.source, sort_keys=True, default=str)
    if key not in _MQTT:
        _MQTT[key] = MqttStream(cfg)
    s = _MQTT[key]
    s.cfg = cfg
    return s


# --------------------------------------------------------------------------- #
# Mapping-file checks
# --------------------------------------------------------------------------- #

def check_config(src: dict) -> None:
    kind = src["type"]
    if kind == "postgres":
        _ident(src["table"], "table")
        _ident(src["time_column"], "time_column")
        if src.get("layout", "wide") not in ("wide", "long"):
            raise PilotError("source.layout must be wide or long")
        if src.get("layout") == "long" and not {"channel_column", "value_column"} <= set(src):
            raise PilotError("a long layout needs source.channel_column and source.value_column")
        if src.get("filter") is not None and not isinstance(src["filter"], dict):
            raise PilotError("source.filter must be 'column: value' settings")
        return
    if isinstance(src.get("topics"), str):
        src["topics"] = [src["topics"]]
    if not isinstance(src.get("topics"), list) or not src["topics"]:
        raise PilotError("source.topics must be a list of topics")
    fmt = src.get("format", "json")
    if fmt not in ("json", "ccsds"):
        raise PilotError("source.format must be json or ccsds")
    if fmt == "ccsds":
        if not {"xtce", "time"} <= set(src):
            raise PilotError("format: ccsds needs source.xtce and source.time, as for the ccsds source")
        from src.chronoscope.pilot.ccsds import check_config as ccsds_check

        ccsds_check(src)
    if src.get("layout", "wide") not in ("wide", "long"):
        raise PilotError("source.layout must be wide or long")
