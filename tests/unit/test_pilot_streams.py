"""PostgreSQL/TimescaleDB, Kafka and MQTT readers with stand-in servers. Real servers: tests/live (CI)."""

import json
from collections import namedtuple
from decimal import Decimal

import pandas as pd
import pytest

from src.chronoscope.pilot import streams as st
from src.chronoscope.pilot.config import PilotConfig, PilotError, load_config
from src.chronoscope.pilot.sources import ingest
from src.chronoscope.pilot.store import Store

from tests.unit.test_pilot_ccsds import XTCE, power


def cfg(**src):
    return PilotConfig(name="t", source=src, base=__import__("pathlib").Path("."))


# -- messages ----------------------------------------------------------------- #

def test_json_wide_nested_and_list():
    m = st.Messages(cfg(type="mqtt", format="json"))
    m.add(json.dumps({"time": "2026-01-01T00:00:00Z", "volt": 7.1, "eps": {"temp": 20, "mode": "SAFE"},
                      "skip": None, "arr": [1, 2]}).encode())
    m.add(json.dumps([{"time": "2026-01-01T00:00:01Z", "volt": 7.2}]).encode())
    b = m.batch()
    assert set(b) == {"volt", "eps.temp", "eps.mode"}
    assert list(b["volt"]) == [7.1, 7.2] and b["volt"].index[1] == pd.Timestamp("2026-01-01T00:00:01")
    assert m.batch() == {}  # emptied


def test_json_long_topic_names_unix_time_and_skips():
    m = st.Messages(cfg(type="mqtt", layout="long", time_key="t", time_format="unix_ms", topic_in_name=True))
    m.add(json.dumps({"t": 1767225600000, "channel": "volt", "value": 7}).encode(), "sat1/eps")
    m.add(b"not json", "sat1/eps")
    m.add(json.dumps({"channel": "volt", "value": 7}).encode(), "sat1/eps")
    m.add(json.dumps({"t": 1, "value": 7}).encode(), "sat1/eps")
    b = m.batch()
    assert list(b) == ["sat1/eps/volt"] and b["sat1/eps/volt"].index[0] == pd.Timestamp("2026-01-01")
    assert sum(m.skipped.values()) == 3 and "not JSON" in m.skipped


def test_kafka_timestamp_used_only_when_no_time_is_named():
    m = st.Messages(cfg(type="kafka"))
    m.add(b'{"volt": 1}', "t", pd.Timestamp("2026-02-01T10:00:00"))
    assert m.batch()["volt"].index[0] == pd.Timestamp("2026-02-01T10:00:00")
    m = st.Messages(cfg(type="kafka", time_key="time"))
    m.add(b'{"volt": 1}', "t", pd.Timestamp("2026-02-01T10:00:00"))
    assert m.batch() == {} and m.skipped


def test_ccsds_payload():
    c = cfg(type="mqtt", format="ccsds", xtce=str(XTCE),
            time={"epoch": "2000-01-01T12:00:00Z", "parts": {"COARSE": 1, "FINE": 2 ** -16}})
    m = st.Messages(c)
    m.add(power(coarse=5, volt_raw=600) + power(coarse=6, volt_raw=700))
    b = m.batch()
    assert list(b["batt_v"]) == pytest.approx([6.5, 7.5]) and set(b["mode"]) == {"NOMINAL"}


def test_include_exclude_apply():
    c = cfg(type="mqtt")
    c.exclude = ["eps.*"]
    m = st.Messages(c)
    m.add(b'{"time": "2026-01-01", "volt": 1, "eps": {"t": 2}}')
    assert set(m.batch()) == {"volt"}


# -- PostgreSQL ------------------------------------------------------------------ #

def test_query_quotes_names_and_refuses_sql():
    src = {"table": "public.telemetry", "time_column": "time", "filter": {"sat": "SAT1"}}
    q = st.postgres_query(src, ["volt", "temp"])
    assert q == ('SELECT "time", "volt", "temp" FROM "public"."telemetry" WHERE "time" >= :a AND "time" < :b '
                 'AND "sat" = :f0 ORDER BY "time"')
    for bad in ('x; DROP TABLE y', 'a"b', "a.b.c", "1abc"):
        with pytest.raises(PilotError, match="plain"):
            st.postgres_query({**src, "table": bad}, ["v"])


