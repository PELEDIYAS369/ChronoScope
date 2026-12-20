"""InfluxDB, Yamcs and SatNOGS readers against made-up responses (no live server)."""

import pandas as pd
import pytest
import requests

from src.chronoscope.pilot import sources as so
from src.chronoscope.pilot.config import PilotConfig, PilotError, load_config
from src.chronoscope.pilot.store import Store

A, B = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-02")


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(so.time, "sleep", lambda s: None)
    monkeypatch.setattr(so, "_ACCEPTED", {})  # windows narrowed in one test do not carry over to the next


class Resp:
    def __init__(self, body, status=200, headers=None):
        self.status_code, self.body, self.headers = status, body, headers or {}
        self.text = body if isinstance(body, str) else str(body)

    def json(self):
        if isinstance(self.body, str):
            raise ValueError("not json")
        return self.body


class Session:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        x = self.answers.pop(0)
        if isinstance(x, Exception):
            raise x
        return x


FLUX = (",result,table,_start,_stop,_time,_value,_field,_measurement,unit\r\n"
        ",,0,x,x,2026-01-01T00:00:00Z,7.5,volt,eps,A\r\n,,0,x,x,2026-01-01T00:05:00.123456789Z,7.4,volt,eps,A\r\n\r\n"
        ",result,table,_time,_value,_field,_measurement\r\n,,1,2026-01-01T00:00:00Z,SAFE,mode,obc\r\n\r\n")
I2 = {"url": "https://db.example", "org": "o", "bucket": "b", "measurements": ["eps", "obc"]}


def test_influx2(monkeypatch):
    monkeypatch.setenv("TOK", "s3cret")
    s = Session(Resp(FLUX))
    (got,) = so.fetch_influxdb({**I2, "token_env": "TOK"}, A, B, s)
    assert list(got["eps.volt"]) == ["7.5", "7.4"] and list(got["obc.mode"]) == ["SAFE"]
    method, url, kw = s.calls[0]
    assert (method, url) == ("POST", "https://db.example/api/v2/query") and kw["params"] == {"org": "o"}
    assert kw["headers"]["Authorization"] == "Token s3cret" and kw["allow_redirects"] is False
    assert b"range(start: 2026-01-01T00:00:00.000Z, stop: 2026-01-02T00:00:00.000Z)" in kw["data"]


def test_influx2_tags_chunks_annotations_and_errors():
    src = {**I2, "channel_tags": ["unit"], "chunk_days": 0.5}
    s = Session(Resp("#datatype,string\n" + FLUX), Resp(""))
    first, second = so.fetch_influxdb(src, A, B, s)
    assert "eps.volt.A" in first and second == {} and len(s.calls) == 2
    with pytest.raises(PilotError, match="boom"):
        list(so.fetch_influxdb(src, A, B, Session(Resp("error,reference\r\nboom,897\r\n"))))


def test_flux_names_cannot_break_out_of_the_query():
    q = so.flux_query({"bucket": 'x") |> drop()', "measurements": ["${a}"]}, A, B)
    assert 'bucket: "x\\") |> drop()"' in q and '"\\${a}"' in q


def test_influx1(monkeypatch):
    monkeypatch.setenv("U", "me")
    monkeypatch.setenv("P", "pw")
    body = {"results": [{"statement_id": 0, "series": [
        {"name": "eps", "tags": {"unit": "A"}, "columns": ["time", "volt", "mode"],
         "values": [[1767225600000, 7.5, None], [1767225900000, 7.4, "SAFE"]]}]}]}
    s = Session(Resp(body))
    src = {"url": "https://x", "version": 1, "database": "d", "measurements": ['e"ps'], "user_env": "U",
           "password_env": "P"}
    (got,) = so.fetch_influxdb(src, A, B, s)
    assert list(got["eps.volt"]) == [7.5, 7.4] and got["eps.mode"].index[0] == pd.Timestamp("2026-01-01 00:05")
    assert s.calls[0][2]["auth"] == ("me", "pw") and 'FROM "e\\"ps"' in s.calls[0][2]["params"]["q"]
    with pytest.raises(PilotError, match="InfluxDB error: nope"):  # an answer cut short: see the narrowing tests
        list(so.fetch_influxdb(src, A, B, Session(Resp({"results": [{"error": "nope"}]}))))


