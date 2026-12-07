"""
Unit tests for SatNOGS telemetry -> resets vs geomagnetic storms.

Uses a fake decoder (frames are hex-encoded JSON) and a synthetic Kp series
with a known storm, so the expected rate ratio is known exactly.
"""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft.satnogs import (
    decode_frames,
    detect_resets,
    fetch_frames,
    main,
    max_kp_between,
    storm_reset_rates,
)

pytest.importorskip("scipy")


def _frame(payload: dict) -> str:
    return json.dumps(payload).encode().hex()


def _fake_decoder(raw: bytes) -> dict:
    d = json.loads(raw.decode())
    if d.get("bad"):
        raise ValueError("not a beacon")
    return d


def _rows():
    t = pd.Timestamp("2024-05-10T00:00:00Z")
    rows = []
    uptime = 0
    for i in range(48):  # one frame per hour for 2 days
        uptime = 0 if i in (5, 30, 33) else uptime + 3600  # resets at hours 5, 30, 33
        ts = t + pd.Timedelta(hours=i)
        rows.append({"timestamp": ts.isoformat(), "frame": _frame({"uptime_since_last": uptime, "seq": i, "batt": 8.1,
                                                                   "name": "x"})})
    rows.append(dict(rows[10], timestamp=(t + pd.Timedelta(hours=10, minutes=1)).isoformat()))  # duplicate
    rows.append({"timestamp": t.isoformat(), "frame": _frame({"bad": True})})
    rows.append({"timestamp": t.isoformat(), "frame": ""})
    return rows


def _kp():
    idx = pd.date_range("2024-05-09T00:00:00Z", "2024-05-13T00:00:00Z", freq="3h")
    kp = pd.Series(2.0, index=idx)
    kp[(idx >= "2024-05-11T00:00:00Z") & (idx < "2024-05-11T12:00:00Z")] = 8.7  # storm on day 2
    return kp


def test_decode_dedups_and_counts_failures():
    df = decode_frames(_rows(), _fake_decoder)
    assert len(df) == 48
    assert df.attrs["frames_failed"] == 2
    assert df.attrs["frames_total"] == 51
    assert "name" not in df.columns  # non-numeric dropped
    assert str(df.index.tz) == "UTC"


def test_decode_empty():
    df = decode_frames([], _fake_decoder)
    assert df.empty


def test_detect_resets_uptime_and_counter():
    df = decode_frames(_rows(), _fake_decoder)
    r = detect_resets(df)
    assert len(r) == 3
    assert "uptime_since_last" in r.iloc[0]["evidence"]
    idx = pd.date_range("2024-01-01", periods=4, freq="h", tz="UTC")
    r2 = detect_resets(pd.DataFrame({"reset_count": [3, 3, 4, 4]}, index=idx))
    assert list(r2["t"]) == [idx[2]]
    with pytest.raises(ValueError):
        detect_resets(pd.DataFrame({"batt": [1.0]}, index=idx[:1]))


def test_detect_resets_across_interleaved_packet_types():
    # COM and OBC beacons alternate; each counter only exists in its own packet type.
    idx = pd.date_range("2024-01-01", periods=6, freq="h", tz="UTC")
    df = pd.DataFrame({
        "reset_count": [5, np.nan, 5, np.nan, 6, np.nan],       # COM: rises at frame 4
        "obc_uptime_rst": [np.nan, 100, np.nan, 50, np.nan, 80],  # OBC: drops at frame 3
    }, index=idx)
    r = detect_resets(df)
    assert list(r["t"]) == [idx[3], idx[4]]
    assert list(r["t_prev"]) == [idx[2], idx[3]]
    assert "obc_uptime_rst 100->50" in r.iloc[0]["evidence"]


def test_detect_resets_ignores_single_corrupted_frame():
    idx = pd.date_range("2024-01-01", periods=5, freq="h", tz="UTC")
    df = pd.DataFrame({"reset_count": [81, 6527, 81, 82, 82]}, index=idx)
    r = detect_resets(df)
    assert list(r["t"]) == [idx[3]]  # the 6527 spike is not a reset; 81->82 is


def test_max_kp_includes_running_block():
    kp = _kp()
    t0 = pd.Timestamp("2024-05-11T01:00:00Z")
    assert max_kp_between(kp, t0, t0 + pd.Timedelta(minutes=30)) == 8.7
    assert max_kp_between(kp, pd.Timestamp("2024-05-10T04:00:00Z"), pd.Timestamp("2024-05-10T05:00:00Z")) == 2.0


def test_storm_reset_rates_known_answer():
    df = decode_frames(_rows(), _fake_decoder)
    res = storm_reset_rates(df, detect_resets(df), _kp())
    # storm covers gaps ending 2024-05-11T01..12 -> 12 storm hours; resets at h30, h33 are storm
    assert res.exposure_storm_h == pytest.approx(12.0)
    assert res.exposure_quiet_h == pytest.approx(35.0)
    assert (res.resets_storm, res.resets_quiet) == (2, 1)
    assert res.rate_ratio == pytest.approx((2 / 12) / (1 / 35))
    lo, hi = res.ratio_ci95
    assert lo < res.rate_ratio < hi
    assert "Not enough data" in res.verdict  # 12 h of storm < 24 h
    json.dumps(res.to_dict())


