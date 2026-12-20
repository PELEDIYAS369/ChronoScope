"""pilot try: a mapping file checked before the first import; nothing is stored, no stream place moves."""

import hashlib
import hmac
import json
import sys
import types
from collections import namedtuple

import pandas as pd

from src.chronoscope.pilot import cli
from src.chronoscope.pilot import notify as nt
from src.chronoscope.pilot import sources
from src.chronoscope.pilot import streams as st
from src.chronoscope.pilot import trial
from src.chronoscope.pilot.config import load_config
from tests.unit.test_pilot_notify import Posted

ROWS = ["time,BATT_V,TEMP_1,MODE", "2026-01-01T00:00:00Z,7.1,20,NOMINAL", "2026-01-01T00:01:00Z,7.2,21,NOMINAL"]


def _mapping(tmp_path, text):
    p = tmp_path / "sat.yaml"
    p.write_text(text)
    return p


def _csv(tmp_path, rows=ROWS, name="hk.csv"):
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / name).write_text("\n".join(rows) + "\n")


def _run(path, **kw):
    return trial.run(load_config(path), **kw)


def _lines(t):
    return [f"{f.level} {f.what}: {f.text}" for f in t.findings]


CSV_SOURCE = "name: DemoSat\nsource: {type: csv, path: data, time_column: time}\n"


# -- the data source ------------------------------------------------------------ #

def test_csv_sample_and_channel_names_that_match_nothing(tmp_path):
    _csv(tmp_path)
    p = _mapping(tmp_path, CSV_SOURCE + "channels:\n  include: [BATT_V, TEMP_1, TEMP_2, MODE]\n"
                                        "  limits: {BATT_VOLT: [6, 8.5]}\n  status: [MODE]\n  units: {TEMP_1: C}\n")
    t = _run(p)
    lines = "\n".join(_lines(t))
    assert "ok source: hk.csv: 6 samples of 3 channels, 2026-01-01 00:00 to 00:01 UTC" in lines
    assert "warn channels: channels.include names TEMP_2, which is not in the sample" in lines
    assert "warn channels: channels.limits names BATT_VOLT, which is not in the sample (did you mean BATT_V?)" in lines
    assert "TEMP_1" not in lines.split("ok source")[1].split("\n", 1)[1]  # names that match are not mentioned
    assert not t.failed and sorted(t.channels) == ["BATT_V", "MODE", "TEMP_1"]
    assert sorted(x.name for x in tmp_path.iterdir()) == ["data", "sat.yaml"]  # nothing written


def test_two_channels_are_both(tmp_path):
    _csv(tmp_path, [row.rsplit(",", 1)[0] for row in ROWS[:2]])
    assert "ok channels: the mapping file keeps both channels in the sample" in _lines(_run(_mapping(tmp_path, CSV_SOURCE)))


def test_patterns_and_channels_left_out(tmp_path):
    _csv(tmp_path)
    p = _mapping(tmp_path, CSV_SOURCE + "channels: {include: ['EPS_*', 'BATT_*', TEMP_1]}\n")
    lines = "\n".join(_lines(_run(p)))
    assert "warn channels: channels.include pattern EPS_* matches no channel in the sample" in lines
    assert "ok channels: the mapping file keeps 2 of the 3 channels in the sample (left out: MODE)" in lines


def test_newest_file_rows_dropped_and_no_files(tmp_path):
    _csv(tmp_path, name="a_old.csv")
    _csv(tmp_path, ROWS + ["not a time,1,2,X"], name="b_new.csv")
    newest = tmp_path / "data" / "b_new.csv"
    old = newest.stat().st_mtime - 3600
    import os
    os.utime(tmp_path / "data" / "a_old.csv", (old, old))
    lines = "\n".join(_lines(_run(_mapping(tmp_path, CSV_SOURCE))))
    assert "ok source: b_new.csv, the newest of 2 files: 6 samples of 3 channels" in lines
    assert "warn source: 1 row dropped: its time could not be read (set source.time_format?)" in lines

    p = _mapping(tmp_path, "source: {type: csv, path: nothing_here, time_column: time}\n")
    t = _run(p)
    assert t.failed and _lines(t)[0].startswith("fail source: no files found at ")


