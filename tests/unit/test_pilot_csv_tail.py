"""A CSV file that a logger keeps appending to is read from where the last read stopped (files.csv_parts)."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.files import csv_parts, read_file
from src.chronoscope.pilot.sources import ingest
from src.chronoscope.pilot.store import Store

T0 = pd.Timestamp("2026-03-01")


def _cfg(tmp_path, extra=""):
    p = tmp_path / "sat.yaml"
    p.write_text("source: {type: csv, path: t.csv, time_column: time" + extra + "}\n", encoding="utf-8")
    return load_config(p)


def _lines(start, n, seed=0):
    rng = np.random.default_rng(seed + start)
    return "".join(f"{(T0 + pd.Timedelta(seconds=start + i)).isoformat()},{rng.normal():.4f},{rng.integers(9)}\n"
                   for i in range(n))


def _add(path, text, mode="a"):
    with open(path, mode, encoding="utf-8", newline="") as f:
        f.write(text)


def read_csv_new(path, cfg, tail):
    """What all parts together say: samples, rows dropped, the last tail, whether only new lines were read."""
    parts = list(csv_parts(path, cfg, tail))
    parts = [p for p in parts if p.only_new == parts[-1].only_new]
    channels = dict.fromkeys(c for p in parts for c in p.batch)
    return ({c: pd.concat([p.batch[c] for p in parts if c in p.batch]) for c in channels}, sum(p.bad for p in parts),
            parts[-1].tail, parts[-1].only_new)


def _whole(cfg, path):
    batch, _ = read_file(path, cfg)
    return batch


def test_only_the_new_lines_are_read(tmp_path):
    cfg, f = _cfg(tmp_path), tmp_path / "t.csv"
    _add(f, "time,a,b\n" + _lines(0, 5), "w")
    batch, bad, tail, only_new = read_csv_new(f, cfg, None)
    assert not only_new and bad == 0 and len(batch["a"]) == 5 and tail["offset"] == f.stat().st_size
    _add(f, _lines(5, 3))
    batch, bad, tail2, only_new = read_csv_new(f, cfg, tail)
    assert only_new and bad == 0 and list(batch) == ["a", "b"]
    assert list(batch["a"].index) == [T0 + pd.Timedelta(seconds=s) for s in (5, 6, 7)]
    assert tail2["offset"] == f.stat().st_size and tail2["head"] == tail["head"] == len("time,a,b\n")
    batch, _, tail3, only_new = read_csv_new(f, cfg, tail2)  # touched, nothing added
    assert only_new and batch == {} and tail3 == tail2


def test_a_line_still_being_written_is_read_again(tmp_path):
    cfg, f = _cfg(tmp_path), tmp_path / "t.csv"
    _add(f, "time,a,b\n" + _lines(0, 2) + f"{(T0 + pd.Timedelta(seconds=2)).isoformat()},1", "w")
    batch, _, tail, _ = read_csv_new(f, cfg, None)
    assert batch["a"].iloc[-1] == "1" and tail["offset"] < f.stat().st_size  # cut short: read, but again later
    _add(f, "2.5,4\n" + _lines(3, 1))
    batch, _, tail, only_new = read_csv_new(f, cfg, tail)
    assert only_new and batch["a"].iloc[0] == "12.5" and batch["b"].iloc[0] == "4" and len(batch["a"]) == 2


@pytest.mark.parametrize("complete", [0, 1])
def test_a_time_cut_off_mid_way_is_not_counted_or_kept(tmp_path, complete):
    cfg, f = _cfg(tmp_path), tmp_path / "t.csv"
    _add(f, "time,a,b\n" + _lines(0, 3), "w")
    _, _, tail, _ = read_csv_new(f, cfg, None)
    _add(f, _lines(3, complete) + "2026-03-0")  # the logger was cut off in the middle of a time
    batch, bad, tail, only_new = read_csv_new(f, cfg, tail)
    assert only_new and bad == 0 and len(batch.get("a", [])) == complete
    _add(f, f"1T00:00:0{3 + complete},7,7\n")
    batch, bad, _, only_new = read_csv_new(f, cfg, tail)
    assert only_new and bad == 0 and batch["a"].index.tolist() == [T0 + pd.Timedelta(seconds=3 + complete)]


@pytest.mark.parametrize("change", ["edited", "cut short", "replaced", "settings"])
def test_anything_else_means_reading_it_whole(tmp_path, change):
    cfg, f = _cfg(tmp_path), tmp_path / "t.csv"
    first = "time,a,b\n" + _lines(0, 5)
    _add(f, first, "w")
    _, _, tail, _ = read_csv_new(f, cfg, None)
    if change == "edited":  # same length, one digit changed in the middle
        i = first.index(",", 40) + 2
        _add(f, first[:i] + ("1" if first[i] != "1" else "2") + first[i + 1:] + _lines(5, 1), "w")
    elif change == "cut short":
        _add(f, "time,a,b\n" + _lines(0, 2), "w")
    elif change == "replaced":
        _add(f, "time,a,b\n" + _lines(100, 9, seed=5), "w")
    else:
        _add(f, _lines(5, 1))
        cfg = _cfg(tmp_path, ", missing: ['-']")
    batch, _, tail2, only_new = read_csv_new(f, cfg, tail)
    assert not only_new
    assert {c: s.to_dict() for c, s in batch.items()} == {c: s.to_dict() for c, s in _whole(cfg, f).items()}
    assert tail2["offset"] == f.stat().st_size


def test_skipped_rows_byte_order_mark_and_windows_line_breaks(tmp_path):
    cfg, f = _cfg(tmp_path, ", skip_rows: 2, delimiter: ';'"), tmp_path / "t.csv"
    rows = lambda a, n: _lines(a, n).replace(",", ";").replace("\n", "\r\n")  # noqa: E731
    f.write_bytes("\ufeff# exported by the ground station\r\n# units: V\r\ntime;a;b\r\n".encode() + rows(0, 3).encode())
    _, _, tail, _ = read_csv_new(f, cfg, None)
    with open(f, "ab") as fh:
        fh.write(rows(3, 2).encode())
    batch, bad, _, only_new = read_csv_new(f, cfg, tail)
    assert only_new and bad == 0 and list(batch) == ["a", "b"] and len(batch["a"]) == 2


def test_long_layout(tmp_path):
    cfg = _cfg(tmp_path, ", layout: long, channel_column: ch, value_column: v")
    f = tmp_path / "t.csv"
    _add(f, "time,ch,v\n2026-03-01T00:00:00,a,1\n2026-03-01T00:00:00,b,2\n", "w")
    _, _, tail, _ = read_csv_new(f, cfg, None)
    _add(f, "2026-03-01T00:00:01,b,3\n")
    batch, _, _, only_new = read_csv_new(f, cfg, tail)
    assert only_new and list(batch) == ["b"] and batch["b"].tolist() == ["3"]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_store_fed_piece_by_piece_equals_one_fed_the_whole_file(tmp_path, seed):
    """Bytes arrive in random pieces, cut anywhere, and the store is brought up to date after each."""
    rng = np.random.default_rng(seed)
    text = "time,a,b\n" + _lines(0, 400, seed)
    cuts = np.sort(rng.choice(np.arange(1, len(text)), size=60, replace=False)).tolist() + [len(text)]
    (tmp_path / "piece").mkdir()
    (tmp_path / "whole").mkdir()
    cfg, f = _cfg(tmp_path / "piece"), tmp_path / "piece" / "t.csv"
    st, done, logs = Store(tmp_path / "piece" / "store", create=True), 0, []
    for c in cuts:
        _add(f, text[done:c], "a" if done else "w")
        done = c
        st = Store(tmp_path / "piece" / "store") if done > cuts[0] else st  # a new process each time
        ingest(cfg, st, log=logs.append)
    read_new = sum("(new lines)" in x for x in logs)
    assert read_new >= 50  # all but the first few pieces (until the header is complete) read only new lines

    cfg2, f2 = _cfg(tmp_path / "whole"), tmp_path / "whole" / "t.csv"
    f2.write_text(text, encoding="utf-8")
    one = Store(tmp_path / "whole" / "store", create=True)
    ingest(cfg2, one, log=lambda *_: None)
    for ch in ("a", "b"):
        (k1, s1), (k2, s2) = st.load(ch), one.load(ch)
        assert k1 == k2 and len(s1) == 400
        pd.testing.assert_series_equal(s1, s2)


def test_live_rounds_read_each_line_once(tmp_path):
    cfg, f = _cfg(tmp_path), tmp_path / "t.csv"
    _add(f, "time,a,b\n" + _lines(0, 50), "w")
    st, logs = Store(tmp_path / "store", create=True), []
    assert ingest(cfg, st, log=logs.append)["new"] == 100
    _add(f, _lines(50, 6))
    got = ingest(cfg, st, log=logs.append)
    assert got["new"] == 12 and got["earliest"] == T0 + pd.Timedelta(seconds=50)
    assert logs[-1] == "read t.csv (new lines): 12 samples in 2 channels"


def test_lines_are_read_again_when_storing_them_failed(tmp_path, monkeypatch):
    cfg, f = _cfg(tmp_path), tmp_path / "t.csv"
    _add(f, "time,a,b\n" + _lines(0, 5), "w")
    st = Store(tmp_path / "store", create=True)
    ingest(cfg, st, log=lambda *_: None)
    before = dict(st.meta["tails"])
    _add(f, _lines(5, 3))
    real = Store.append

    def full_disk(self, batch):
        raise OSError("No space left on device")

    monkeypatch.setattr(Store, "append", full_disk)
    with pytest.raises(OSError):
        ingest(cfg, st, log=lambda *_: None)  # live mode logs it and tries again next round, with the same store
    assert st.meta["tails"] == before
    monkeypatch.setattr(Store, "append", real)
    assert ingest(cfg, st, log=lambda *_: None)["new"] == 6 and len(st.load("a")[1]) == 8


def test_a_compressed_file_is_read_whole(tmp_path):
    import gzip

    (tmp_path / "sat.yaml").write_text("source: {type: csv, path: t.csv.gz, time_column: time}\n", encoding="utf-8")
    cfg, f = load_config(tmp_path / "sat.yaml"), tmp_path / "t.csv.gz"
    with gzip.open(f, "wt", encoding="utf-8", newline="") as g:
        g.write("time,a,b\n" + _lines(0, 5))
    batch, bad, tail, only_new = read_csv_new(f, cfg, None)
    assert bad == 0 and tail is None and not only_new
    assert sorted(batch) == ["a", "b"] and len(batch["a"]) == 5
    store = Store(tmp_path / "store", create=True)
    ingest(cfg, store, log=lambda *_: None)
    assert sorted(store.channels) == ["a", "b"]


@pytest.mark.parametrize("size", [40, 300, 5000])
def test_a_file_read_in_blocks_gives_the_same_samples(tmp_path, monkeypatch, size):
    from src.chronoscope.pilot import files

    (tmp_path / "sat.yaml").write_text("source: {type: csv, path: t.csv, time_column: time, skip_rows: 1}\n", encoding="utf-8")
    cfg, f = load_config(tmp_path / "sat.yaml"), tmp_path / "t.csv"
    lines = _lines(0, 200).splitlines(True)
    lines[50] = lines[50].rsplit(",", 1)[0] + ',"two\nlines, and a ""quote"""\n'
    lines[90] = "no time,1,2\n"
    lines[120:130] = ["\n"] * 3
    f.write_text("Title\n\ntime,a,b\n" + "".join(lines) + "2026", encoding="utf-8", newline="")
    whole, bad, tail, _ = read_csv_new(f, cfg, None)
    monkeypatch.setattr(files, "PART", size)
    parts = list(csv_parts(f, cfg, None))
    got, bad2, tail2, _ = read_csv_new(f, cfg, None)
    assert len(parts) > (3 if size < 5000 else 0) and bad == bad2 == 1 and tail == tail2
    assert whole["b"].iloc[50] == 'two\nlines, and a "quote"'
    for c in whole:
        pd.testing.assert_series_equal(whole[c], got[c])
    ends = [p.tail["offset"] for p in parts]  # each part can be the last one that was stored
    k = len(parts) // 2
    rest = list(csv_parts(f, cfg, parts[k].tail))
    assert rest[0].only_new and rest[-1].tail == tail and ends == sorted(ends)
    assert sum(len(p.batch.get("a", ())) for p in [*parts[:k + 1], *rest]) == len(whole["a"])


