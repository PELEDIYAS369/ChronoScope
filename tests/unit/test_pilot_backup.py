"""'pilot backup' takes a whole store while live mode writes it; 'pilot restore' brings it back, or refuses."""

import json
import threading
import zipfile

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.cli import main
from src.chronoscope.pilot import backup as b
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store

T0 = pd.Timestamp("2026-02-01")


def _batch(k, n=50, channels=3):
    idx = pd.date_range(T0 + pd.Timedelta(minutes=k * n), periods=n, freq="1min")
    return {f"ch{c}": pd.Series(np.arange(n) + 1000.0 * k + c, index=idx) for c in range(channels)}


@pytest.fixture
def store(tmp_path):
    st = Store(tmp_path / "sat", create=True)
    st.append(_batch(0))
    st.append(_batch(1))
    w.mark(st, "2026-02-01T00:30:00Z")
    (st.root / "reports").mkdir()
    (st.root / "reports" / "anomaly_x.html").write_text("<p>report</p>", encoding="utf-8")
    (st.root / "watch.json").write_text("{}")
    return st


def _same(a: Store, c: Store):
    assert a.channels == c.channels
    for name in a.channels:
        pd.testing.assert_frame_equal(a.frame(name), c.frame(name))


def _rewrite(path, change):
    """The same zip with its files (name -> bytes) changed."""
    with zipfile.ZipFile(path) as z:
        files = {n: z.read(n) for n in z.namelist()}
    change(files)
    with zipfile.ZipFile(path, "w") as z:
        for n, data in files.items():
            z.writestr(n, data)


def test_a_store_comes_back_with_its_samples_marks_and_reports(store, tmp_path, capsys):
    assert main(["pilot", "backup", "--store", str(store.root), "--out", str(tmp_path / "b")]) == 0
    [zip_path] = (tmp_path / "b").iterdir()
    assert main(["pilot", "restore", str(zip_path), "--store", str(tmp_path / "new")]) == 0
    assert "3 channels" in capsys.readouterr().out
    back = Store(tmp_path / "new")
    _same(store, back)
    assert w.marked(back) == w.marked(store)
    assert (back.root / "reports" / "anomaly_x.html").read_text(encoding="utf-8") == "<p>report</p>"
    assert not (back.root / "watch.json").exists()  # it told of the old watch
    with back.writer():
        back.append(_batch(2))  # and it can be written on
    assert len(back.frame("ch0")) == 150


def test_a_backup_during_live_writing_is_one_consistent_state(store, tmp_path):
    stop, failed = threading.Event(), []

    def write():
        k = 2
        try:
            while not stop.is_set():
                store.append(_batch(k))
                k += 1
        except Exception as e:  # noqa: BLE001
            failed.append(e)

    t = threading.Thread(target=write)
    t.start()
    try:
        made = [b.backup(tmp_path / "sat", tmp_path / "b")["path"] for _ in range(5)]
    finally:
        stop.set()
        t.join()
    assert not failed
    for n, p in enumerate(made):
        b.restore(p, tmp_path / f"r{n}")
        back = Store(tmp_path / f"r{n}")
        frames = [back.frame(c) for c in back.channels]
        assert len({len(f) for f in frames}) == 1 and len(frames[0]) % 50 == 0  # whole rounds, all channels
        whole = store.frame("ch0")
        pd.testing.assert_frame_equal(frames[0], whole.iloc[:len(frames[0])])


def test_a_chunk_replaced_while_copying_is_fetched_from_the_next_meta(store, tmp_path, monkeypatch):
    real, done = b._add, []

    def add(z, path, name, files):
        if not done:  # two rounds pass just as the copying starts: the listed chunks are gone
            done.append(1)
            store.append(_batch(2))
            store.append(_batch(3))
        return real(z, path, name, files)

    monkeypatch.setattr(b, "_add", add)
    got = b.backup(store.root, tmp_path / "b")
    b.restore(got["path"], tmp_path / "new")
    _same(store, Store(tmp_path / "new"))


def test_keep_deletes_only_this_stores_older_backups(store, tmp_path):
    other = Store(tmp_path / "elsewhere" / "sat", create=True)  # another satellite, same folder name
    other.append(_batch(0))
    out = tmp_path / "b"
    theirs = b.backup(other.root, out)["path"]
    (out / "notes.zip").write_bytes(b"mine")
    made = [b.backup(store.root, out, keep=2)["path"] for _ in range(4)]
    assert {p.name for p in out.iterdir()} == {theirs.name, "notes.zip", made[2].name, made[3].name}