def test_times_in_the_future_point_at_the_time_zone(tmp_path):
    soon = pd.Timestamp.now("UTC").tz_localize(None) + pd.Timedelta(hours=3)
    _csv(tmp_path, ["time,v", f"{soon:%Y-%m-%d %H:%M:%S},1"])
    lines = "\n".join(_lines(_run(_mapping(tmp_path, CSV_SOURCE))))
    assert "warn source: the newest sample is 3.0 hours in the future: is source.timezone right" in lines


def test_database_window_and_an_empty_one(tmp_path, monkeypatch):
    seen = []

    def fetch(src, start, stop, session=None, log=None):
        seen.append((start, stop))
        if stop.year == 2026:
            yield {"volt": pd.Series([7.0, 7.1], index=pd.to_datetime(["2026-01-01T05:00", "2026-01-01T05:30"]))}
    monkeypatch.setattr(sources, "fetch_influxdb", fetch)
    monkeypatch.setattr(sources, "influx_server", lambda src, session=None: None)
    monkeypatch.setattr(sources, "influx_measurements", lambda src, session=None: ["hk"])
    p = _mapping(tmp_path, "source: {type: influxdb, url: 'http://localhost:8086', bucket: b, org: o, "
                           "measurements: [hk], start: 2025-01-01}\n")
    t = _run(p, hours=6, until="2026-01-01T06:00:00Z")
    assert seen == [(pd.Timestamp("2026-01-01T00:00"), pd.Timestamp("2026-01-01T06:00"))]
    assert ("ok source: InfluxDB at http://localhost:8086, 2026-01-01 00:00 to 06:00 UTC: 2 samples of 1 channel, "
            "2026-01-01 05:00 to 05:30 UTC") in _lines(t)
    t = _run(p, hours=6, until="2025-06-01T00:00:00Z")
    assert not t.failed
    assert any(x.startswith("warn source: InfluxDB at http://localhost:8086 has no samples from 2025-05-31 18:00 to "
                            "2025-06-01 00:00 UTC: if the data is older, give --until") for x in _lines(t))


def test_influxdb_names_its_version_narrowed_windows_and_measurements_it_lacks(tmp_path, monkeypatch):
    def fetch(src, start, stop, session=None, log=None):
        log("InfluxDB at db.example refused 1-day requests (too many files): read 12-hour windows instead; "
            "source.chunk_days: 0.5 avoids the refusals")
        yield {"hk.volt": pd.Series([7.0], index=pd.to_datetime(["2026-01-01T05:00"]))}
    monkeypatch.setattr(sources, "fetch_influxdb", fetch)
    monkeypatch.setattr(sources, "influx_server", lambda src, session=None: "InfluxDB 3.12.4 Core")
    monkeypatch.setattr(sources, "influx_measurements", lambda src, session=None: ["hk", "adcs", "_hidden"])
    p = _mapping(tmp_path, "source: {type: influxdb, url: 'https://db.example', version: 3, database: sat, "
                           "measurements: [hk, adc, obc], start: 2025-01-01}\n")
    t = _run(p, hours=6, until="2026-01-01T06:00:00Z")
    assert _lines(t) == [
        "ok source: InfluxDB 3.12.4 Core at https://db.example, 2026-01-01 00:00 to 06:00 UTC: 1 sample of 1 channel, "
        "2026-01-01 05:00 UTC",
        "warn source: InfluxDB at db.example refused 1-day requests (too many files): read 12-hour windows instead; "
        "source.chunk_days: 0.5 avoids the refusals",
        "fail source: source.measurements names adc, which database sat does not have (did you mean adcs?)",
        "fail source: source.measurements names obc, which database sat does not have (it has: adcs, hk)",
        "ok channels: the mapping file keeps the one channel in the sample"]
    assert t.failed


def test_a_misspelt_bucket_measurement_is_found_even_with_no_samples(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "fetch_influxdb", lambda src, start, stop, session=None, log=None: iter([]))
    monkeypatch.setattr(sources, "influx_server", lambda src, session=None: "InfluxDB 2.7.12")
    monkeypatch.setattr(sources, "influx_measurements", lambda src, session=None: ["eps"])
    p = _mapping(tmp_path, "source: {type: influxdb, url: 'https://db.example', org: o, bucket: b, measurements: [esp], "
                           "start: 2025-01-01}\n")
    lines = _lines(_run(p, hours=6, until="2026-01-01T06:00:00Z"))
    assert lines[0].startswith("warn source: InfluxDB 2.7.12 at https://db.example has no samples from")
    assert lines[1] == "fail source: source.measurements names esp, which bucket b does not have (did you mean eps?)"

    def broken(src, session=None):
        raise sources.PilotError("db.example refused access (401): check the token or password")
    monkeypatch.setattr(sources, "influx_measurements", broken)
    lines = _lines(_run(p, hours=6, until="2026-01-01T06:00:00Z"))
    assert lines[1] == ("warn source: could not list the measurements to check source.measurements: db.example refused "
                        "access (401): check the token or password")


