"""The solar wind recorder (scripts/solar_wind_feed.py) and EXP-061's figures, on made-up files."""

import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import solar_wind as sw

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("solar_wind_feed", ROOT / "scripts" / "solar_wind_feed.py")
sf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sf)


def _mag(t, bt, craft="ACE", quality=0):
    return {"time_tag": t, "source": craft, "active": craft == "SOLAR1", "bt": bt, "bx_gsm": 1.0, "by_gsm": None, "bz_gsm": -2, "overall_quality": quality}


def _wind(t, speed, craft="ACE"):
    return {"time_tag": t, "source": craft, "active": False, "proton_speed": speed, "proton_density": 3.5, "proton_temperature": 90000, "overall_quality": 0}


def _get(files):
    def get(name):
        if name not in files:
            raise OSError("down")
        return files[name]
    return get


def test_each_row_is_saved_once_and_corrections_replace_it(tmp_path, capsys):
    files = {"rtsw_mag_1m.json": [_mag("2026-12-26T00:01:00", 5.0), _mag("2026-12-25T23:59:00", 4.0)], "rtsw_wind_1m.json": [_wind("2026-12-26T00:01:10", 400.0)]}
    save = ["save", "--days", str(tmp_path / "days")]
    assert sf.main(save, get=_get(files)) == 0 and "3 new rows, 0 corrected" in capsys.readouterr().out
    first = {p.name: p.read_bytes() for p in (tmp_path / "days").iterdir()}
    assert sorted(first) == ["solar-wind-2026-12-25.csv.gz", "solar-wind-2026-12-26.csv.gz"]
    assert sf.main(save, get=_get(files)) == 0 and "0 new rows, 0 corrected" in capsys.readouterr().out
    assert first == {p.name: p.read_bytes() for p in (tmp_path / "days").iterdir()}
    files["rtsw_mag_1m.json"] = [_mag("2026-12-26T00:01:00", 6.0)]  # the older row is no longer in NOAA's file, but stays here
    assert sf.main(save, get=_get(files)) == 0 and "0 new rows, 1 corrected; 3 rows" in capsys.readouterr().out
    assert [r["bt"] for r in sf.load(tmp_path / "days") if r["instrument"] == "mag"] == ["4.0", "6.0"]


def test_one_file_that_fails_does_not_lose_the_other(tmp_path, capsys):
    assert sf.main(["save", "--days", str(tmp_path)], get=_get({"rtsw_mag_1m.json": [_mag("2026-12-26T00:01:00", 5.0)]})) == 1
    said = capsys.readouterr()
    assert "1 new rows" in said.out and "rtsw_wind_1m.json: not saved" in said.err and len(sf.load(tmp_path)) == 1


def test_a_gap_is_named_and_saved_copies_can_be_added(tmp_path, capsys):
    copy = tmp_path / "rtsw_mag_1m-old.json"
    copy.write_text(json.dumps([_mag("2026-12-24T02:00:00", 5.0), _mag("2026-12-25T02:00:00", 5.0)]))
    assert sf.main(["save", "--days", str(tmp_path / "d"), "--copies", str(copy)]) == 0
    assert "nothing from 2026-12-24T02:00:00Z to 2026-12-25T02:00:00Z" in capsys.readouterr().out


def test_the_feed_leaves_out_what_noaa_calls_bad(tmp_path):
    sf.save(tmp_path / "d", sf.rows_of("rtsw_mag_1m.json", [_mag("2026-12-26T00:01:00", 5.0), _mag("2026-12-26T00:02:00", 9.0, quality=2)]))
    assert sf.main(["feed", "--days", str(tmp_path / "d"), "--out", str(tmp_path / "x" / "feed.csv")]) == 0
    assert (tmp_path / "x" / "feed.csv").read_text().splitlines()[1:] == [
        "2026-12-26T00:01:00Z,ACE_bt,5.0", "2026-12-26T00:01:00Z,ACE_bx_gsm,1.0", "2026-12-26T00:01:00Z,ACE_bz_gsm,-2"]


def test_a_failed_read_is_tried_again():
    calls = []

    def opener(req, timeout):
        calls.append(req.full_url)
        raise OSError("down")

    with pytest.raises(OSError):
        sf.fetch("rtsw_mag_1m.json", opener, tries=3, sleep=lambda s: None)
    assert len(calls) == 3


@pytest.fixture(scope="module")
def wind():
    """One wind that wanders, seen by three spacecraft with their own small errors."""
    rng, idx = np.random.default_rng(0), pd.date_range("2026-12-26", periods=60 * 24 * 3, freq="1min")
    out = {}
    for q in sw.QUANTITIES:
        real = pd.Series(np.cumsum(rng.normal(size=len(idx))), index=idx).ewm(span=20).mean()
        out |= {f"{c}_{q}": real + rng.normal(0, 0.2, len(idx)) for c in sw.CRAFT}
    return out


def test_a_fault_starts_at_its_moment_and_ends_with_the_event(wind):
    s, a = wind["ACE_bt"], wind["ACE_bt"].index[2000]
    for kind in sw.FAULTS:
        x = sw.broken(s, a, kind, 5.0, np.random.default_rng(1))
        changed = (x != s).to_numpy().nonzero()[0]
        assert 2000 <= changed.min() <= 2001 and changed.max() == 2030, kind
    assert sw.broken(s, a, "stuck", 5.0, np.random.default_rng(1)).iloc[2000:2031].nunique() == 1


def test_scores_use_nothing_after_the_event(wind):
    a = wind["ACE_bt"].index[3000]
    later = {c: s.where(s.index <= a + sw.EVENT, 1e6) for c, s in wind.items()}
    assert sw.scored(wind, a) == sw.scored(later, a)


def test_a_very_large_shift_is_found_by_ours_and_by_the_vote(wind):
    r = sw.one((wind, wind["ACE_bt"].index[3000], "IMAP", "bz_gsm", "shift", 1, 60.0))
    assert r["ours"]["craft"] and r["ours"]["in3"] and r["vote"]["channel"]


def test_a_real_disagreement_is_counted_once(wind):
    t = wind["ACE_bt"].index
    off = wind | {"ACE_bt": wind["ACE_bt"].where((t < t[3000]) | (t > t[3060]), wind["ACE_bt"] + 20)}
    found = sw.disagreements(off, t[1500], t[-1])
    assert [(c, q) for _, c, q in found] == [("ACE", "bt")] and abs(found[0][0] - t[3000]) <= sw.EVENT
    assert sw.disagreements(wind, t[1500], t[-1]) == []


def test_the_run_and_its_verdict(wind, tmp_path):
    t = wind["ACE_bt"].index
    pd.concat([s.rename("value").rename_axis("time_utc").reset_index().assign(channel=c) for c, s in wind.items()]).to_csv(tmp_path / "f.csv", index=False)
    args = ["--feed", str(tmp_path / "f.csv"), "--since", str(t[2880]), "--until", str(t[-1]), "--repeats", "1", "--json", str(tmp_path / "o.json")]
    sw.main(args)
    out = json.loads((tmp_path / "o.json").read_text())
    assert out["A"]["events"] == 84 and set(out["A"]["by kind"]) == set(sw.FAULTS) and out["question 1"]["verdict"] in ("PASS", "FAIL")
    with pytest.raises(SystemExit):
        sw.main(args)  # the test is run once
