"""The live feed of two real satellites (scripts/goes_feed.py) and EXP-048's figures, on made-up files."""

import csv
import gzip
import importlib.util
import json
import urllib.error
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft import goes_live as gl

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("goes_feed", ROOT / "scripts" / "goes_feed.py")
gf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gf)


class Fake:
    """NOAA's files: path -> rows. ``fail``: paths that cannot be read."""

    def __init__(self, files, fail=()):
        self.files, self.fail = files, set(fail)

    def get(self, path):
        if path in self.fail:
            raise OSError("down")
        return self.files.get(path, [])


def _x(t, v, sat=19):
    return {"time_tag": t, "satellite": sat, "flux": v, "energy": "0.1-0.8nm", "electron_contaminaton": True}


def _rows(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def test_channel_names_and_values():
    mag = {"time_tag": "2026-12-16T05:00:00Z", "satellite": 18, "He": 1.5, "Hp": None, "Hn": -2, "total": 3.0, "arcjet_flag": False}
    assert [c for _, c, _ in gf.samples("magnetometers", [mag])] == ["G18_mag_He", "G18_mag_Hn", "G18_mag_total"]
    e = {"time_tag": "2026-12-16T05:00:00Z", "satellite": 18, "flux": 4.0, "energy": ">=2 MeV"}
    assert gf.samples("integral-electrons", [e]) == [("2026-12-16T05:00:00Z", "G18_electron_total_over_2MeV", 4.0)]


def test_a_feed_adds_each_sample_once_and_corrections_again(tmp_path):
    files = {"primary/xrays-7-day.json": [_x("2026-12-16T05:00:00Z", 1.0)],
             "primary/xrays-6-hour.json": [_x("2026-12-16T05:00:00Z", 1.0), _x("2026-12-16T05:01:00Z", 2.0)]}
    said = []
    feed = gf.Feed(tmp_path, Fake(files, fail=["primary/euvs-6-hour.json"]), said.append)
    assert feed.round("7-day") == (1, 0) and not (tmp_path / gf.ARRIVALS).exists()  # history did not arrive just now
    assert feed.round("6-hour") == (1, 0) and "euvs: not read, will retry" in said[0]
    files["primary/xrays-6-hour.json"][1] = _x("2026-12-16T05:01:00Z", 2.5)
    assert feed.round("6-hour") == (0, 1) and feed.round("6-hour") == (0, 0)
    assert [r["value"] for r in _rows(tmp_path / gf.FEED)] == ["1.0", "2.0", "2.5"]
    assert gl.feed(tmp_path)["G19_xray_0.1-0.8nm"].tolist() == [1.0, 2.5]
    assert gf.Feed(tmp_path, Fake(files)).round("6-hour") == (0, 0)  # a restart goes on


def test_only_changed_files_are_sent_again():
    asked = []

    class Answer:
        def __init__(self):
            self.headers = {"Content-Encoding": "gzip", "Last-Modified": "Wed, 23 Dec 2026 04:58:00 GMT"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return gzip.compress(b"[]")

    def opener(req, timeout):
        asked.append(req.get_header("If-modified-since"))
        if asked[-1]:
            raise urllib.error.HTTPError(req.full_url, 304, "same", {}, None)
        return Answer()

    s = gf.Source(opener)
    assert s.get("a.json") == [] and s.get("a.json") is None and asked == [None, "Wed, 23 Dec 2026 04:58:00 GMT"]


def test_the_command(tmp_path, capsys):
    files = {"primary/xrays-7-day.json": [_x("2026-12-16T05:00:00Z", 1.0)], "primary/xray-flares-7-day.json": [{"begin_time": "x"}]}
    assert gf.main(["--out", str(tmp_path), "--once"], source=Fake(files)) == 0
    assert "1 samples of 1 channels" in capsys.readouterr().out and json.loads((tmp_path / gf.FLARES).read_text())
    assert gf.main(["--out", str(tmp_path / "b"), "--once"], source=Fake({})) == 1
    with pytest.raises(SystemExit):
        gf.main(["--out", str(tmp_path), "--every", "1"])


def _live(folder):
    idx = pd.date_range("2026-12-16", periods=60 * 24 * 7, freq="1min")
    rng = np.random.default_rng(0)
    data = {f"G19_mag_{k}": pd.Series(rng.normal(size=len(idx)), index=idx) for k in range(30)}
    data["G19_xray_long"] = pd.Series(rng.normal(size=len(idx)), index=idx)
    starts = [idx[60 * 24 * 6 + 100 * k] for k in range(1, 10)]
    for t in starts:
        data["G19_xray_long"].loc[t:t + pd.Timedelta("20min")] += 30
    rows = [(t.strftime("%Y-%m-%dT%H:%M:%SZ"), c, v) for c, s in data.items() for t, v in s.items()]
    pd.DataFrame(rows, columns=["time_utc", "channel", "value"]).to_csv(folder / "feed.csv", index=False)
    (folder / "flares.json").write_text(json.dumps([{"begin_time": f"{t:%Y-%m-%dT%H:%M:%SZ}", "max_class": "B5"} for t in starts]))
    return data, starts, idx


def test_flares_and_the_verdict(tmp_path):
    _, starts, idx = _live(tmp_path)
    out = gl.flares(tmp_path, idx[60 * 24 * 6], idx[-1], ordinary=5)
    assert out["flares"] == 9 and out["right"]["ours"]["10"] == 9 and out["chance"] < 1e-6 and out["ordinary moments"] == 5
    assert out["verdict"] == ("PASS" if out["right"]["z"]["10"] < 9 else "FAIL")
    assert gl.flares(tmp_path, starts[-2], idx[-1], ordinary=1)["verdict"] == "TOO FEW FLARES"


def test_a_score_uses_nothing_later(tmp_path):
    s = pd.Series(np.random.default_rng(1).normal(size=3_000), index=pd.date_range("2026-12-16", periods=3_000, freq="1min"))
    w = s.copy()
    w.iloc[2_006:] = 99
    assert gl.score(s, s.index[2_000], 5) == gl.score(w, s.index[2_000], 5)


def test_delay_and_completeness(tmp_path):
    t = pd.date_range("2026-12-16", periods=40, freq="1min")
    text = [x.strftime("%Y-%m-%dT%H:%M:%SZ") for x in t]
    pd.DataFrame({"time_utc": text, "channel": "G19_xray_long", "value": np.arange(40.0)}).to_csv(tmp_path / "feed.csv", index=False)
    pd.DataFrame({"time_utc": text, "channel": "G19_xray_long",
                  "arrived_utc": [(x + pd.Timedelta("3min")).strftime("%Y-%m-%dT%H:%M:%SZ") for x in t]}).to_csv(tmp_path / "arrivals.csv", index=False)
    st = Store(tmp_path / "s", create=True)
    s = pd.Series(np.arange(40.0), index=t)
    s.iloc[3] = 77
    st.append({"G19_xray_long": s.drop(t[5])})
    d = gl.delay(tmp_path, st)
    assert d["every minute"]["median"] == 180 and d["every 5 minutes"] == {"samples": 0}
    assert (d["samples checked"], d["missing"], d["different"]) == (33, 1, 1)
