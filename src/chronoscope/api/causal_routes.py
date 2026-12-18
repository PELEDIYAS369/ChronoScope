# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
ChronoScope AI — causal questions over REST (DEC-035, board task t09)

Endpoints under /api/v1/causal, each needing an X-API-Key like the rest of /api/v1. They read the corpus
named by CHRONOSCOPE_CORPUS_ROOT (its derived/hourly_features.parquet and derived/causal_graph.json):

  GET  /causal/graph                 the saved causal graph, its fingerprint and the known-physics scorecard
  POST /causal/discover              run discovery (PCMCI) with the given settings; optionally save the graph
  GET  /causal/drivers?target=kp     what drives a variable, strongest first, from the saved graph
  GET  /causal/explain?top=5         the strongest events of a variable, each split into its drivers
  GET  /causal/explain/at?time=...   one hour, split into its drivers

Discovery and explanations are written to the server's audit log (the chain behind /api/v1/audit/*), with
the input file's hash, settings, versions and result, so any answer can be rerun and compared.

Discovery needs Tigramite (the GPL "causal" extra); without it, /discover answers 501 and the rest work
from a saved graph.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from src.chronoscope.api.security import verify_api_key

CORPUS_ROOT_ENV = "CHRONOSCOPE_CORPUS_ROOT"

causal_router = APIRouter(prefix="/causal", tags=["Causal"], dependencies=[Depends(verify_api_key)])


class DiscoverRequest(BaseModel):
    variables: list[str] | None = Field(None, description="Matrix columns; default bz_min, bt_max, kp.")
    tau_max: int = Field(6, ge=1, le=24, description="Largest lag, in hours.")
    alpha: float = Field(0.01, gt=0, le=0.2, description="Significance level.")
    min_strength: float = Field(0.1, ge=0, le=1, description="Drop edges with |partial correlation| below this.")
    detrend_days: float = Field(0.0, ge=0, le=365, description="Trailing-mean detrend window in days; 0 = off.")
    save: bool = Field(False, description="Save the graph as the corpus's causal graph.")


def _root() -> Path:
    raw = os.environ.get(CORPUS_ROOT_ENV, "").strip()
    if not raw:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            f"No corpus configured. Set {CORPUS_ROOT_ENV} to the corpus folder.")
    root = Path(raw)
    if not root.is_dir():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"{CORPUS_ROOT_ENV} is not a folder.")
    return root


def _audit():
    from src.chronoscope.api.routes import get_controller

    return get_controller().audit_log


def _saved(root: Path) -> dict:
    from src.chronoscope.causal.explanation import CAUSAL_GRAPH_RELPATH

    path = root / CAUSAL_GRAPH_RELPATH
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "No saved causal graph. Run POST /api/v1/causal/discover with save=true, or "
                            "python -m src.chronoscope.causal.discovery --root <corpus> --save.")
    return json.loads(path.read_text(encoding="utf-8"))


def _scorecard(graph) -> dict:
    from src.chronoscope.causal.evaluation import score_against_known_physics

    card = score_against_known_physics(graph)
    return {"passed": card.passed, "gating_found": card.gating_found, "gating_total": card.gating_total,
            "forbidden_edges": [{"source": e.source, "target": e.target, "lag": e.lag, "strength": e.strength}
                                for e in card.violations]}


def _jsonable_meta(meta: dict) -> dict:
    return {k: (str(v) if isinstance(v, datetime) or hasattr(v, "isoformat") else v) for k, v in meta.items()}


def _explanation_out(result: dict, entry) -> dict:
    out = {"model": result["model"], "events": []}
    for exp in result["explanations"]:
        contributions = [{k: (None if isinstance(v, float) and v != v else v) for k, v in c.items()}
                         for c in exp["contributions"]]
        out["events"].append({"time": str(exp["time"]), "observed": exp["observed"],
                              "predicted": exp["predicted"], "baseline": exp["intercept"],
                              "contributions": contributions})
    out["audit"] = {"entry_id": entry.entry_id, "entry_hash": entry.entry_hash}
    out["note"] = ("Attribution under the discovered causal structure, assuming linear effects: "
                   "a causal estimate, not a counterfactual proof.")
    return out


