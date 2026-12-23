"""``keep_data``: old samples are deleted only when the mapping file asks, and never by mistake."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.cli import main
from src.chronoscope.pilot import store as s
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store

T0 = pd.Timestamp("2024-01-01")


def _days(a, b, freq="6h"):
    idx = pd.date_range(T0 + pd.Timedelta(days=a), T0 + pd.Timedelta(days=b), freq=freq, inclusive="left")
    return {c: pd.Series(np.arange(len(idx)) % 7 + 20.0, index=idx) for c in ("temp", "volt")}


def _store(tmp_path, monkeypatch, keep="100D", days=400):
    monkeypatch.setattr(s, "CHUNK_ROWS", 40)  # ten days in a file
    st = Store(tmp_path / "sat", create=True)
    st.append(_days(0, days))
    st.meta["keep_data"] = keep
    return st


def _files(st):
    return {f"{p.parent.name}/{p.name}" for p in st.root.glob("c*/*.parquet")}


def _config(tmp_path, extra=""):
    (tmp_path / "in").mkdir(exist_ok=True)
    path = tmp_path / "map.yaml"
    path.write_text(f"source: {{type: csv, path: 'in/*.csv', time_column: t}}\n{extra}", encoding="utf-8")
    return path


def _csv(tmp_path, name, a, b):
    pd.DataFrame(_days(a, b)).rename_axis("t").to_csv(tmp_path / "in" / name)


def test_whole_files_before_the_cut_go_and_the_rest_stays(tmp_path, monkeypatch):
    st = _store(tmp_path, monkeypatch)
    before, cut = st.frame("temp"), st.cut()
    n = st.prune()
    after = st.frame("temp")
    assert n == 2 * (len(before) - len(after)) > 0
    pd.testing.assert_frame_equal(after, before.iloc[-len(after):].reset_index(drop=True))
    assert cut - pd.Timedelta(days=10) <= after["timestamp"].iloc[0] <= cut
    assert st.prune() == 0
    st.append(_days(400, 401))  # the files go at the next write
    assert _files(st) == {c["file"] for cs in st.meta["chunks"].values() for c in cs} | set(st.meta["trash"])


def test_everything_is_kept_without_the_setting(tmp_path, monkeypatch):
    st = _store(tmp_path, monkeypatch, keep=None)
    assert st.cut() is None and st.prune() == 0
    assert len(st.frame("temp")) == 1600


def test_a_sample_from_the_future_deletes_nothing_it_should_not(tmp_path, monkeypatch):
    st = _store(tmp_path, monkeypatch)
    st.append({"temp": pd.Series([1.0], index=[pd.Timestamp("2099-01-01")])})
    real = pd.Timestamp.now(tz="UTC").tz_localize(None)
    assert abs(st.cut() - (real - pd.Timedelta("100D"))) < pd.Timedelta("1min")


def test_a_channel_that_stopped_keeps_its_last_file(tmp_path, monkeypatch):
    st = _store(tmp_path, monkeypatch)
    st.append({"dead": _days(0, 50)["temp"]})  # older than the cut: not taken
    assert "dead" not in st.channels
    st.meta["keep_data"] = None
    st.append({"dead": _days(0, 50)["temp"]})
    st.meta["keep_data"] = "100D"
    st.prune()
    assert 0 < len(st.frame("dead")) <= 40


def test_a_reader_goes_on_while_files_are_deleted(tmp_path, monkeypatch):
    st = _store(tmp_path, monkeypatch)
    st.save()
    reader = Store(st.root)
    st.prune()
    assert len(reader.frame("temp")) == 1600  # its files are still there
    st.append(_days(400, 401))
    pd.testing.assert_frame_equal(reader.frame("temp"), st.frame("temp"))  # they are gone: it reads the new list


def test_ingest_deletes_and_an_old_file_read_again_brings_nothing_back(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(s, "CHUNK_ROWS", 40)
    path = _config(tmp_path, "keep_data: 100D\n")
    _csv(tmp_path, "a.csv", 0, 200)
    _csv(tmp_path, "b.csv", 200, 400)
    run = ["pilot", "ingest", "--config", str(path), "--store", str(tmp_path / "sat")]
    assert main(run) == 0
    assert "as keep_data (100D) asks" in capsys.readouterr().out
    first = Store(tmp_path / "sat").frame("temp")
    assert first["timestamp"].iloc[0] > T0 + pd.Timedelta(days=280)
    _csv(tmp_path, "a.csv", 0, 201)  # changed, so it is read again
    assert main(run) == 0
    pd.testing.assert_frame_equal(Store(tmp_path / "sat").frame("temp"), first)


def test_live_mode_deletes_but_keeps_the_reports_as_they_were(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "CHUNK_ROWS", 40)
    path = _config(tmp_path)
    _csv(tmp_path, "a.csv", 0, 200)
    st, said = Store(tmp_path / "sat", create=True), []
    w.mark(st, str(T0 + pd.Timedelta(days=150)), str(T0 + pd.Timedelta(days=152)))
    args = dict(baseline_days=100)
    w.cycle(load_config(path), st, st.root / "reports", log=said.append, **args)
    [page] = (st.root / "reports").glob("anomaly_*.html")
    was = page.read_bytes()
    path = _config(tmp_path, "keep_data: 100D\n")
    _csv(tmp_path, "b.csv", 200, 400)
    w.cycle(load_config(path), st, st.root / "reports", log=said.append, **args)
    assert any(x.startswith("deleted ") for x in said)
    said.clear()
    _csv(tmp_path, "a.csv", 0, 199)  # the old file changes: its samples are not taken, no alert, no new report
    w.cycle(load_config(path), st, st.root / "reports", log=said.append, **args)
    assert not [x for x in said if "report" in x or "ALERT" in x]
    assert page.read_bytes() == was
    assert st.frame("temp")["timestamp"].iloc[0] > T0 + pd.Timedelta(days=280)


def test_late_samples_do_not_rewrite_a_report_whose_window_is_partly_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "CHUNK_ROWS", 40)
    path = _config(tmp_path, "keep_data: 100D\n")
    _csv(tmp_path, "a.csv", 0, 320)
    st, said = Store(tmp_path / "sat", create=True), []
    w.mark(st, str(T0 + pd.Timedelta(days=285)), str(T0 + pd.Timedelta(days=305)))
    run = dict(baseline_days=100, log=said.append)
    w.cycle(load_config(path), st, st.root / "reports", **run)
    [page] = (st.root / "reports").glob("anomaly_*.html")
    was = page.read_bytes()
    _csv(tmp_path, "b.csv", 320, 385.5)  # the cut now lies inside the window, days 284.9 to 286
    w.cycle(load_config(path), st, st.root / "reports", **run)
    late = pd.DataFrame(_days(285.75, 286)).rename_axis("t")
    late.index += pd.Timedelta("1h")
    late.to_csv(tmp_path / "in" / "late.csv")
    assert w.cycle(load_config(path), st, st.root / "reports", **run)["new"] == 2
    assert page.read_bytes() == was and not [x for x in said if "updated" in x]


@pytest.mark.parametrize("bad", ["30D", "800", "800 apples", "-900D", "[1]", "true"])
def test_a_wrong_time_is_refused(tmp_path, bad):
    with pytest.raises(PilotError, match="keep_data"):
        load_config(_config(tmp_path, f"keep_data: {bad}\n"))