class FakeConn:
    def __init__(self, rows, columns=("time", "volt", "mode")):
        self.rows, self.columns, self.calls = rows, columns, []

    def run(self, sql, **kw):
        self.calls.append((sql, kw))
        if "information_schema" in sql:
            return [[c] for c in self.columns]
        return [r for r in self.rows if kw["a"] <= r[0].replace(tzinfo=None) < kw["b"]]


def test_fetch_postgres_wide_finds_columns_and_chunks():
    t0 = pd.Timestamp("2026-01-01")
    rows = [[(t0 + pd.Timedelta(hours=h)).to_pydatetime(), Decimal("7.5"), "NOMINAL" if h < 30 else None]
            for h in range(48)]
    conn = FakeConn(rows)
    got = list(st.fetch_postgres({"table": "hk", "time_column": "time"}, t0, t0 + pd.Timedelta(days=2), conn))
    assert len(got) == 2  # one query per day
    volt = pd.concat([b["volt"] for b in got])
    assert len(volt) == 48 and volt.iloc[0] == 7.5 and isinstance(volt.iloc[0], float)
    assert sum(len(b.get("mode", [])) for b in got) == 30


def test_fetch_postgres_long_with_two_name_columns():
    t0 = pd.Timestamp("2026-01-01")
    rows = [[t0.to_pydatetime(), "eps", "volt", 7.0], [t0.to_pydatetime(), "obc", "mode", "SAFE"]]
    src = {"table": "hk", "time_column": "time", "layout": "long", "channel_column": ["sub", "name"],
           "value_column": "value"}
    b = next(st.fetch_postgres(src, t0, t0 + pd.Timedelta(hours=1), FakeConn(rows)))
    assert set(b) == {"eps.volt", "obc.mode"}


def test_password_refused_without_tls(monkeypatch):
    monkeypatch.setenv("PW", "secret")
    with pytest.raises(PilotError, match="unencrypted"):
        st._secret_ok({"password_env": "PW"}, "db.example.org", False)
    st._secret_ok({"password_env": "PW"}, "localhost", False)
    st._secret_ok({"password_env": "PW"}, "db.example.org", True)


def test_missing_package_is_explained(monkeypatch):
    import builtins
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda n, *a, **k: (_ for _ in ()).throw(ImportError())
                        if n == "pg8000" else real(n, *a, **k))
    with pytest.raises(PilotError, match=r"chronoscope\[postgres\]"):
        st._need("pg8000", "postgres")


# -- Kafka ---------------------------------------------------------------------- #

Rec = namedtuple("Rec", "topic value timestamp")


class FakeConsumer:
    def __init__(self, polls):
        self.polls, self.committed, self.closed = list(polls), 0, False

    def poll(self, timeout_ms, max_records):
        return self.polls.pop(0) if self.polls else {}

    def commit(self):
        self.committed += 1

    def close(self):
        self.closed = True


def test_kafka_reads_until_idle_and_commits_after_storing(tmp_path, monkeypatch):
    recs = [Rec("hk", json.dumps({"time": f"2026-01-01T00:00:0{i}Z", "volt": i}).encode(), 0) for i in range(5)]
    fake = FakeConsumer([{"p0": recs[:3]}, {"p0": recs[3:]}])
    path = tmp_path / "k.yaml"
    path.write_text("source: {type: kafka, servers: [localhost:9092], topics: hk, idle_seconds: 0}\n")
    c = load_config(path)
    store = Store(tmp_path / "s", create=True)
    order = []
    s = object.__new__(st.KafkaStream)
    s.cfg, s.src, s.consumer = c, c.source, fake
    real_append = store.append
    monkeypatch.setattr(store, "append", lambda b: order.append("append") or real_append(b))
    monkeypatch.setattr(fake, "commit", lambda: order.append("commit"))
    monkeypatch.setattr(st, "stream", lambda cfg: s)
    out = ingest(c, store, log=lambda *_: None)
    assert out["new"] == 5 and store.load("volt")[1].tolist() == [0, 1, 2, 3, 4]
    assert order[-1] == "commit" and "append" in order and fake.closed


def test_kafka_does_not_commit_when_storing_fails(tmp_path, monkeypatch):
    fake = FakeConsumer([{"p": [Rec("hk", b'{"time": "2026-01-01", "v": 1}', 0)]}])
    c = cfg(type="kafka", topics=["hk"], idle_seconds=0)
    s = object.__new__(st.KafkaStream)
    s.cfg, s.src, s.consumer = c, c.source, fake
    store = Store(tmp_path / "s", create=True)
    monkeypatch.setattr(store, "append", lambda b: (_ for _ in ()).throw(OSError("disk full")))
    monkeypatch.setattr(st, "stream", lambda cfg: s)
    with pytest.raises(OSError):
        ingest(c, store, log=lambda *_: None)
    assert fake.committed == 0 and fake.closed