@causal_router.get("/graph")
def causal_graph():
    from src.chronoscope.causal.graph import CausalGraph
    from src.chronoscope.causal.provenance import graph_sha256

    saved = _saved(_root())
    graph = CausalGraph.from_dict(saved["graph"])
    return {"graph": saved["graph"], "metadata": saved.get("metadata", {}),
            "graph_sha256": graph_sha256(graph), "scorecard": _scorecard(graph)}


@causal_router.post("/discover")
def causal_discover(req: DiscoverRequest):
    from src.chronoscope.causal.discovery import discover_from_corpus
    from src.chronoscope.causal.provenance import record_discovery
    from src.chronoscope.corpus.training import HOURLY_FEATURES_RELPATH

    root = _root()
    try:
        graph, meta = discover_from_corpus(root, var_names=req.variables, tau_max=req.tau_max,
                                           pc_alpha=req.alpha, min_strength=req.min_strength,
                                           detrend_days=req.detrend_days)
    except ImportError as e:
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The corpus has no feature matrix yet.") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    entry = record_discovery(_audit(), graph, meta, root / HOURLY_FEATURES_RELPATH, actor="api.causal")
    card = _scorecard(graph)
    if req.save:
        from src.chronoscope.causal.explanation import CAUSAL_GRAPH_RELPATH

        out = root / CAUSAL_GRAPH_RELPATH
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"graph": graph.to_dict(), "metadata": _jsonable_meta(meta),
                                   "passed_known_physics": card["passed"]}, indent=2), encoding="utf-8")
    return {"graph": graph.to_dict(), "metadata": _jsonable_meta(meta), "scorecard": card,
            "graph_sha256": entry.details["result"]["graph_sha256"], "saved": req.save,
            "audit": {"entry_id": entry.entry_id, "entry_hash": entry.entry_hash}}


@causal_router.get("/drivers")
def causal_drivers(target: str = Query("kp", description="Variable whose drivers to list."),
                   include_self: bool = Query(False, description="Also list the variable's own past.")):
    from src.chronoscope.causal.graph import CausalGraph

    graph = CausalGraph.from_dict(_saved(_root())["graph"])
    if target not in graph.variables:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{target!r} is not in the graph {graph.variables}.")
    edges = [e for e in graph.edges_into(target) if include_self or e.source != target]
    edges.sort(key=lambda e: -abs(e.strength))
    return {"target": target, "drivers": [{"source": e.source, "lag_hours": e.lag, "strength": e.strength,
                                           "p_value": e.p_value} for e in edges]}


def _explain(run, *, target: str, mode: str, window: int):
    from src.chronoscope.causal.discovery import _load_matrix
    from src.chronoscope.causal.provenance import record_explanation
    from src.chronoscope.corpus.training import HOURLY_FEATURES_RELPATH

    root = _root()
    _saved(root)  # explanations use the saved graph, never a fresh discovery behind the caller's back
    used: list = []
    try:
        result = run(root, target=target, include_autoregressive=mode == "full",
                     exogenous_lags=window if mode == "driver" else None, return_graph=used)
    except FileNotFoundError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The corpus has no feature matrix yet.") from e
    except LookupError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    _data, meta = _load_matrix(root, list(used[0].variables))
    entry = record_explanation(_audit(), result, used[0], root / HOURLY_FEATURES_RELPATH, meta, mode=mode,
                               actor="api.causal")
    return _explanation_out(result, entry)


@causal_router.get("/explain")
def causal_explain(target: str = Query("kp"), top: int = Query(5, ge=1, le=50),
                   mode: Literal["full", "driver"] = Query("full", description="full: with the variable's own "
                                                           "persistence; driver: outside drivers over a window."),
                   window: int = Query(6, ge=1, le=48, description="Lag window in hours for mode=driver.")):
    from src.chronoscope.causal.explanation import explain_top_events

    return _explain(lambda root, **kw: explain_top_events(root, top=top, **kw), target=target, mode=mode,
                    window=window)


@causal_router.get("/explain/at")
def causal_explain_at(time: datetime = Query(..., description="Any time inside the hour to explain (UTC)."),
                      target: str = Query("kp"), mode: Literal["full", "driver"] = Query("full"),
                      window: int = Query(6, ge=1, le=48)):
    from src.chronoscope.causal.explanation import explain_at

    return _explain(lambda root, **kw: explain_at(root, time, **kw), target=target, mode=mode, window=window)
