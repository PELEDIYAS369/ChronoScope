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


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.body, self.headers = status, body, {}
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
    for bad in ({"results": [{"error": "nope"}]}, {"results": [{"series": [], "partial": True}]}):
        with pytest.raises(PilotError):
            list(so.fetch_influxdb(src, A, B, Session(Resp(bad))))


@pytest.mark.parametrize("change", [{"version": 3}, {"version": 1}, {"measurements": "eps"}, {"chunk_days": 0}])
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
