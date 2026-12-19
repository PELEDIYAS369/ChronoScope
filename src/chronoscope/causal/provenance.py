# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Causal results in the audit chain (DEC-035).

Every causal discovery run and every causal explanation can be written to the same hash-chained (and,
with CHRONOSCOPE_AUDIT_KEY, signed) audit log as operator actions. An entry says exactly what produced
the answer, so a reviewer can rerun it and compare:

  * the input: the feature matrix file, its SHA-256, rows, time span and how Kp was timed (kp_stamp)
  * the settings: variables, maximum lag, alpha, effect-size floor, detrending
  * the software: ChronoScope and Tigramite versions
  * the result: every edge with its strength and p-value, a SHA-256 of the graph, and the known-physics
    scorecard (gating link found, forbidden reverse edges)

An explanation entry names the graph it used by that SHA-256, so the two entries link up.
"""

from __future__ import annotations

import hashlib
import json
import platform
from pathlib import Path
from typing import Any

from src.chronoscope.audit.log import AuditEntry, AuditEventType, AuditLog
from src.chronoscope.causal.evaluation import score_against_known_physics
from src.chronoscope.causal.graph import CausalGraph

ACTOR_DISCOVERY = "causal.discovery"
ACTOR_EXPLANATION = "causal.explanation"


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def graph_sha256(graph: CausalGraph) -> str:
    """A stable fingerprint of a graph (variables and edges, rounded so float noise does not change it)."""
    payload = graph.to_dict()
    payload["edges"] = sorted(
        ({**e, "strength": round(e["strength"], 6), "p_value": float(f"{e['p_value']:.6g}")}
         for e in payload["edges"]),
        key=lambda e: (e["source"], e["target"], e["lag"]))
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def software_versions() -> dict[str, str]:
    from importlib import metadata

    out = {"python": platform.python_version()}
    for dist in ("chronoscope", "tigramite", "numpy", "pandas"):
        try:
            out[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            out[dist] = "not installed" if dist != "chronoscope" else "source checkout"
    return out


def matrix_facts(matrix_path: str | Path, meta: dict) -> dict[str, Any]:
    return {
        "path": str(matrix_path),
        "sha256": file_sha256(matrix_path),
        "rows": int(meta.get("n_rows", 0)),
        "time_start": str(meta.get("time_start")),
        "time_end": str(meta.get("time_end")),
        "kp_stamp": meta.get("kp_stamp", "unknown"),
    }


def discovery_details(graph: CausalGraph, meta: dict, matrix_path: str | Path) -> dict[str, Any]:
    """The audit details for one discovery run (pure; no writing)."""
    card = score_against_known_physics(graph)
    return {
        "kind": "causal_discovery",
        "matrix": matrix_facts(matrix_path, meta),
        "settings": {
            "method": "PCMCI with ParCorr (Tigramite)",
            "variables": list(meta.get("var_names", graph.variables)),
            "tau_max": meta.get("tau_max"),
            "pc_alpha": meta.get("pc_alpha"),
            "min_strength": meta.get("min_strength"),
            "detrend_days": meta.get("detrend_days", 0.0),
        },
        "software": software_versions(),
        "result": {
            "edge_count": len(graph),
            "edges": graph.to_dict()["edges"],
            "graph_sha256": graph_sha256(graph),
            "known_physics_passed": card.passed,
            "gating_found": f"{card.gating_found}/{card.gating_total}",
            "forbidden_edges": [
                {"source": e.source, "target": e.target, "lag": e.lag, "strength": e.strength}
                for e in card.violations
            ],
        },
    }


def explanation_details(result: dict, graph: CausalGraph, matrix_path: str | Path, meta: dict, *,
                        mode: str) -> dict[str, Any]:
    """The audit details for one explanation (``result`` as explain_top_events returns it)."""
    model = result["model"]
    events = []
    for exp in result["explanations"]:
        drivers = [c for c in exp["contributions"]
                   if c["var"] != model["target"] and c["contribution"] == c["contribution"]]
        top = max(drivers, key=lambda c: abs(c["contribution"]), default=None)
        events.append({
            "time": str(exp["time"]),
            "observed": exp["observed"],
            "predicted": exp["predicted"],
            "primary_cause": None if top is None else {k: top[k] for k in ("var", "lag", "value", "contribution")},
        })
    return {
        "kind": "causal_explanation",
        "matrix": matrix_facts(matrix_path, meta),
        "graph_sha256": graph_sha256(graph),
        "mode": mode,
        "model": {k: model[k] for k in ("target", "intercept", "parents", "r2", "n")},
        "events": events,
        "software": software_versions(),
    }


def record_discovery(audit: AuditLog, graph: CausalGraph, meta: dict, matrix_path: str | Path, *,
                     actor: str = ACTOR_DISCOVERY) -> AuditEntry:
    return audit.record(AuditEventType.CAUSAL_DISCOVERY_RUN, actor, discovery_details(graph, meta, matrix_path))


def record_explanation(audit: AuditLog, result: dict, graph: CausalGraph, matrix_path: str | Path, meta: dict,
                       *, mode: str, actor: str = ACTOR_EXPLANATION) -> AuditEntry:
    return audit.record(AuditEventType.CAUSAL_EXPLANATION_ISSUED, actor,
                        explanation_details(result, graph, matrix_path, meta, mode=mode))
