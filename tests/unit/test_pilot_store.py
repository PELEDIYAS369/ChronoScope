"""The chunked telemetry store (DEC-038): same answers as one file per channel, without rewriting history."""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import store as so
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.ranking import MAX_STATES
from src.chronoscope.pilot.store import Store, figures, split_values

T0 = pd.Timestamp("2026-01-01")


def _random_batch(rng, n):
    """Samples at random minutes (so they overlap earlier ones), mixing numbers, words, gaps and booleans."""
    t = T0 + pd.to_timedelta(rng.integers(0, 400, n), unit="min")
    kind = rng.integers(0, 10, n)
    vals = [round(float(x), 2) if k < 6 else ("SAFE", "NOMINAL", "-0", "0", None)[k - 6] if k < 9 else bool(x > 0)
            for k, x in zip(kind, rng.normal(size=n))]
    return pd.Series(vals, index=t, dtype=object)


def _reference(ref, s):
    """What the store must hold: each batch through split_values, the newest sample of a time winning."""
    for row in split_values(s).itertuples(index=False):
        ref[row.timestamp] = (row.value, row.text)
    ts = sorted(ref)
    return pd.DataFrame({"timestamp": pd.DatetimeIndex(ts, dtype="datetime64[ns]"),
                         "value": [ref[t][0] for t in ts], "text": [ref[t][1] for t in ts]})


def _check_chunks(st, name, files=False):
    cs = st.meta["chunks"][name]
    for a, b in zip(cs, cs[1:]):
        assert a["last"] < b["first"]  # in order, never overlapping
    for c in cs:
        assert c["rows"] <= so.CHUNK_ROWS and c["first"] <= c["last"]
        if files:  # what meta.json says about each file is true
            assert {k: v for k, v in c.items() if k != "file"} == figures(pd.read_parquet(st.root / c["file"]))
    k = 0
    while k < len(cs):  # small chunks side by side are merged once they would make a big one, or are too many
        e = k
        while e < len(cs) and cs[e]["rows"] < so.CHUNK_ROWS // 2:
            e += 1
        if e - k >= 2:
            assert sum(c["rows"] for c in cs[k:e]) < so.CHUNK_ROWS and e - k <= so.MAX_RUN
        k = max(e, k + 1)


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize("tail, max_run", [(12, 40), (3, 4)])  # join any neighbour with room / small ones only
def test_random_appends_match_a_simple_model(tmp_path, monkeypatch, seed, tail, max_run):
    monkeypatch.setattr(so, "CHUNK_ROWS", 12)  # many chunks, merges and splits from a few samples
    monkeypatch.setattr(so, "TAIL_ROWS", tail)
    monkeypatch.setattr(so, "MAX_RUN", max_run)
    rng = np.random.default_rng(seed)
    st, model = Store(tmp_path / "s", create=True), {}
    for i in range(60):
        s = _random_batch(rng, int(rng.integers(1, 15)))
        before = len(model)
        ref = _reference(model, s)
        assert st.append({"x": s}) == len(ref) - before  # new timestamps only
        _check_chunks(st, "x", files=i % 20 == 19)
        if i % 6 == 5 or i == 59:
            got = Store(tmp_path / "s").frame("x")  # as another process sees it
            assert got["timestamp"].tolist() == ref["timestamp"].tolist()
            assert np.array_equal(got["value"].to_numpy(dtype=float), ref["value"].to_numpy(dtype=float),
                                  equal_nan=True)
            assert got["text"].fillna("<NA>").tolist() == pd.Series(ref["text"], dtype=object).fillna("<NA>").tolist()
    assert len(st.meta["chunks"]["x"]) > 10 and st.last_time() == ref["timestamp"].iloc[-1]
    # spans: the figures and the reads agree with the model
    full = st.load("x")[1]
    for a, b in rng.integers(0, 420, (25, 2)):
        lo, hi = T0 + pd.Timedelta(minutes=int(min(a, b))), T0 + pd.Timedelta(minutes=int(max(a, b)))
        part = ref[(ref["timestamp"] >= lo) & (ref["timestamp"] <= hi)]
        sm = st.summary("x", lo, hi)
        assert sm["rows"] == len(part) and sm["numbers"] == int(part["value"].notna().sum())
        if sm["numbers"]:
            assert (sm["min"], sm["max"]) == (part["value"].min(), part["value"].max())
        words = set(full.loc[lo:hi]) if st.kind("x") == "status" else None
        if words is not None and sm["states"] is not None:
            assert set(sm["states"]) == words
        assert st.load("x", lo, hi)[1].equals(full.loc[lo:hi])