def test_a_source_that_cannot_be_read_fails_with_its_reason(tmp_path, monkeypatch):
    from src.chronoscope.pilot.config import PilotError

    def fetch(src, start, stop, session=None):
        raise PilotError("cannot reach localhost: the server's certificate is not trusted")
        yield
    monkeypatch.setattr(sources, "fetch_yamcs", fetch)
    p = _mapping(tmp_path, "source: {type: yamcs, url: 'http://localhost:8090', instance: sim, parameters: [/a], "
                           "start: 2025-01-01}\n")
    t = _run(p)
    assert t.failed
    assert _lines(t)[0] == "fail source: cannot reach localhost: the server's certificate is not trusted"


# -- streams: read without moving anybody's place --------------------------------- #

KRec = namedtuple("KRec", "topic partition offset value timestamp")
TP = namedtuple("TopicPartition", "topic partition")


class PeekConsumer:
    """Two partitions of 'hk': 0 holds offsets 0-149, 1 holds 10-19 (the first ten expired)."""

    def __init__(self, *topics, **kw):
        assert not topics and kw["group_id"] is None and kw["enable_auto_commit"] is False
        self.kw, self.seeks, self.closed, self.read = kw, {}, False, []

    def topics(self):
        return {"hk", "other"}

    def partitions_for_topic(self, t):
        return {0, 1} if t == "hk" else None

    def assign(self, parts):
        self.parts = parts

    def beginning_offsets(self, parts):
        return {p: (0 if p.partition == 0 else 10) for p in parts}

    def end_offsets(self, parts):
        return {p: (150 if p.partition == 0 else 20) for p in parts}

    def seek(self, tp, offset):
        self.seeks[tp] = offset

    def poll(self, timeout_ms, max_records):
        out = {}
        for tp, start in self.seeks.items():
            end = 150 if tp.partition == 0 else 20
            out[tp] = [KRec("hk", tp.partition, o, json.dumps({"time": f"2026-01-01T00:{o % 60:02d}:00Z",
                                                                f"p{tp.partition}": o}).encode(), 0)
                       for o in range(start, end) if (tp, o) not in self.read]
            self.read += [(tp, r.offset) for r in out[tp]]
        return {k: v for k, v in out.items() if v}

    def commit(self):
        raise AssertionError("a try must not commit")

    def close(self):
        self.closed = True


def _fake_kafka(monkeypatch, consumer):
    made = []

    def make(*topics, **kw):
        made.append(consumer(*topics, **kw))
        return made[-1]
    monkeypatch.setitem(sys.modules, "kafka", types.SimpleNamespace(KafkaConsumer=make, TopicPartition=TP))
    return made


def test_kafka_reads_the_last_messages_without_a_group(tmp_path, monkeypatch):
    made = _fake_kafka(monkeypatch, PeekConsumer)
    p = _mapping(tmp_path, "source: {type: kafka, servers: [localhost:9092], topics: [hk], group: ops}\n")
    t = _run(p, seconds=5)
    c = made[0]
    assert c.closed and c.seeks == {TP("hk", 0): 50, TP("hk", 1): 10} and c.kw["client_id"] == "chronoscope-try"
    assert ("ok source: Kafka topic hk (2 partitions, 160 messages kept): the last 110 messages, 110 samples of "
            "2 channels") in "\n".join(_lines(t))
    assert "nothing is committed" in "\n".join(_lines(t))


def test_kafka_last_offsets_without_a_message(tmp_path, monkeypatch):
    """A transactional producer's commit markers take offsets that no consumer ever sees."""
    class Markers(PeekConsumer):
        def end_offsets(self, parts):
            return {p: (151 if p.partition == 0 else 21) for p in parts}

    _fake_kafka(monkeypatch, Markers)
    p = _mapping(tmp_path, "source: {type: kafka, servers: [localhost:9092], topics: [hk]}\n")
    lines = "\n".join(_lines(_run(p, seconds=60)))
    assert "not read to the end" not in lines and "the last 109 messages" in lines