def test_kafka_failure_named_once_with_a_login_hint(monkeypatch):
    """kafka-python reports a refused login only as a timeout, with its class name already in the message."""
    import sys
    import types

    class KafkaTimeoutError(Exception):
        def __str__(self):
            return "KafkaTimeoutError: Unable to bootstrap from ['localhost:9093']"

    def consumer(*topics, **kw):
        assert kw["security_protocol"] == "SASL_PLAINTEXT" and kw["sasl_mechanism"] == "SCRAM-SHA-512"
        raise KafkaTimeoutError()
    monkeypatch.setitem(sys.modules, "kafka", types.SimpleNamespace(KafkaConsumer=consumer))
    monkeypatch.setenv("KU", "reader")
    monkeypatch.setenv("KP", "pw")
    c = cfg(type="kafka", servers=["localhost:9093"], topics=["x"], user_env="KU", password_env="KP")
    with pytest.raises(PilotError) as e:
        st.KafkaStream(c)
    assert str(e.value) == ("cannot reach Kafka at localhost:9093: KafkaTimeoutError: Unable to bootstrap from "
                            "['localhost:9093']; if the brokers are reachable, check the user and password "
                            "(SCRAM-SHA-512)")


# -- MQTT ----------------------------------------------------------------------- #

Msg = namedtuple("Msg", "topic payload")


def test_mqtt_keeps_what_arrives_between_rounds(monkeypatch):
    s = st.MqttStream(cfg(type="mqtt", host="localhost", topics=["sat/#"], listen_seconds=0), client=object())
    s._on_message(None, None, Msg("sat/eps", b'{"time": "2026-01-01T00:00:00Z", "volt": 7}'))
    b = next(s.batches())
    assert list(b["volt"]) == [7] and s.messages == 1
    assert next(s.batches()) == {}  # nothing new
    s._on_message(None, None, Msg("sat/eps", b'{"time": "2026-01-01T00:00:01Z", "volt": 8}'))
    assert list(next(s.batches())["volt"]) == [8]


def test_mqtt_buffer_cap_is_reported(monkeypatch):
    monkeypatch.setattr(st, "MAX_BUFFER", 3)
    s = st.MqttStream(cfg(type="mqtt", host="localhost", topics=["x"], listen_seconds=0), client=object())
    for i in range(5):
        s._on_message(None, None, Msg("x", json.dumps({"time": f"2026-01-01T00:00:0{i}Z", "v": i}).encode()))
    b = next(s.batches())
    assert list(b["v"]) == [2, 3, 4] and any("dropped" in k for k in s.skipped)


def test_mqtt_resubscribes_on_connect():
    s = st.MqttStream(cfg(type="mqtt", host="localhost", topics=["a", "b/#"]), client=object())

    class C:
        def subscribe(self, topics):
            self.topics = topics
    c = C()
    s._on_connect(c, None, None, type("R", (), {"is_failure": False})())
    assert c.topics == [("a", 1), ("b/#", 1)] and s.connected.is_set()


# -- mapping file ------------------------------------------------------------------ #

@pytest.mark.parametrize("text,msg", [
    ("source: {type: postgres, table: 'a;b', time_column: t, start: 2026-01-01}", "plain"),
    ("source: {type: postgres, table: hk, time_column: t}", "start"),
    ("source: {type: postgres, table: hk, time_column: t, start: 2026-01-01, layout: long}", "channel_column"),
    ("source: {type: kafka, servers: [a:9092], topics: []}", "topics"),
    ("source: {type: mqtt, host: b, topics: [x], format: xml}", "json or ccsds"),
    ("source: {type: mqtt, host: b, topics: [x], format: ccsds}", "xtce"),
    ("source: {type: mqtt, host: b, topics: [x], bogus: 1}", "unknown setting"),
])
def test_config_mistakes(tmp_path, text, msg):
    p = tmp_path / "c.yaml"
    p.write_text(text)
    with pytest.raises(PilotError, match=msg):
        load_config(p)


def test_good_configs(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("source: {type: mqtt, host: b, topics: sat/#, format: json, layout: long}")
    assert load_config(p).source["topics"] == ["sat/#"]
    p.write_text("source: {type: postgres, host: db, database: ops, table: public.hk, time_column: time, "
                 "start: 2026-01-01, filter: {sat: SAT1}}")
    load_config(p)