def _split_values_before(s):
    """split_values as it was written in pandas, before its NumPy rewrite: the reference."""
    s = s[~pd.isna(s.to_numpy())]
    if s.dtype == bool:
        value, text = np.full(len(s), np.nan), s.map({True: "true", False: "false"}).to_numpy(dtype=object)
    elif pd.api.types.is_numeric_dtype(s.dtype):
        value, text = s.to_numpy(dtype=float), np.full(len(s), None, dtype=object)
    else:
        is_bool = np.array([isinstance(v, (bool, np.bool_)) for v in s], dtype=bool)
        words = s.astype(str).str.strip()
        value = pd.to_numeric(words.mask(is_bool), errors="coerce").to_numpy(dtype=float)
        text = np.where(np.isnan(value), words.where(~is_bool, words.str.lower()).to_numpy(dtype=object), None)
    df = pd.DataFrame({"timestamp": pd.DatetimeIndex(s.index).as_unit("ns"), "value": value,
                       "text": pd.array(text, dtype=so.TEXT)})
    df = df[~np.isinf(df["value"]) & ~(df["value"].isna() & df["text"].fillna("").eq("")) & df["timestamp"].notna()]
    return df.sort_values("timestamp", kind="stable").drop_duplicates("timestamp", keep="last")


@pytest.mark.parametrize("seed", range(8))
def test_split_values_gives_what_it_gave_before(seed):
    rng = np.random.default_rng(seed)
    n = int(rng.integers(0, 60))
    t = T0 + pd.to_timedelta(rng.integers(0, 40, n), unit="min")  # unsorted, with repeated times
    t = pd.DatetimeIndex([pd.NaT if x < 0.05 else v for x, v in zip(rng.random(n), t)])
    pick = rng.integers(0, 12, n)
    mixed = [(1.5, -0.0, np.nan, np.inf, "SAFE", " safe ", "", "  ", None, True, "12.5", "-inf")[k] for k in pick]
    numbers = rng.normal(size=n)
    numbers[rng.random(n) < 0.2] = np.nan
    numbers[rng.random(n) < 0.1] = -np.inf
    for s in (pd.Series(mixed, index=t, dtype=object), pd.Series(numbers, index=t),
              pd.Series(rng.random(n) < 0.5, index=t), pd.Series(pd.array(rng.integers(-5, 5, n), dtype="Int64"), index=t)
              .mask(rng.random(n) < 0.2)):
        got, want = split_values(s), _split_values_before(s)
        pd.testing.assert_frame_equal(got.reset_index(drop=True), want.reset_index(drop=True))


def test_the_kind_is_decided_on_all_samples(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "CHUNK_ROWS", 5)
    st = Store(tmp_path / "s", create=True)
    idx = pd.date_range(T0, periods=300, freq="min")
    st.append({"v": pd.Series(np.arange(300.0), index=idx)})
    assert st.kind("v") == "numeric"
    st.append({"v": pd.Series(["SAFE"] * 2, index=idx[:2])})  # 298 of 300 are numbers: still 99% or more
    assert st.kind("v") == "numeric" and len(st.load("v")[1]) == 298
    st.append({"v": pd.Series(["SAFE"] * 2, index=idx[2:4])})  # 296 of 300: now a status channel
    assert st.kind("v") == "status" and st.load("v")[1].iloc[:5].tolist() == ["SAFE"] * 4 + ["4"]
    st.meta["numeric"] = ["v"]
    assert st.load("v")[0] == "numeric" and len(st.load("v")[1]) == 296


def _files(st, name="v"):
    return [c["file"] for c in st.meta["chunks"][name]]


def test_new_samples_start_a_small_chunk_instead_of_rewriting_a_big_one(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "CHUNK_ROWS", 100)
    monkeypatch.setattr(so, "TAIL_ROWS", 10)
    st = Store(tmp_path / "s", create=True)
    idx = pd.date_range(T0, periods=200, freq="min")
    st.append({"v": pd.Series(np.arange(60.0), index=idx[:60])})
    big = _files(st)
    st.append({"v": pd.Series([60.0], index=idx[60:61])})
    assert _files(st)[:1] == big and len(_files(st)) == 2  # the 60-row chunk is left alone
    for k in range(61, 70):  # one sample a round: only the small last chunk is rewritten
        last = _files(st)[-1]
        st.append({"v": pd.Series([float(k)], index=idx[k:k + 1])})
        assert _files(st)[:1] == big and _files(st)[-1] != last and len(_files(st)) == 2
    assert st.meta["chunks"]["v"][-1]["rows"] == 10
    st.append({"v": pd.Series([70.0], index=idx[70:71])})
    assert len(_files(st)) == 3 and st.meta["chunks"]["v"][-1]["rows"] == 1  # full enough: the next one starts