@pytest.mark.parametrize("change", [{"version": 3}, {"version": 1}, {"version": 4}, {"measurements": "eps"},
                                    {"chunk_days": 0}])
def test_influx_settings_are_checked(change):
    with pytest.raises(PilotError):
        list(so.fetch_influxdb({**I2, **change}, A, B, Session()))


def _pv(t, **value):
    return {"generationTime": t, "engValue": value, "acquisitionStatus": "ACQUIRED"}


def test_yamcs_pages_and_types():
    invalid = {**_pv("2026-01-01T00:01:00Z", type="FLOAT", floatValue=9), "acquisitionStatus": "INVALID"}
    s = Session(Resp({"parameter": [_pv("2026-01-01T00:00:00Z", type="FLOAT", floatValue=1.5), invalid],
                      "continuationToken": "p2"}),
                Resp({"parameter": [_pv("2026-01-01T00:02:00Z", type="UINT64", uint64Value="7")]}),
                Resp({"parameter": [_pv("2026-01-01T00:00:00Z", type="ENUMERATED", stringValue="SAFE"),
                                    _pv("2026-01-01T00:00:01Z", type="AGGREGATE")]}))
    src = {"url": "http://localhost:8090/", "instance": "sim", "parameters": ["/YSS/A b", "/YSS/mode"]}
    got = list(so.fetch_yamcs(src, A, B, s))
    assert [list(b.items())[0][1].tolist() for b in got] == [[1.5], [7.0], ["SAFE"]]
    assert s.calls[0][1] == "http://localhost:8090/api/archive/sim/parameters/YSS/A%20b"
    assert s.calls[0][2]["params"]["order"] == "asc" and s.calls[1][2]["params"]["next"] == "p2"


def test_yamcs_endless_paging_stops():
    s = Session(*[Resp({"parameter": [], "continuationToken": "x"})] * 3)
    with pytest.raises(PilotError, match="same page"):
        list(so.fetch_yamcs({"url": "http://localhost", "instance": "i", "parameters": ["p"]}, A, B, s))


def test_secrets_need_https_and_a_set_variable(monkeypatch):
    src = {**I2, "token_env": "TOK"}
    monkeypatch.delenv("TOK", raising=False)
    with pytest.raises(PilotError, match="TOK"):
        so._auth(src, "Token")
    monkeypatch.setenv("TOK", "s3cret")
    with pytest.raises(PilotError, match="https"):
        so._auth({**src, "url": "http://db.example"}, "Token")
    assert so._auth({**src, "url": "http://localhost:8086"}, "Token")


@pytest.mark.parametrize("answer,msg", [(Resp("", 401), "refused"), (Resp("", 302), "302"), (Resp("oops", 500), "oops"),
                                        (requests.ConnectionError("s3cret"), "cannot reach")])
def test_http_problems_are_explained_without_the_secret(answer, msg):
    with pytest.raises(PilotError, match=msg) as e:
        so._call(Session(answer, answer, answer), "GET", "https://me:s3cret@x/y")
    assert "s3cret" not in str(e.value)


def test_a_web_page_instead_of_json_is_explained():
    with pytest.raises(PilotError, match="source.url"):
        so._json(Resp("<html>"))


def test_satnogs_frames(tmp_path, monkeypatch):
    from src.chronoscope.spacecraft import satnogs
    (tmp_path / "f.jsonl").write_text('{"timestamp": "2026-01-01T00:00:00Z", "frame": "0A"}\n')
    monkeypatch.setattr(satnogs, "_default_decoder", lambda name: lambda raw: {"batt": raw[0]})
    cfg = PilotConfig("x", {"type": "satnogs", "frames": "f.jsonl", "decoder": "d"}, tmp_path)
    (got,) = so.fetch_satnogs(cfg, None, B)
    assert got["batt"].tolist() == [10] and got["batt"].index[0] == A


def test_satnogs_without_decoders(tmp_path, monkeypatch):
    from src.chronoscope.spacecraft import satnogs
    (tmp_path / "f.jsonl").write_text("")

    def missing(name):
        raise ImportError

    monkeypatch.setattr(satnogs, "_default_decoder", missing)
    with pytest.raises(PilotError, match="pip install"):
        list(so.fetch_satnogs(PilotConfig("x", {"type": "satnogs", "frames": "f.jsonl", "decoder": "d"}, tmp_path), None, B))


