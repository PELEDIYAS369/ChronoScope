"""Dashboards: the table and fleet endpoints, CORS for browser consoles, and the shipped Grafana/OpenMCT files."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.chronoscope.cli import main
from src.chronoscope.pilot import alarms as al
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.store import Store
from tests.unit.test_pilot_notify import AUTH, TOKEN, _answer

ROOT = Path(__file__).resolve().parents[2]
GRAFANA = ROOT / "integrations" / "grafana"
OPENMCT = ROOT / "integrations" / "openmct"


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s", create=True)
    with open(s.root / "answers.jsonl", "w") as fh:
        fh.write(json.dumps(_answer(sent_at="2026-03-01T09:00:00Z")) + "\n")
        fh.write(json.dumps(_answer(sent_at="2026-03-01T11:00:00Z", satellite="SAT-2", top=[])) + "\n")
    return s


def test_answers_as_a_table(store):
    c = TestClient(al.build_app(store, TOKEN))
    assert c.get("/answers", params={"format": "table"}).status_code == 401
    rows = c.get("/answers", params={"format": "table"}, headers=AUTH).json()
    assert [r["satellite"] for r in rows] == ["SAT-2", "DemoSat"]  # newest first
    r = rows[1]
    assert r["look_first"] == "c2, mode" and r["unusual_in_top3"] == 2
    assert (r["top1"], r["top1_score"], r["top3"]) == ("c2", 9.1, "c0")
    assert r["report"] == "anomaly_20260120T120000.html" and "not the cause" in r["caveat"]
    assert rows[0]["look_first"] == "no channel stood out" and rows[0]["top1"] == ""
    assert c.get("/answers", params={"format": "csv"}, headers=AUTH).status_code == 400


def test_fleet_endpoint(store, tmp_path):
    path = tmp_path / "fleet.json"
    c = TestClient(al.build_app(store, TOKEN, path))
    assert c.get("/fleet").status_code == 401
    assert "run 'pilot fleet'" in c.get("/fleet", headers=AUTH).text
    data = {"created": "2026-03-01T12:00:00Z", "satellites": [
        {"satellite": "SAT-A", "store": "/secret/path", "stands_out": True, "unusual": 2, "expected_by_chance": 0.1,
         "channels": 5, "top3": [{"channel": "c2"}, {"channel": "mode"}], "last_data": "x", "error": "",
         "warnings": ["w1", "w2"]}]}
    path.write_text(json.dumps(data))
    got = c.get("/fleet", headers=AUTH).json()
    assert "store" not in got["satellites"][0]
    row = c.get("/fleet", params={"format": "table"}, headers=AUTH).json()[0]
    assert row["top"] == "c2, mode" and row["stands_out"] and row["warnings"] == "w1 w2"
    path.write_text("{half")
    assert c.get("/fleet", headers=AUTH).status_code == 503
    assert TestClient(al.build_app(store, TOKEN)).get("/fleet", headers=AUTH).status_code == 404


def test_cors_only_for_named_origins(store):
    origin = "https://openmct.example.org"
    c = TestClient(al.build_app(store, TOKEN, origins=(origin,)))
    pre = {"Origin": origin, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"}
    r = c.options("/answers", headers=pre)
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == origin
    assert c.get("/answers", headers={**AUTH, "Origin": origin}).headers["access-control-allow-origin"] == origin
    r = c.get("/answers", headers={**AUTH, "Origin": "https://evil.example.org"})
    assert "access-control-allow-origin" not in r.headers
    assert c.get("/answers", headers={"Origin": origin}).status_code == 401  # CORS is not a login
    plain = TestClient(al.build_app(store, TOKEN))
    assert "access-control-allow-origin" not in plain.get("/answers", headers={**AUTH, "Origin": origin}).headers


def test_origin_must_be_exact():
    assert al.check_origins(["https://a.example.org/"]) == ("https://a.example.org",)
    for bad in ("*", "a.example.org", "https://a.example.org/path", "ftp://a"):
        with pytest.raises(PilotError, match="exact address"):
            al.check_origins([bad])


def test_fleet_every_needs_a_snapshot(tmp_path, capsys):
    assert main(["pilot", "fleet", "--stores", str(tmp_path), "--every", "60", "--time", "2026-01-01"]) == 1
    assert "--every" in capsys.readouterr().err
    assert main(["pilot", "fleet", "--stores", str(tmp_path), "--every", "1"]) == 1


def test_grafana_files():
    ds = (GRAFANA / "provisioning" / "datasources" / "chronoscope.yaml").read_text()
    assert "yesoreyeram-infinity-datasource" in ds and "$CHRONOSCOPE_READ_TOKEN" in ds
    assert "0123456789" not in ds  # no token in the file
    dash = json.loads((GRAFANA / "dashboards" / "chronoscope.json").read_text())
    titles = {p["title"] for p in dash["panels"]}
    assert {"Latest answers", "Fleet"} <= titles
    urls = [t.get("url", "") for p in dash["panels"] for t in p.get("targets", [])]
    assert any("/answers?format=table" in u for u in urls) and any("/fleet?format=table" in u for u in urls)
    text = json.dumps(dash).lower()
    for word in ("root cause", "open source", "100%"):
        assert word not in text
    assert "does not find the cause" in text


def test_openmct_plugin_has_no_token_in_it():
    js = (OPENMCT / "chronoscope-plugin.js").read_text()
    assert "Authorization" in js and "Bearer" in js and "0123456789" not in js
    assert "innerHTML" not in js  # text only: answer fields are never parsed as HTML


def test_read_only_token(store):
    read = "read-only-token-0001"
    c = TestClient(al.build_app(store, TOKEN, read_token=read))
    ro = {"Authorization": f"Bearer {read}"}
    assert c.get("/answers", headers=ro).status_code == 200
    assert c.get("/answers", headers=AUTH).status_code == 200
    assert c.post("/alarm", json={"time": "2026-03-01T10:00:00Z"}, headers=ro).status_code == 401
    assert c.post("/grafana", json={}, headers=ro).status_code == 401
    assert TestClient(al.build_app(store, TOKEN)).get("/answers", headers=ro).status_code == 401


def test_listen_refuses_a_weak_read_token(store, monkeypatch):
    monkeypatch.setenv(al.TOKEN_ENV, TOKEN)
    for bad in ("short", TOKEN):
        monkeypatch.setenv(al.READ_TOKEN_ENV, bad)
        with pytest.raises(PilotError, match="READ_TOKEN"):
            al.listen(store, "127.0.0.1", 0)