def test_small_chunks_are_merged_so_a_live_channel_keeps_few_files(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "CHUNK_ROWS", 100)
    monkeypatch.setattr(so, "TAIL_ROWS", 10)
    st = Store(tmp_path / "s", create=True)
    idx = pd.date_range(T0, periods=3000, freq="min")
    st.append({"v": pd.Series(np.arange(40.0), index=idx[:40])})
    for k in range(40, 3000, 3):  # three samples a round, for 987 rounds
        st.append({"v": pd.Series(np.arange(k, min(k + 3, 3000), dtype=float), index=idx[k:k + 3])})
        _check_chunks(st, "v")
    cs = st.meta["chunks"]["v"]
    assert len(cs) <= 3000 // 50 + 100 // 10 + 1  # big chunks of at least 50 rows, then a few small ones
    assert sum(c["rows"] for c in cs) == 3000 and st.load("v")[1].tolist() == list(np.arange(3000.0))
    _check_chunks(st, "v", files=True)


def test_a_live_round_rewrites_only_the_last_chunk(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "CHUNK_ROWS", 100)
    st = Store(tmp_path / "s", create=True)
    idx = pd.date_range(T0, periods=1000, freq="min")
    st.append({"v": pd.Series(np.sin(np.arange(1000.0)), index=idx)})
    before = [c["file"] for c in st.meta["chunks"]["v"]]
    assert len(before) == 10
    st.append({"v": pd.Series([1.0, 2.0], index=idx[-1] + pd.to_timedelta([1, 2], unit="min"))})
    after = [c["file"] for c in st.meta["chunks"]["v"]]
    assert after[:-1] == before and len(after) == 11  # the last chunk was full: a new one started, nothing rewritten
    st.append({"v": pd.Series([3.0], index=[idx[-1] + pd.Timedelta(minutes=3)])})
    again = [c["file"] for c in st.meta["chunks"]["v"]]
    assert again[:-1] == before and again[-1] != after[-1]  # only the small last chunk was rewritten
    st.append({"v": pd.Series([4.0], index=[idx[-1] - pd.Timedelta(minutes=500)])})  # a late sample, mid-history
    late = [c["file"] for c in st.meta["chunks"]["v"]]
    assert len(set(late) - set(again)) == 1 and set(again) - set(late) == {before[4]}
    assert st.load("v")[1].iloc[-3:].tolist() == [1.0, 2.0, 3.0] and st.load("v")[1].iloc[499] == 4.0


def test_replaced_files_go_one_write_later_and_a_reader_keeps_reading(tmp_path, monkeypatch):
    monkeypatch.setattr(so, "CHUNK_ROWS", 10)
    st = Store(tmp_path / "s", create=True)
    idx = pd.date_range(T0, periods=25, freq="min")
    st.append({"v": pd.Series(np.arange(25.0), index=idx)})
    reader = Store(tmp_path / "s")  # loads meta.json now
    old = st.meta["chunks"]["v"][-1]["file"]
    st.append({"v": pd.Series([99.0], index=[idx[-1]])})  # replaces the last chunk
    assert (st.root / old).exists() and st.meta["trash"] == [old]
    assert reader.load("v")[1].iloc[-1] == 24.0  # the old file is still there for it
    st.append({"v": pd.Series([100.0], index=[idx[-1] + pd.Timedelta(minutes=1)])})
    assert not (st.root / old).exists()
    assert reader.load("v")[1].iloc[-2:].tolist() == [99.0, 100.0]  # it noticed and read meta.json again


def test_the_next_writer_deletes_files_a_cut_off_write_left(tmp_path):
    st = Store(tmp_path / "s", create=True)
    st.append({"v": pd.Series([1.0, 2.0], index=[T0, T0 + pd.Timedelta(minutes=1)])})
    cid = st.meta["channels"]["v"]
    stray, half = st.root / cid / "999999.parquet", st.root / cid / "000007.tmp"
    stray.write_bytes(b"x")
    half.write_bytes(b"x")
    with Store(tmp_path / "s").writer() as w:
        assert not stray.exists() and not half.exists()
        assert w.load("v")[1].tolist() == [1.0, 2.0]