def test_ingest_files_only_when_changed(tmp_path):
    (tmp_path / "t.csv").write_text("time,a,b\n2026-01-01,1,2\n")
    (tmp_path / "c.yaml").write_text("source: {type: csv, path: t.csv, time_column: time}\nchannels: {units: {a: V}}")
    cfg, st = load_config(tmp_path / "c.yaml"), Store(tmp_path / "s", create=True)
    log = []
    assert so.ingest(cfg, st, log=log.append)["new"] == 2
    again = so.ingest(cfg, Store(tmp_path / "s"), log=log.append)
    assert (again["files"], again["since"]) == (0, A) and st.meta["units"] == {"a": "V"}
    (tmp_path / "t.csv").write_text("time,a,b\n2026-01-01,1,2\n2026-01-02,3,4\n")
    assert so.ingest(cfg, Store(tmp_path / "s"), log=log.append)["new"] == 2


def test_ingest_from_a_server_continues_after_a_complete_fetch(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "now", lambda: B)
    (tmp_path / "c.yaml").write_text(
        "source: {type: yamcs, url: 'http://localhost', instance: i, parameters: [/p, /q], start: 2025-12-01}")
    cfg, st = load_config(tmp_path / "c.yaml"), Store(tmp_path / "s", create=True)

    def page(t):
        return Resp({"parameter": [_pv(t, type="FLOAT", floatValue=1)]})

    broken = Session(page("2026-01-01T12:00:00Z"), *[Resp("", 500)] * 3)
    with pytest.raises(PilotError):
        so.ingest(cfg, st, session=broken)
    full = Session(page("2026-01-01T12:00:00Z"), page("2026-01-01T12:00:00Z"))
    so.ingest(cfg, st, session=full)
    later = Session(page("2026-01-01T13:00:00Z"), page("2026-01-01T13:00:00Z"))
    assert so.ingest(cfg, Store(tmp_path / "s"), session=later)["new"] == 2
    assert [s.calls[1][2]["params"]["start"][:10] for s in (full, later)] == ["2025-12-01", "2026-01-01"]


def test_a_live_round_does_not_read_the_whole_last_day_again(tmp_path, monkeypatch):
    clock = [B]
    monkeypatch.setattr(so, "now", lambda: clock[0])
    (tmp_path / "c.yaml").write_text("source: {type: yamcs, url: 'http://localhost', instance: i, parameters: [/p], start: 2025-12-01}")
    cfg, st = load_config(tmp_path / "c.yaml"), Store(tmp_path / "s", create=True)
    starts = []
    for minutes in (0, 1, 61, 62):
        clock[0] = B + pd.Timedelta(minutes=minutes)
        s = Session(Resp({"parameter": []}))
        so.ingest(cfg, st, session=s)
        starts.append(clock[0] - pd.Timestamp(s.calls[0][2]["params"]["start"]).tz_localize(None))
    hour = pd.Timedelta(hours=1)
    assert starts[1] < hour and starts[2] > 23 * hour and starts[3] < hour  # late data: a full look back once an hour


def test_many_pages_are_stored_together(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "now", lambda: B)
    (tmp_path / "c.yaml").write_text("source: {type: yamcs, url: 'http://localhost', instance: i, parameters: [/p], start: 2025-12-01}")
    cfg, st, calls = load_config(tmp_path / "c.yaml"), Store(tmp_path / "s", create=True), []
    append = st.append
    monkeypatch.setattr(st, "append", lambda b: calls.append(1) or append(b))
    pages = [Resp({"parameter": [_pv(f"2026-01-01T00:0{i}:00Z", type="FLOAT", floatValue=i)], "continuationToken": f"t{i}"})
             for i in range(5)]
    assert so.ingest(cfg, st, session=Session(*pages, Resp({"parameter": []})))["new"] == 5 and len(calls) == 1
    assert st.load("/p")[1].tolist() == [0, 1, 2, 3, 4]