def test_a_quote_that_never_closes_does_not_lose_lines(tmp_path, monkeypatch):
    from src.chronoscope.pilot import files

    cfg, f = _cfg(tmp_path), tmp_path / "t.csv"
    lines = _lines(0, 100).splitlines(True)
    lines[30] = lines[30].rstrip("\n") + '"\n'  # as in 5"
    _add(f, "time,a,b\n" + "".join(lines), "w")
    whole, *_ = read_csv_new(f, cfg, None)
    monkeypatch.setattr(files, "PART", 200)
    got, *_ = read_csv_new(f, cfg, None)
    assert len(whole["a"]) == len(got["a"]) == 100


def test_a_file_of_mostly_unreadable_times_is_refused_also_in_blocks(tmp_path, monkeypatch):
    from src.chronoscope.pilot import files

    monkeypatch.setattr(files, "PART", 200)
    _add(tmp_path / "t.csv", "time,a,b\n" + _lines(0, 10) + "x,1,2\n" * 200, "w")
    with pytest.raises(PilotError, match="most times are unreadable"):
        list(csv_parts(tmp_path / "t.csv", _cfg(tmp_path), None))


def test_a_long_stretch_of_broken_lines_does_not_stop_a_file(tmp_path, monkeypatch):
    from src.chronoscope.pilot import files

    cfg, f = _cfg(tmp_path), tmp_path / "t.csv"
    _add(f, "time,a,b\n" + _lines(0, 60) + "x,1,2\n" * 100 + _lines(60, 60), "w")
    whole, bad, *_ = read_csv_new(f, cfg, None)
    monkeypatch.setattr(files, "PART", 200)
    got, bad2, *_ = read_csv_new(f, cfg, None)
    assert bad == bad2 == 100 and len(whole["a"]) == len(got["a"]) == 120