def test_kafka_topic_not_on_the_brokers(tmp_path, monkeypatch):
    _fake_kafka(monkeypatch, PeekConsumer)
    p = _mapping(tmp_path, "source: {type: kafka, servers: [localhost:9092], topics: [hk, sat1.hk]}\n")
    t = _run(p, seconds=5)
    assert t.failed and _lines(t)[0] == "fail source: topic sat1.hk is not on the brokers (they have: hk, other)"


class FakeMqttClient:
    made = []

    def __init__(self, version, client_id, clean_session):
        self.client_id, self.clean_session = client_id, clean_session
        FakeMqttClient.made.append(self)

    def username_pw_set(self, u, p):
        pass

    def tls_set_context(self, ctx):
        pass

    def connect(self, host, port, keepalive):
        pass

    def subscribe(self, topics):
        self.topics = topics

    def loop_start(self):
        self.on_connect(self, None, None, types.SimpleNamespace(is_failure=False))
        msg = types.SimpleNamespace(topic="sat/eps", payload=b'{"time": "2026-01-01T00:00:00Z", "volt": 7}')
        self.on_message(self, None, msg)  # a retained message arrives at once

    def loop_stop(self):
        self.stopped = True

    def disconnect(self):
        self.gone = True


def test_mqtt_listens_with_a_fresh_client_and_a_clean_session(tmp_path, monkeypatch):
    client = types.SimpleNamespace(Client=FakeMqttClient, CallbackAPIVersion=types.SimpleNamespace(VERSION2=2))
    mqtt = types.SimpleNamespace(client=client)
    paho = types.SimpleNamespace(mqtt=mqtt)
    for name, mod in (("paho", paho), ("paho.mqtt", mqtt), ("paho.mqtt.client", client)):
        monkeypatch.setitem(sys.modules, name, mod)
    FakeMqttClient.made.clear()
    p = _mapping(tmp_path, "source: {type: mqtt, host: localhost, topics: ['sat/#'], client_id: ops-chronoscope}\n")
    t = _run(p, seconds=0)
    c = FakeMqttClient.made[0]
    assert c.client_id.startswith("chronoscope-try-") and c.clean_session is True and c.gone
    assert ("ok source: MQTT broker localhost, topics sat/#: 1 message in 0 s, 1 sample of 1 channel, 2026-01-01 00:00 "
            "UTC (own client id") in "\n".join(_lines(t))
    st._MQTT.clear()


# -- alert targets ---------------------------------------------------------------- #

TARGETS = ("notify:\n"
           "  - {type: slack, url_env: TRY_SLACK}\n"
           "  - {type: webhook, url: 'https://ops.example.org/hook', secret_env: TRY_SECRET, name: ops hook}\n"
           "  - {type: grafana, url: 'https://grafana.example.org', token_env: TRY_GRAFANA}\n"
           "  - {type: yamcs, url: 'http://localhost:8090', instance: sim}\n"
           "  - {type: email, host: smtp.example.org, from: a@example.org, to: [b@example.org], "
           "user_env: TRY_USER, password_env: TRY_PASSWORD}\n")


def test_targets_checked_without_sending(tmp_path, monkeypatch):
    _csv(tmp_path)
    for k in ("TRY_SLACK", "TRY_SECRET", "TRY_GRAFANA", "TRY_USER"):
        monkeypatch.setenv(k, "https://hooks.slack.com/services/x" if k == "TRY_SLACK" else "v")
    monkeypatch.delenv("TRY_PASSWORD", raising=False)
    s = Posted()
    t = _run(_mapping(tmp_path, CSV_SOURCE + TARGETS), session=s)
    lines = [x for x in _lines(t) if x.split()[1].startswith("notify")]
    assert lines == [
        "ok notify[0]: slack: settings look right; no test message sent (add --send-test)",
        "ok notify[1]: ops hook: settings look right; no test message sent (add --send-test)",
        "ok notify[2]: grafana: settings look right; no test message sent (add --send-test)",
        "ok notify[3]: yamcs: settings look right; no test message sent (add --send-test)",
        "fail notify[4]: email: environment variable TRY_PASSWORD (notify email.password_env) is not set"]
    assert s.calls == [] and t.failed


def test_a_wrong_authority_file_shows_without_sending(tmp_path, monkeypatch):
    _csv(tmp_path)
    (tmp_path / "ca.pem").write_text("not a certificate")
    p = _mapping(tmp_path, CSV_SOURCE + "notify: [{type: webhook, url: 'https://ops.example.org/h', ca_file: ca.pem}]\n")
    t = _run(p, session=Posted())
    assert t.failed and "notify webhook.ca_file" in _lines(t)[-1] and "cannot be used" in _lines(t)[-1]