def test_long_gaps_are_skipped():
    df = decode_frames(_rows(), _fake_decoder).iloc[::13]  # 13 h gaps
    res = storm_reset_rates(df, detect_resets(df), _kp(), max_gap=pd.Timedelta(hours=12))
    assert res.gaps_used == 0 and res.gaps_skipped_long == len(df) - 1


def test_verdict_detects_strong_effect():
    idx = pd.date_range("2024-01-01", periods=24 * 40, freq="h", tz="UTC")
    rng = np.random.default_rng(0)
    storm = (idx.day % 4 == 0)
    up = np.zeros(len(idx))
    for i in range(1, len(idx)):
        p = 0.25 if storm[i] else 0.01
        up[i] = 0 if rng.random() < p else up[i - 1] + 3600
    df = pd.DataFrame({"uptime": up}, index=idx)
    kp = pd.Series(np.where(storm, 7.0, 1.0), index=idx)
    res = storm_reset_rates(df, detect_resets(df), kp)
    assert res.ratio_ci95[0] > 1
    assert "more frequent during storms" in res.verdict


class _Resp:
    def __init__(self, code, payload=None, headers=None):
        self.status_code, self._p, self.headers = code, payload, headers or {}

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class _Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params, headers))
        return self.responses.pop(0)


def test_fetch_pages_and_retries():
    sess = _Session([
        _Resp(200, {"results": [{"frame": "aa"}], "next": "https://db.satnogs.org/api/telemetry/?cursor=2"}),
        _Resp(429, headers={"Retry-After": "0"}),
        _Resp(200, {"results": [{"frame": "bb"}], "next": None}),
    ])
    rows = list(fetch_frames(47959, "2024-01-01", "2024-02-01", token="t", session=sess, sleep=lambda s: None))
    assert [r["frame"] for r in rows] == ["aa", "bb"]
    assert sess.calls[0][2]["Authorization"] == "Token t"
    assert sess.calls[0][1]["satellite"] == 47959
    assert sess.calls[2][1] is None  # next link carries the query


def test_fetch_auth_error():
    with pytest.raises(PermissionError):
        list(fetch_frames(1, "a", "b", session=_Session([_Resp(401)])))


def test_cli_analyze(tmp_path, capsys):
    df = decode_frames(_rows(), _fake_decoder)
    hk = tmp_path / "hk.parquet"
    df.to_parquet(hk)
    kp = _kp()
    kpf = tmp_path / "kp.parquet"
    pd.DataFrame({"timestamp": kp.index, "kp": kp.to_numpy()}).to_parquet(kpf)
    out = tmp_path / "res.json"
    main(["analyze", "--hk", str(hk), "--kp", str(kpf), "--json", str(out)])
    payload = json.loads(out.read_text())
    assert payload["result"]["resets_storm"] == 2
    assert len(payload["resets"]) == 3
    assert "resets detected 3" in capsys.readouterr().out


def test_cli_analyze_start_and_end(tmp_path):
    hk = tmp_path / "hk.parquet"
    decode_frames(_rows(), _fake_decoder).to_parquet(hk)
    kpf = tmp_path / "kp.parquet"
    kp = _kp()
    pd.DataFrame({"timestamp": kp.index, "kp": kp.to_numpy()}).to_parquet(kpf)
    out = tmp_path / "res.json"
    base = ["analyze", "--hk", str(hk), "--kp", str(kpf), "--json", str(out)]
    main(base + ["--start", "2024-05-11"])  # drops the hour-5 reset
    payload = json.loads(out.read_text())
    assert payload["result"]["frames"] == 24
    assert len(payload["resets"]) == 2
    main(base + ["--end", "2024-05-11"])  # keeps only the hour-5 reset
    assert len(json.loads(out.read_text())["resets"]) == 1


def test_cli_single_counter_brackets_reset_with_its_own_frames(tmp_path):
    # An OBC frame one minute before the COM frame must not squeeze the reset into that minute.
    idx = pd.to_datetime(["2024-05-10T22:00Z", "2024-05-11T13:59Z", "2024-05-11T14:00Z", "2024-05-11T15:00Z"])
    df = pd.DataFrame({"reset_count": [1, np.nan, 2, 2], "uptime": [9, np.nan, 5, 4],
                       "obc_uptime_rst": [np.nan, 100, np.nan, np.nan]}, index=idx)
    hk, kpf, out = tmp_path / "hk.parquet", tmp_path / "kp.parquet", tmp_path / "r.json"
    df.to_parquet(hk)
    kp = _kp()
    pd.DataFrame({"timestamp": kp.index, "kp": kp.to_numpy()}).to_parquet(kpf)
    main(["analyze", "--hk", str(hk), "--kp", str(kpf), "--json", str(out), "--max-gap-hours", "24",
          "--reset-cols", "reset_count", "--uptime-cols", "none"])
    payload = json.loads(out.read_text())
    assert payload["result"]["frames"] == 3
    assert len(payload["resets"]) == 1  # uptime drops ignored
    assert payload["resets"][0]["t_prev"].startswith("2024-05-10 22:00")
    assert payload["resets"][0]["max_kp"] == 8.7