def _old_store(root, channels):
    """A store as written before chunks: one Parquet file per channel."""
    root.mkdir()
    meta = {"name": "Old", "channels": {}, "files": {}, "units": {"a": "V"}, "status": [], "numeric": [],
            "limits": {}, "known_events": []}
    for i, (name, s) in enumerate(channels.items(), 1):
        meta["channels"][name] = f"c{i:05d}.parquet"
        split_values(s).astype({"text": "string"}).to_parquet(root / f"c{i:05d}.parquet", index=False)
    (root / "meta.json").write_text(json.dumps(meta))
    return meta


def test_a_store_from_before_chunks_reads_the_same_and_upgrades_when_written(tmp_path):
    idx = pd.date_range(T0, periods=50, freq="min")
    a, mode = pd.Series(np.arange(50.0), index=idx), pd.Series(["ON", "OFF"] * 25, index=idx)
    _old_store(tmp_path / "old", {"a": a, "mode": mode})
    text = (tmp_path / "old" / "meta.json").read_text()
    st = Store(tmp_path / "old")
    assert st.channels == ["a", "mode"] and st.load("a")[1].equals(a.rename("a"))
    assert st.load("mode")[0] == "status" and st.load("mode")[1].tolist() == mode.tolist()
    assert st.last_time() == idx[-1] and st.summary("a")["max"] == 49.0
    assert (tmp_path / "old" / "meta.json").read_text() == text  # reading changes nothing
    st.append({"a": pd.Series([50.0], index=[idx[-1] + pd.Timedelta(minutes=1)])})
    meta = json.loads((tmp_path / "old" / "meta.json").read_text())
    assert meta["format"] == 2 and meta["channels"] == {"a": "c00001", "mode": "c00002"}
    assert meta["chunks"]["mode"][0]["file"] == "c00002.parquet"  # untouched channels keep their file
    assert Store(tmp_path / "old").load("a")[1].tolist() == list(np.arange(51.0))
    st.append({})
    assert not (tmp_path / "old" / "c00001.parquet").exists()  # merged into a chunk, then deleted


def test_a_store_from_a_newer_version_is_refused(tmp_path):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "meta.json").write_text(json.dumps({"format": 3, "channels": {}}))
    with pytest.raises(PilotError, match="newer ChronoScope"):
        Store(tmp_path / "s")


def test_figures_keep_few_words_only():
    many = split_values(pd.Series([f"S{i}" for i in range(so.STATE_CAP + 1)],
                                  index=pd.date_range(T0, periods=so.STATE_CAP + 1, freq="min")))
    assert figures(many)["states"] is None and figures(many.iloc[:3])["states"] == ["S0", "S1", "S2"]
    zeros = split_values(pd.Series([0.0, -0.0, 1.5], index=pd.date_range(T0, periods=3, freq="min")))
    assert figures(zeros)["states"] == ["-0", "0", "1.5"]
    assert so.STATE_CAP == MAX_STATES  # alerts use the figures where the ranking uses MAX_STATES


# -- what live mode reads ------------------------------------------------------- #


def _alerts_as_before(st, since, days):
    """watch.alerts as written before chunks: every sample read, the baseline cut out of them."""
    from src.chronoscope.pilot import watch as w

    out = []
    for c in st.channels:
        kind, s = st.load(c)
        new, past = s[s.index > since], s[since - days * pd.Timedelta(days=1):since]
        if new.empty:
            continue
        if kind == "numeric":
            if c in st.meta["limits"]:
                low, high = (float(x) if x is not None else None for x in st.meta["limits"][c])
                why = "your limits"
            elif len(past) >= w.MIN_PAST:
                pad = w.MARGIN * float(past.max() - past.min())
                low, high = float(past.min()) - pad, float(past.max()) + pad
                why = f"its range over the last {days:g} days"
            else:
                continue
            outside = pd.Series(False, index=new.index)
            if low is not None:
                outside |= new < low
            if high is not None:
                outside |= new > high
            bad = new[outside]
            what = f"{bad.iloc[0]:.4g} is outside {why} ({w._span(low, high)})" if len(bad) else ""
        else:
            known = set(past)
            bad = new[~new.isin(known)] if len(past) >= w.MIN_PAST and len(known) <= MAX_STATES else new[:0]
            what = f"new state {bad.iloc[0]!r}" if len(bad) else ""
        if len(bad):
            out.append(f"{w.PREFIX} {bad.index[0]:%Y-%m-%d %H:%M:%S} UTC {c}: {what}")
    return out