def test_a_failed_backup_leaves_the_older_ones_and_no_half_file(store, tmp_path, monkeypatch):
    out = tmp_path / "b"
    first = b.backup(store.root, out)["path"]
    monkeypatch.setattr(b, "_check", lambda *a: (_ for _ in ()).throw(PilotError("damaged")))
    with pytest.raises(PilotError):
        b.backup(store.root, out, keep=1)
    assert list(out.iterdir()) == [first]


def test_no_room_or_a_folder_inside_the_store_is_refused(store, tmp_path, monkeypatch):
    with pytest.raises(PilotError, match="inside the store"):
        b.backup(store.root, store.root / "backups")
    monkeypatch.setattr(b.shutil, "disk_usage", lambda p: type("U", (), {"free": 1000})())
    with pytest.raises(PilotError, match="not enough room"):
        b.backup(store.root, tmp_path / "b")


@pytest.mark.parametrize("harm, says", [
    (lambda f: f.update({"anomalies.jsonl": b"{}\n"}), "not what was backed up"),
    (lambda f: f.pop(next(n for n in f if n.endswith(".parquet"))), "missing"),
    (lambda f: f.pop("backup.json"), "not a ChronoScope backup"),
])
def test_a_damaged_backup_is_refused_and_leaves_nothing(store, tmp_path, harm, says):
    p = b.backup(store.root, tmp_path / "b")["path"]
    _rewrite(p, harm)
    with pytest.raises(PilotError, match=says):
        b.restore(p, tmp_path / "r" / "new")
    assert list((tmp_path / "r").iterdir()) == []


@pytest.mark.parametrize("name", ["../evil", "/evil", "a/../../evil", "C:evil", "..\\evil"])
def test_a_backup_cannot_write_outside_the_store(store, tmp_path, name):
    p = b.backup(store.root, tmp_path / "b")["path"]

    def add(files):
        note = json.loads(files["backup.json"])
        note["files"][name] = {"sha256": "0" * 64, "bytes": 0}
        files["backup.json"] = json.dumps(note).encode()

    _rewrite(p, add)
    with pytest.raises(PilotError, match="outside the store"):
        b.restore(p, tmp_path / "new")


def test_restore_never_overwrites(store, tmp_path):
    p = b.backup(store.root, tmp_path / "b")["path"]
    with pytest.raises(PilotError, match="not empty"):
        b.restore(p, store.root)
    (tmp_path / "empty").mkdir()
    assert b.restore(p, tmp_path / "empty")["channels"] == 3


def test_a_store_from_before_chunks_can_be_backed_up(tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    pd.DataFrame({"timestamp": pd.date_range(T0, periods=5, freq="1min"), "value": np.arange(5.0),
                  "text": [None] * 5}).to_parquet(root / "c00001.parquet", index=False)
    (root / "meta.json").write_text(json.dumps({"format": 1, "name": "old", "channels": {"a": "c00001.parquet"},
                                                "files": {}, "units": {}, "status": [], "numeric": [], "limits": {},
                                                "known_events": []}))
    b.restore(b.backup(root, tmp_path / "b")["path"], tmp_path / "new")
    assert len(Store(tmp_path / "new").frame("a")) == 5


def test_live_mode_goes_on_from_a_restored_store(tmp_path):
    (tmp_path / "in").mkdir()

    def day(k):
        idx = pd.date_range(T0 + pd.Timedelta(days=k), periods=288, freq="5min")
        pd.DataFrame({"a": np.arange(288.0)}, index=idx).to_csv(tmp_path / "in" / f"{k}.csv", index_label="time")

    (tmp_path / "sat.yaml").write_text("name: S\nsource: {type: csv, path: in, time_column: time}\n")
    cfg, quiet = load_config(tmp_path / "sat.yaml"), lambda m: None
    day(0)
    st = Store(tmp_path / "s", create=True)
    w.cycle(cfg, st, tmp_path / "out", log=quiet)
    p = b.backup(st.root, tmp_path / "b")["path"]
    day(1)  # arrives after the backup, before the disk fails
    b.restore(p, tmp_path / "new")
    back = Store(tmp_path / "new")
    assert w.cycle(cfg, back, tmp_path / "out", log=quiet)["new"] == 288  # only the new day
    assert len(back.frame("a")) == 576