def test_a_tag_called_error_is_not_a_server_error():
    rows = so.parse_flux_csv(",result,table,_time,_value,_field,_measurement,error\r\n,,0,2026-01-01T00:00:00Z,7.5,volt,eps,none\r\n", [])
    assert rows == {"eps.volt": [("2026-01-01T00:00:00Z", "7.5")]}


def test_known_events_need_both_times(tmp_path):
    (tmp_path / "c.yaml").write_text("source: {type: csv, path: t.csv, time_column: time}\nknown_events: [{start: 2026-01-01}]")
    with pytest.raises(PilotError, match="known_events"):
        load_config(tmp_path / "c.yaml")


def test_long_status_codes_stay_apart(tmp_path):
    st = Store(tmp_path / "s", create=True)
    st.meta["status"] = ["mode"]
    st.append({"mode": pd.Series([16777216, 16777217], index=[A, B])})
    assert st.load("mode")[1].tolist() == ["16777216", "16777217"]


def test_a_passing_server_error_is_tried_again():
    s = Session(Resp("oops", 500), Resp("oops", 503), Resp({"ok": 1}))
    assert so._call(s, "GET", "https://x/y").json() == {"ok": 1}
    s = Session(Resp("no", 401))
    with pytest.raises(PilotError):
        so._call(s, "GET", "https://x/y")
    assert len(s.calls) == 1


# -- InfluxDB 3, and settings or windows a server refuses -------------------------- #

I3 = {"url": "https://db.example", "version": 3, "database": "sat", "measurements": ["hk"]}
ROW = {"results": [{"statement_id": 0, "series": [{"name": "hk", "tags": {"sat": "sat1"}, "columns": ["time", "volt"],
                                                   "values": [[1767225600000, 28.0]]}]}]}
EMPTY = {"results": [{"statement_id": 0}]}
LIMIT = {"results": [{"statement_id": 0, "error": (
    "datafusion error: External error: Query would scan 3 Parquet files, exceeding the file limit. InfluxDB 3 Core "
    "caps file access to prevent performance degradation and memory issues. Use a narrower time range, or increase "
    "the limit with --query-file-limit (this may cause slower queries or instability).\n\nTo remove this ...")}]}


def _windows(s):
    return [kw["params"]["q"].split("WHERE time >= '")[1].split("' GROUP")[0].replace("' AND time < '", " to ")
            for _, _, kw in s.calls]


def test_influx3_reads_influxql_with_a_token(monkeypatch):
    monkeypatch.setenv("TOK", "apiv3_x")
    s = Session(Resp(ROW))
    (got,) = so.fetch_influxdb({**I3, "token_env": "TOK"}, A, B, s)
    assert list(got["hk.volt"]) == [28.0]
    method, url, kw = s.calls[0]
    assert (method, url) == ("GET", "https://db.example/query") and kw["headers"]["Authorization"] == "Token apiv3_x"
    assert kw["params"]["db"] == "sat" and kw["params"]["epoch"] == "ms"


def test_a_window_the_server_refuses_as_too_wide_is_narrowed():
    notes = []
    s = Session(Resp(LIMIT), Resp(ROW), Resp(EMPTY))
    got = list(so.fetch_influxdb(I3, A, B, s, log=notes.append))
    assert _windows(s) == ["2026-01-01T00:00:00.000Z to 2026-01-02T00:00:00.000Z",
                           "2026-01-01T00:00:00.000Z to 2026-01-01T12:00:00.000Z",
                           "2026-01-01T12:00:00.000Z to 2026-01-02T00:00:00.000Z"]
    assert len(got) == 2 and list(got[0]["hk.volt"]) == [28.0]
    assert notes == ["InfluxDB at db.example refused 1-day requests (Query would scan 3 Parquet files, exceeding the "
                     "file limit): read 12-hour windows instead; source.chunk_days: 0.5 avoids the refusals"]
    later = Session(Resp(ROW), Resp(EMPTY))  # the next round starts with the window the server took
    assert len(list(so.fetch_influxdb(I3, A, B, later, log=notes.append))) == 2 and len(notes) == 1