def test_send_test_reaches_every_target(tmp_path, monkeypatch):
    _csv(tmp_path)
    for k in ("TRY_SECRET", "TRY_GRAFANA", "TRY_USER", "TRY_PASSWORD"):
        monkeypatch.setenv(k, "v")
    monkeypatch.setenv("TRY_SLACK", "https://hooks.slack.com/services/x")
    sent = []

    class Smtp:
        def __init__(self, host, port, timeout):
            self.host = host

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def starttls(self, context):
            pass

        def login(self, u, p):
            pass

        def send_message(self, m):
            sent.append(m)
    monkeypatch.setattr(nt.smtplib, "SMTP", Smtp)
    s = Posted()
    t = _run(_mapping(tmp_path, CSV_SOURCE + TARGETS), session=s, send_test=True)
    assert not t.failed
    assert [x for x in _lines(t) if "notify" in x.split()[1]] == [
        f"ok notify[{i}]: {n}: test message sent" for i, n in enumerate(["slack", "ops hook", "grafana", "yamcs",
                                                                          "email"])]
    slack, hook, grafana, yamcs = (c["body"] for c in s.calls)
    assert slack["text"] == "ChronoScope test: answers about DemoSat anomalies will arrive here"
    assert "stood out" not in json.dumps(slack)
    assert hook["status"] == "test" and hook["top"] == []
    h = s.calls[1]["headers"]
    raw = json.dumps(hook, separators=(",", ":")).encode()
    assert h["X-ChronoScope-Signature"] == "sha256=" + hmac.new(
        b"v", h["X-ChronoScope-Timestamp"].encode() + b"." + raw, hashlib.sha256).hexdigest()
    assert "test" in grafana["tags"] and "chronoscope" in grafana["tags"]
    assert yamcs["severity"] == "INFO" and yamcs["message"].startswith("ChronoScope test")
    m = sent[0]
    assert m["Subject"] == "ChronoScope test: answers about DemoSat anomalies will arrive here"
    assert list(m.iter_attachments()) == [] and "No anomaly" in m.get_content()


def test_a_target_that_refuses_the_test_fails(tmp_path, monkeypatch):
    _csv(tmp_path)
    p = _mapping(tmp_path, CSV_SOURCE + "notify: [{type: webhook, url: 'https://ops.example.org/h'}]\n")
    t = _run(p, session=Posted(status=403), send_test=True)
    assert t.failed and _lines(t)[-1] == "fail notify[0]: webhook: ops.example.org answered 403: nope"


# -- the command ------------------------------------------------------------------ #

def test_command_prints_findings_and_exit_code(tmp_path, capsys):
    _csv(tmp_path)
    p = _mapping(tmp_path, CSV_SOURCE + "channels: {limits: {BATT_VOLT: [6, 8.5]}}\n")
    out_json = tmp_path / "try.json"
    assert cli.main(["try", "--config", str(p), "--json", str(out_json)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Trying sat.yaml (DemoSat). Nothing is stored.\n")
    assert "\nOK    source    hk.csv: 6 samples of 3 channels" in out
    assert "\nWARN  channels  channels.limits names BATT_VOLT" in out
    assert out.rstrip().endswith("No problems; 1 warning to look at.")
    data = json.loads(out_json.read_text())
    assert data["channels"]["BATT_V"] == {"samples": 2, "first": "2026-01-01T00:00:00Z",
                                          "last": "2026-01-01T00:01:00Z", "kept": True}
    assert data["findings"][0] == {"level": "ok", "what": "source", "text": data["findings"][0]["text"]}

    p = _mapping(tmp_path, "source: {type: csv, path: nothing_here, time_column: time}\n")
    assert cli.main(["try", "--config", str(p)]) == 1
    assert capsys.readouterr().out.rstrip().endswith("1 problem to fix.")


def test_test_message_wording():
    a = nt.test_answer("DemoSat")
    assert a["status"] == "test" and a["top"] == [] and a["report"] == ""
    assert nt.headline(a) == "ChronoScope test: answers about DemoSat anomalies will arrive here"
    assert nt.text(a).splitlines()[2].startswith("No anomaly")
    assert nt.headline(nt.test_answer("")) == "ChronoScope test: answers about anomalies will arrive here"
