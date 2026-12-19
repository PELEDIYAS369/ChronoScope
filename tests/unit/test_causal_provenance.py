"""Causal runs and explanations in the audit chain (DEC-035, board task t08). Needs tigramite."""

import json
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("tigramite")

from src.chronoscope.audit.log import AuditEventType, AuditLog  # noqa: E402
from src.chronoscope.causal import discovery, explanation  # noqa: E402
from src.chronoscope.causal.provenance import (  # noqa: E402
    file_sha256,
    graph_sha256,
    record_discovery,
    record_explanation,
)
from src.chronoscope.corpus.training import HOURLY_FEATURES_RELPATH  # noqa: E402
from src.chronoscope.domain.exceptions import AuditChainBrokenError  # noqa: E402


def _matrix(root, hours=1500, seed=3):
    """An hourly matrix where bz_min drives kp one hour later (kp stamped from the interval end)."""
    rng = np.random.default_rng(seed)
    bz = np.zeros(hours)
    bt = np.zeros(hours)
    kp = np.zeros(hours)
    for t in range(1, hours):
        bz[t] = 0.6 * bz[t - 1] + rng.normal()
        bt[t] = 0.5 * bt[t - 1] + rng.normal()
        kp[t] = 0.4 * kp[t - 1] - 0.6 * bz[t - 1] + rng.normal(0, 0.5)
    t0 = datetime(2020, 1, 1, tzinfo=timezone.utc)
    table = pa.table({"timestamp": pa.array([t0 + timedelta(hours=i) for i in range(hours)],
                                            type=pa.timestamp("us", tz="UTC")),
                      "bz_min": bz, "bt_max": bt + 5, "kp": kp})
    table = table.replace_schema_metadata({b"chronoscope_kp_stamp": b"end", b"chronoscope_cadence": b"hour"})
    path = root / HOURLY_FEATURES_RELPATH
    path.parent.mkdir(parents=True)
    pq.write_table(table, path)
    return path


def test_discovery_entry_says_what_produced_the_graph(tmp_path):
    path = _matrix(tmp_path)
    graph, meta = discovery.discover_from_corpus(tmp_path, tau_max=3, min_strength=0.1, detrend_days=0)
    log = AuditLog(path=tmp_path / "audit.jsonl")
    entry = record_discovery(log, graph, meta, path)
    assert entry.event_type == AuditEventType.CAUSAL_DISCOVERY_RUN
    d = entry.details
    assert d["matrix"]["sha256"] == file_sha256(path) and d["matrix"]["kp_stamp"] == "end"
    assert d["matrix"]["rows"] == 1500
    assert d["settings"]["variables"] == ["bz_min", "bt_max", "kp"] and d["settings"]["tau_max"] == 3
    assert d["result"]["edge_count"] == len(graph) and d["result"]["graph_sha256"] == graph_sha256(graph)
    assert d["result"]["known_physics_passed"] is True and d["result"]["forbidden_edges"] == []
    assert "tigramite" in d["software"]
    assert AuditLog(path=tmp_path / "audit.jsonl").verify_chain()  # reopened from disk


def test_graph_fingerprint_ignores_float_noise_but_not_edges(tmp_path):
    _matrix(tmp_path)
    graph, _ = discovery.discover_from_corpus(tmp_path, tau_max=3, min_strength=0.1)
    again, _ = discovery.discover_from_corpus(tmp_path, tau_max=3, min_strength=0.1)
    assert graph_sha256(graph) == graph_sha256(again)
    again.add_edge("kp", "bz_min", 2, 0.05, 0.001)
    assert graph_sha256(graph) != graph_sha256(again)


def test_a_signed_entry_cannot_be_edited(tmp_path, monkeypatch):
    monkeypatch.setenv("CHRONOSCOPE_AUDIT_KEY", "test-key-not-secret")
    path = _matrix(tmp_path)
    graph, meta = discovery.discover_from_corpus(tmp_path, tau_max=3, min_strength=0.1)
    log_path = tmp_path / "audit.jsonl"
    entry = record_discovery(AuditLog(path=log_path), graph, meta, path)
    assert entry.signature
    row = json.loads(log_path.read_text())
    row["details"]["result"]["known_physics_passed"] = not row["details"]["result"]["known_physics_passed"]
    log_path.write_text(json.dumps(row) + "\n")
    with pytest.raises(AuditChainBrokenError):
        AuditLog(path=log_path)


def test_explanation_entry_names_the_graph_it_used(tmp_path):
    path = _matrix(tmp_path)
    graph, meta = discovery.discover_from_corpus(tmp_path, tau_max=3, min_strength=0.1)
    used = []
    result = explanation.explain_top_events(tmp_path, top=3, return_graph=used)
    log = AuditLog()
    run = record_discovery(log, used[0], meta, path)
    told = record_explanation(log, result, used[0], path, meta, mode="full")
    assert told.event_type == AuditEventType.CAUSAL_EXPLANATION_ISSUED
    assert told.details["graph_sha256"] == run.details["result"]["graph_sha256"]
    assert len(told.details["events"]) == 3 and told.details["model"]["target"] == "kp"
    assert told.details["events"][0]["primary_cause"]["var"] == "bz_min"
    assert told.previous_hash == run.entry_hash and log.verify_chain()


def test_discovery_cli_appends_to_the_audit_log(tmp_path, monkeypatch, capsys):
    _matrix(tmp_path)
    log_path = tmp_path / "audit.jsonl"
    monkeypatch.setattr(sys, "argv", ["discovery", "--root", str(tmp_path), "--tau-max", "3",
                                      "--audit-log", str(log_path)])
    discovery.main()
    assert "audit     :" in capsys.readouterr().out
    entries = AuditLog(path=log_path).entries
    assert len(entries) == 1 and entries[0].event_type == AuditEventType.CAUSAL_DISCOVERY_RUN
