"""REST endpoints for causal questions (DEC-035, board task t09). Discovery needs tigramite."""

import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("tigramite")

from fastapi.testclient import TestClient  # noqa: E402

from src.chronoscope.api import routes  # noqa: E402
from src.chronoscope.api.app import app  # noqa: E402
from src.chronoscope.audit.log import AuditEventType  # noqa: E402
from src.chronoscope.corpus.training import HOURLY_FEATURES_RELPATH  # noqa: E402

KEY = {"X-API-Key": "causal-test-key"}
T0 = datetime(2020, 1, 1, tzinfo=timezone.utc)


def _matrix(root, hours=1500, seed=5):
    rng = np.random.default_rng(seed)
    bz, bt, kp = np.zeros(hours), np.zeros(hours), np.zeros(hours)
    for t in range(1, hours):
        bz[t] = 0.6 * bz[t - 1] + rng.normal()
        bt[t] = 0.5 * bt[t - 1] + rng.normal()
        kp[t] = 0.4 * kp[t - 1] - 0.6 * bz[t - 1] + rng.normal(0, 0.5)
    kp[700] = np.nan
    table = pa.table({"timestamp": pa.array([T0 + timedelta(hours=i) for i in range(hours)],
                                            type=pa.timestamp("us", tz="UTC")),
                      "bz_min": bz, "bt_max": bt + 5, "kp": kp})
    path = root / HOURLY_FEATURES_RELPATH
    path.parent.mkdir(parents=True)
    pq.write_table(table.replace_schema_metadata({b"chronoscope_kp_stamp": b"end"}), path)


@pytest.fixture
def client(tmp_path, monkeypatch):
    _matrix(tmp_path)
    monkeypatch.setenv("CHRONOSCOPE_API_KEYS", "causal-test-key")
    monkeypatch.setenv("CHRONOSCOPE_CORPUS_ROOT", str(tmp_path))
    monkeypatch.setattr(routes, "_controller", None)  # a fresh controller and audit log per test
    return TestClient(app)


def test_every_causal_endpoint_needs_a_key(client):
    assert client.get("/api/v1/causal/graph").status_code == 401
    assert client.post("/api/v1/causal/discover", json={}).status_code == 401


def test_no_corpus_configured_is_a_clear_503(client, monkeypatch):
    monkeypatch.delenv("CHRONOSCOPE_CORPUS_ROOT")
    r = client.get("/api/v1/causal/graph", headers=KEY)
    assert r.status_code == 503 and "CHRONOSCOPE_CORPUS_ROOT" in r.json()["detail"]


def test_graph_before_discovery_says_how_to_make_one(client):
    r = client.get("/api/v1/causal/graph", headers=KEY)
    assert r.status_code == 404 and "save=true" in r.json()["detail"]


def test_discover_save_then_read_drivers_and_explanations(client, tmp_path):
    r = client.post("/api/v1/causal/discover", headers=KEY, json={"tau_max": 3, "save": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["scorecard"]["passed"] is True and body["metadata"]["kp_stamp"] == "end"
    assert (tmp_path / "derived" / "causal_graph.json").exists()

    g = client.get("/api/v1/causal/graph", headers=KEY).json()
    assert g["graph_sha256"] == body["graph_sha256"]

    d = client.get("/api/v1/causal/drivers", headers=KEY, params={"target": "kp"}).json()
    assert d["drivers"][0]["source"] == "bz_min" and d["drivers"][0]["lag_hours"] == 1
    assert all(x["source"] != "kp" for x in d["drivers"])

    e = client.get("/api/v1/causal/explain", headers=KEY, params={"top": 2}).json()
    assert len(e["events"]) == 2 and e["model"]["target"] == "kp"

    when = (T0 + timedelta(hours=900, minutes=20)).isoformat()
    one = client.get("/api/v1/causal/explain/at", headers=KEY, params={"time": when, "mode": "driver"}).json()
    assert one["events"][0]["time"].startswith("2020-02-07 12:00")
    assert {c["var"] for c in one["events"][0]["contributions"]} == {"bz_min"}

    audit = routes.get_controller().audit_log
    kinds = [x.event_type for x in audit.entries]
    assert kinds.count(AuditEventType.CAUSAL_DISCOVERY_RUN) == 1
    assert kinds.count(AuditEventType.CAUSAL_EXPLANATION_ISSUED) == 2 and audit.verify_chain()
    assert json.dumps(audit.entries[-1].details)  # the record is plain JSON


def test_bad_requests(client):
    client.post("/api/v1/causal/discover", headers=KEY, json={"tau_max": 3, "save": True})
    assert client.post("/api/v1/causal/discover", headers=KEY, json={"tau_max": 99}).status_code == 422
    assert client.post("/api/v1/causal/discover", headers=KEY,
                       json={"variables": ["bz_min", "nope"]}).status_code == 422
    assert client.get("/api/v1/causal/drivers", headers=KEY, params={"target": "dst"}).status_code == 404
    far = client.get("/api/v1/causal/explain/at", headers=KEY, params={"time": "2031-01-01T00:00:00Z"})
    assert far.status_code == 404 and "outside" in far.json()["detail"]
    gap = client.get("/api/v1/causal/explain/at", headers=KEY,
                     params={"time": (T0 + timedelta(hours=700)).isoformat()})
    assert gap.status_code == 404 and "no value" in gap.json()["detail"]
