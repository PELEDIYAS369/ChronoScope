"""
DEC-035: Kp stamped at the start of its 3-hour interval looks up to two hours ahead, and PCMCI reads that as
Kp driving the solar wind. Stamped from the end of its interval, the same data give no reverse edge.

Synthetic: hourly "bz_min" is AR(1); each 3-hour "Kp" sums up -bz over its own interval, like the real
index. Needs tigramite (skipped without it).
"""

import numpy as np
import pytest

pytest.importorskip("tigramite")

from src.chronoscope.causal.discovery import run_pcmci, trailing_detrend  # noqa: E402
from src.chronoscope.causal.evaluation import score_against_known_physics  # noqa: E402


def _bz_and_kp(seed: int, hours: int = 3000):
    rng = np.random.default_rng(seed)
    bz = np.zeros(hours)
    for t in range(1, hours):
        bz[t] = 0.6 * bz[t - 1] + rng.normal()
    blocks = hours // 3
    kp = np.array([-bz[3 * b:3 * b + 3].mean() for b in range(blocks)]) + rng.normal(0, 0.3, blocks)
    from_start = np.array([kp[t // 3] for t in range(3 * blocks)])
    # from the end: hour t sees the latest interval that ended by t + 1
    from_end = np.array([kp[(t + 1) // 3 - 1] if (t + 1) // 3 >= 1 else np.nan for t in range(3 * blocks)])
    return bz[:3 * blocks], from_start, from_end


def _reverse_edges(graph):
    return [e for e in graph.edges() if e.source == "kp" and e.target == "bz_min"]


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_kp_from_interval_start_fakes_kp_driving_bz(seed):
    bz, from_start, _ = _bz_and_kp(seed)
    g = run_pcmci(np.column_stack([bz, from_start]), ["bz_min", "kp"], tau_max=4, pc_alpha=0.01)
    assert any(e.lag == 1 and abs(e.strength) > 0.3 for e in _reverse_edges(g))
    assert score_against_known_physics(g).passed is False


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_kp_from_interval_end_gives_no_reverse_edge(seed):
    _, _, from_end = _bz_and_kp(seed)
    bz, _, _ = _bz_and_kp(seed)
    g = run_pcmci(np.column_stack([bz, from_end]), ["bz_min", "kp"], tau_max=4, pc_alpha=0.01)
    assert _reverse_edges(g) == []
    assert g.has_edge("bz_min", "kp") and g.edge("bz_min", "kp", 1).strength < 0
    assert score_against_known_physics(g).passed is True


def test_trailing_detrend_uses_only_the_past():
    t = np.arange(200, dtype=float)
    data = np.column_stack([t, np.where(t % 50 == 0, np.nan, 5.0)])
    out = trailing_detrend(data, 10)
    assert np.isnan(out[:4, 0]).all() and not np.isnan(out[4, 0])  # needs half a window
    assert out[20, 0] == pytest.approx(4.5)  # 20 minus the mean of 11..20
    assert np.nanmax(np.abs(out[10:, 1])) == pytest.approx(0.0)  # a constant has no anomaly
    changed = data.copy()
    changed[150:, 0] += 1000.0  # a change later on must not move earlier rows
    assert np.allclose(trailing_detrend(changed, 10)[:150], out[:150], equal_nan=True)
    assert np.allclose(trailing_detrend(data, 1), data, equal_nan=True)