def test_answers_cut_short_or_out_of_memory_are_narrowed_too():
    partial = {"results": [{"statement_id": 0, "series": [], "partial": True}]}
    s = Session(Resp(partial), Resp(ROW), Resp(EMPTY))
    assert len(list(so.fetch_influxdb({**I3, "version": 1}, A, B, s))) == 2
    s = Session(Resp({"error": "Resources exhausted: query memory"}, 429), Resp(ROW), Resp(EMPTY))
    assert len(list(so.fetch_influxdb({**I3, "url": "https://other.example"}, A, B, s))) == 2


def test_a_short_range_is_narrowed_from_its_own_length_and_gives_up_at_ten_minutes():
    s = Session(*[Resp(LIMIT)] * 9)
    with pytest.raises(PilotError) as e:
        list(so.fetch_influxdb(I3, A, A + pd.Timedelta(hours=1), s))
    assert [w[11:16] + "-" + w[39:44] for w in _windows(s)] == ["00:00-01:00", "00:00-00:30", "00:00-00:15",
                                                                 "00:00-00:10"]
    assert str(e.value) == ("InfluxDB at db.example refuses even 10 minutes of data in one request (Query would "
                            "scan 3 Parquet files, exceeding the file limit): raise the server's --query-file-limit")


def test_a_missing_database_is_named_with_the_ones_there():
    s = Session(Resp({"results": [{"statement_id": 0, "error": "Cannot retrieve database: External error: database "
                                                               "not found: sta"}]}),
                Resp({"results": [{"statement_id": 0, "series": [{"name": "databases", "columns": ["name"],
                                                                  "values": [["_internal"], ["sat"], ["lab"]]}]}]}))
    with pytest.raises(PilotError) as e:
        list(so.fetch_influxdb({**I3, "database": "sta"}, A, B, s))
    assert str(e.value) == "InfluxDB at db.example has no database sta (it has: lab, sat; did you mean sat?)"
    assert s.calls[1][2]["params"] == {"q": "SHOW DATABASES"}
    # InfluxDB 1 with logins answers 403 for a database that is missing or not this login's, and lists its own
    s = Session(Resp('{"error":"error authorizing query: reader not authorized to execute statement \'SELECT * FROM '
                     'hk\', requires READ on sta"}', 403),
                Resp({"results": [{"statement_id": 0, "series": [{"name": "databases", "columns": ["name"],
                                                                  "values": [["sat"]]}]}]}))
    with pytest.raises(PilotError) as e:
        list(so.fetch_influxdb({**I3, "version": 1, "database": "sta"}, A, B, s))
    assert str(e.value) == ("InfluxDB at db.example has no database sta that this login may read (it may read: sat; "
                            "did you mean sat?)")


def _ping(version, build):
    return Resp("", 204, {"X-Influxdb-Version": version, "X-Influxdb-Build": build})


def test_flux_settings_on_influxdb3_say_to_use_version_3():
    s = Session(Resp("Not found", 404), _ping("3.12.4", "Core"))
    with pytest.raises(PilotError) as e:
        list(so.fetch_influxdb(I2, A, B, s))
    assert str(e.value) == ("db.example runs InfluxDB 3.12.4 Core, which reads InfluxQL, not Flux: set source.version: 3 "
                            "and source.database (in place of org and bucket)")
    assert s.calls[1][:2] == ("GET", "https://db.example/ping")


def test_flux_turned_off_on_influxdb1_says_to_use_version_1():
    s = Session(Resp("Flux query service disabled. Verify flux-enabled=true in the [http] section of the InfluxDB "
                     "config.", 403), _ping("1.8.10", "OSS"))
    with pytest.raises(PilotError) as e:
        list(so.fetch_influxdb(I2, A, B, s))
    assert str(e.value) == ("db.example runs InfluxDB 1.8.10, with Flux turned off: set source.version: 1 and "
                            "source.database (in place of org and bucket), or turn Flux on (flux-enabled = true)")


def test_a_missing_bucket_or_organisation_is_named():
    s = Session(Resp('{"code":"not found","message":"failed to initialize execute state: could not find bucket '
                     '\\"bb\\""}', 404),
                Resp(",result,table,name,id\r\n,_result,0,_monitoring,1\r\n,_result,0,b,2\r\n\r\n"))
    with pytest.raises(PilotError) as e:
        list(so.fetch_influxdb({**I2, "bucket": "bb"}, A, B, s))
    assert str(e.value) == "InfluxDB at db.example has no bucket bb in organisation o (it has: b; did you mean b?)"
    assert s.calls[1][2]["data"] == b"buckets()"
    s = Session(Resp('{"code":"invalid","message":"failed to decode request body: organization name \\"oo\\" not '
                     'found"}', 400))
    with pytest.raises(PilotError) as e:
        list(so.fetch_influxdb({**I2, "org": "oo"}, A, B, s))
    assert str(e.value) == "InfluxDB at db.example has no organisation oo: check source.org"