def test_alerts_from_the_figures_match_alerts_from_every_sample(tmp_path, monkeypatch):
    from src.chronoscope.pilot import watch as w

    monkeypatch.setattr(so, "CHUNK_ROWS", 40)
    rng = np.random.default_rng(7)
    idx = pd.date_range(T0, periods=3000, freq="5min")
    st = Store(tmp_path / "s", create=True)
    st.meta["limits"] = {"lim": [-2.5, None]}
    walk = np.cumsum(rng.normal(size=len(idx)))
    st.append({"drift": pd.Series(walk.round(2), index=idx),
               "lim": pd.Series(rng.normal(size=len(idx)).round(2), index=idx),
               "mode": pd.Series(rng.choice(["NOMINAL", "SAFE", "IDLE"], len(idx), p=[0.9, 0.08, 0.02]), index=idx),
               "counter": pd.Series([f"N{i}" for i in range(len(idx))], index=idx),  # more words than MAX_STATES
               "sparse": pd.Series(rng.normal(size=60), index=idx[::50])})
    st.append({"mode": pd.Series(["REBOOT"], index=[idx[2500]])})
    for since in idx[[150, 900, 1999, 2400, 2499, 2990]]:
        for days in (0.5, 3, 365):
            assert w.alerts(st, since, days) == _alerts_as_before(st, since, days)
    assert any("new state 'REBOOT'" in a for a in w.alerts(st, idx[2400], 3))


def test_late_data_counts_are_checked_only_when_they_can_change(sat_with_report, monkeypatch):
    from src.chronoscope.pilot import watch as w

    cfg, st, out, csv = sat_with_report
    calls = []
    real = w._window_counts
    monkeypatch.setattr(w, "_window_counts", lambda *a: calls.append(a) or real(*a))
    later = pd.DataFrame({"time": pd.date_range("2026-01-21 06:00", periods=3, freq="5min"), "c0": [1.0, 2.0, 3.0]})
    later.to_csv(csv.parent / "later.csv", index=False)
    w.cycle(cfg, st, out, log=lambda *_: None)
    assert calls == []  # everything new is after the reported window
    pd.DataFrame({"time": ["2026-01-20 12:07:00"], "c0": [9.0]}).to_csv(csv.parent / "late.csv", index=False)
    log = []
    w.cycle(cfg, st, out, log=log.append)
    assert len(calls) == 2 and any("updated with data that arrived late" in x for x in log)  # compared, then kept


@pytest.fixture
def sat_with_report(tmp_path):
    from src.chronoscope.pilot import watch as w
    from src.chronoscope.pilot.config import load_config
    from tests.unit.test_pilot_cli import AT, _csv

    (tmp_path / "data").mkdir()
    csv = tmp_path / "data" / "t.csv"
    _csv(csv, upto=AT + pd.Timedelta("2h"))
    (tmp_path / "sat.yaml").write_text("name: S\nsource: {type: csv, path: 'data/*.csv', time_column: time}\n")
    cfg, st = load_config(tmp_path / "sat.yaml"), Store(tmp_path / "s", create=True)
    w.mark(st, AT)
    w.cycle(cfg, st, tmp_path / "out", log=lambda *_: None)
    assert (tmp_path / "out" / "anomaly_20260120T120000.html").exists()
    return cfg, st, tmp_path / "out", csv


def test_incident_inputs_list_every_chunk(tmp_path, monkeypatch):
    from src.chronoscope.pilot.incident import input_fingerprints

    monkeypatch.setattr(so, "CHUNK_ROWS", 10)
    st = Store(tmp_path / "s", create=True)
    st.append({"v": pd.Series(np.arange(25.0), index=pd.date_range(T0, periods=25, freq="min"))})
    got = input_fingerprints(st)["channels"]["v"]
    assert got["rows"] == 25 and len(got["chunks"]) == 3 and len(got["sha256"]) == 64
    assert (got["first"], got["last"]) == ("2026-01-01T00:00:00", "2026-01-01T00:24:00")