@pytest.mark.parametrize("answer,want", [(_ping("1.8.10", "OSS"), "InfluxDB 1.8.10"),
                                         (_ping("v2.7.12", "OSS"), "InfluxDB 2.7.12"),
                                         (_ping("3.12.4", "Core"), "InfluxDB 3.12.4 Core"),
                                         (Resp("", 204), None), (requests.ConnectionError("x"), None)])
def test_the_server_says_which_influxdb_it_is(answer, want):
    assert so.influx_server(I3, Session(answer)) == want


def test_measurements_are_listed_for_the_setup_check():
    s = Session(Resp({"results": [{"statement_id": 0, "series": [{"name": "measurements", "columns": ["name"],
                                                                  "values": [["hk"], ["adcs"]]}]}]}))
    assert so.influx_measurements(I3, s) == ["hk", "adcs"]
    assert s.calls[0][2]["params"] == {"db": "sat", "q": "SHOW MEASUREMENTS"}
    assert so.influx_measurements(I3, Session(Resp(EMPTY))) == []
    s = Session(Resp(",result,table,_value\r\n,_result,0,eps\r\n,_result,0,obc\r\n\r\n"))
    assert so.influx_measurements(I2, s) == ["eps", "obc"]
    assert b'schema.measurements(bucket: "b", start: 1970-01-01T00:00:00Z)' in s.calls[0][2]["data"]


def test_ingest_tells_when_windows_were_narrowed(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "now", lambda: B)
    (tmp_path / "c.yaml").write_text("source: {type: influxdb, url: 'https://db.example', version: 3, database: sat, "
                                     "measurements: [hk], start: 2026-01-01}")
    cfg, st, log = load_config(tmp_path / "c.yaml"), Store(tmp_path / "s", create=True), []
    assert so.ingest(cfg, st, session=Session(Resp(LIMIT), Resp(ROW), Resp(EMPTY)), log=log.append)["new"] == 1
    assert any("read 12-hour windows instead" in x for x in log)


# -- Yamcs names that are not there ---------------------------------------------- #

Y = {"url": "http://localhost:8090", "instance": "sim", "parameters": ["/YSS/SIMULATOR/BatteryVolt1"]}
NOT_FOUND = Resp({"code": 404, "type": "NotFoundException", "msg": "No parameter named '/YSS/SIMULATOR/BatteryVolt1'"},
                 404)
INSTANCES = Resp({"instances": [{"name": "simulator"}, {"name": "sim"}]})


def test_a_misspelt_yamcs_parameter_is_named_with_the_closest():
    params = Resp({"parameters": [{"qualifiedName": "/YSS/SIMULATOR/BatteryVoltage1"},
                                  {"qualifiedName": "/YSS/SIMULATOR/BatteryTemperature1"}]})
    s = Session(NOT_FOUND, INSTANCES, params)
    with pytest.raises(PilotError) as e:
        list(so.fetch_yamcs(Y, A, B, s))
    assert str(e.value) == ("Yamcs instance sim has no parameter /YSS/SIMULATOR/BatteryVolt1 (did you mean "
                            "/YSS/SIMULATOR/BatteryVoltage1?)")
    assert s.calls[2][1] == "http://localhost:8090/api/mdb/sim/parameters"
    assert s.calls[2][2]["params"]["system"] == "/YSS/SIMULATOR"


def test_a_missing_yamcs_instance_is_named_with_the_ones_there():
    s = Session(Resp({"code": 404, "msg": "No instance named 'sm'"}, 404), INSTANCES)
    with pytest.raises(PilotError) as e:
        list(so.fetch_yamcs({**Y, "instance": "sm"}, A, B, s))
    assert str(e.value) == "Yamcs at localhost:8090 has no instance sm (it has: sim, simulator; did you mean sim?)"
