import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot.config import PilotError, load_config, utc
from src.chronoscope.pilot.files import parse_times, read_file, source_files
from src.chronoscope.pilot.store import Store, split_values


def _cfg(tmp_path, text):
    p = tmp_path / "sat.yaml"
    p.write_text(text, encoding="utf-8")
    return load_config(p)


WIDE = "source: {type: csv, path: t.csv, time_column: time}\n"


def test_config_defaults_and_relative_paths(tmp_path):
    c = _cfg(tmp_path, WIDE)
    assert c.name == "sat" and c.wants("anything") and c.path("t.csv") == tmp_path.resolve() / "t.csv"


def test_json_config(tmp_path):
    p = tmp_path / "a.json"
    p.write_text(json.dumps({"name": "X", "source": {"type": "parquet", "path": "x"}}))
    assert load_config(p).name == "X"


@pytest.mark.parametrize("text", [
    "source: {type: ftp}",
    "source: {type: csv, path: x}",
    "source: {type: csv, path: x, time_column: t, tmezone: UTC}",
    "source: {type: csv, path: x, time_column: t, layout: long}",
    "source: {type: influxdb, url: x, measurements: [a], start: 2026-01-01, token: secret}",
    WIDE + "channels: {limits: {a: 3}}",
    WIDE + "channels: {limits: {a: [low, 8.4]}}",
    WIDE + "channels: {include: {a: 1}}",
    "a: [",
    "just text",
])
def test_config_mistakes_are_explained(tmp_path, text):
    with pytest.raises(PilotError):
        _cfg(tmp_path, text)


def test_include_exclude(tmp_path):
    c = _cfg(tmp_path, WIDE + "channels: {include: ['eps_*'], exclude: ['*_raw']}")
    assert [c.wants(x) for x in ("eps_v", "eps_v_raw", "obc_t")] == [True, False, False]


def test_a_single_name_counts_as_a_list(tmp_path):
    c = _cfg(tmp_path, WIDE + "channels: {include: volt*, exclude: volt_raw, status: mode}")
    assert c.include == ["volt*"] and c.exclude == ["volt_raw"] and c.status == ["mode"]
    assert [c.wants(x) for x in ("volt_a", "volt_raw", "temp")] == [True, False, False]


def test_utc():
    assert utc("2026-01-01T12:00:00+02:00") == utc("2026-01-01T10:00:00Z") == pd.Timestamp("2026-01-01 10:00")
    with pytest.raises(PilotError):
        utc("yesterday-ish")


@pytest.mark.parametrize("value,fmt,tz", [
    ("2026-07-01T12:00:00Z", None, "UTC"), ("2026-07-01 12:00", None, "UTC"),
    ("2026-07-01T14:00:00+02:00", None, "UTC"), ("2026-07-01T14:00:00", None, "Europe/Paris"),
    ("2026-07-01T12:00:00Z", None, "Europe/Paris"),
    ("1782907200", "unix_s", "UTC"), ("1782907200000", "unix_ms", "UTC"),
    ("01/07/2026 12:00:00", "%d/%m/%Y %H:%M:%S", "UTC"), ("20260701120000", "%Y%m%d%H%M%S", "UTC"),
])
def test_times(value, fmt, tz):
    assert parse_times(pd.Series([value]), fmt, tz)[0] == pd.Timestamp("2026-07-01 12:00")


def test_bad_times_are_nat_and_bare_numbers_are_refused():
    t = parse_times(pd.Series(["2026-07-01", "garbage", None]))
    assert list(t.isna()) == [False, True, True]
    assert parse_times(pd.Series(["5", "x"]), "unix_s").isna().tolist() == [False, True]
    for s in (pd.Series(["1782907200"]), pd.Series([1782907200])):
        with pytest.raises(PilotError, match="unix_s"):
            parse_times(s)
    with pytest.raises(PilotError, match="time zone"):
        parse_times(pd.Series(["2026-07-01"]), None, "Mars/Base")


def test_wide_csv(tmp_path):
    (tmp_path / "t.csv").write_text("﻿time, volt ,mode,raw\n2026-01-01T00:00:00Z,7.5,SAFE,1\nbad,1,X,1\n"
                                    "2026-01-01T00:05:00Z,,NOMINAL,2\n", encoding="utf-8")
    got, dropped = read_file(tmp_path / "t.csv", _cfg(tmp_path, WIDE + "channels: {exclude: [raw]}"))
    assert dropped == 1 and set(got) == {"volt", "mode"}
    assert len(got["volt"]) == 1 and list(got["mode"]) == ["SAFE", "NOMINAL"]


def test_long_csv_and_na_is_a_word(tmp_path):
    (tmp_path / "t.csv").write_text("t;ch;v\n2026-01-01;a;1\n2026-01-02;b;NA\n2026-01-03;a;2\n")
    c = _cfg(tmp_path, "source: {type: csv, path: t.csv, layout: long, time_column: t, channel_column: ch, "
                       "value_column: v, delimiter: ';'}")
    got, _ = read_file(tmp_path / "t.csv", c)
    assert list(got["a"]) == ["1", "2"] and list(got["b"]) == ["NA"]


def test_parquet_with_time_index(tmp_path):
    idx = pd.date_range("2026-01-01", periods=3, freq="1h", tz="UTC", name="timestamp")
    pd.DataFrame({"x": [1.0, np.nan, 3.0], "on": [True, False, True]}, index=idx).to_parquet(tmp_path / "t.parquet")
    got, _ = read_file(tmp_path / "t.parquet", _cfg(tmp_path, "source: {type: parquet, path: t.parquet}"))
    assert got["x"].index[1] == pd.Timestamp("2026-01-01 02:00") and len(got["on"]) == 3


def test_missing_column_and_unreadable_times_are_explained(tmp_path):
    (tmp_path / "t.csv").write_text("when,a\n2026-01-01,1\n")
    with pytest.raises(PilotError, match="its columns are: when, a"):
        read_file(tmp_path / "t.csv", _cfg(tmp_path, WIDE))
    (tmp_path / "t.csv").write_text("time,a\n31/12/2026,1\n")
    with pytest.raises(PilotError, match="time_format"):
        read_file(tmp_path / "t.csv", _cfg(tmp_path, WIDE))


def test_source_files(tmp_path):
    for n in ("a.csv", "b.csv", "c.txt", "d.doc"):
        (tmp_path / n).write_text("x")
    names = lambda p: [f.name for f in source_files(_cfg(tmp_path, f"source: {{type: csv, path: '{p}', time_column: t}}"))]
    assert names(".") == ["a.csv", "b.csv", "c.txt"]
    assert names("*.csv") == ["a.csv", "b.csv"] and names("a.csv") == ["a.csv"] and names("zz.csv") == []


# -- store ------------------------------------------------------------------ #

T = pd.date_range("2026-01-01", periods=4, freq="1h")


def test_split_values():
    df = split_values(pd.Series(["1", " 2.5", "ON", "inf"], index=T))
    assert df["value"].tolist()[:2] == [1, 2.5] and df["text"].tolist()[2] == "ON" and len(df) == 3
    assert split_values(pd.Series([True, False], index=T[:2]))["text"].tolist() == ["true", "false"]
    assert split_values(pd.Series([True, "x"], index=T[:2], dtype=object))["text"].tolist() == ["true", "x"]


def test_store_round_trip_kinds_and_overwrite(tmp_path):
    s = Store(tmp_path / "s", create=True)
    assert s.append({"a/b:c": pd.Series(["1", "2", "3", "4"], index=T), "m": pd.Series(["ON", "OFF", "ON", "3"], index=T)}) == 8
    assert s.append({"a/b:c": pd.Series(["9"], index=T[:1])}) == 0
    s = Store(tmp_path / "s")
    kind, x = s.load("a/b:c")
    assert kind == "numeric" and x.tolist() == [9, 2, 3, 4]
    kind, w = s.load("m")
    assert kind == "status" and w.tolist() == ["ON", "OFF", "ON", "3"]
    s.meta["status"] = ["a/b:c"]
    assert s.load("a/b:c")[0] == "status" and s.load("a/b:c")[1].tolist()[0] == "9"
    assert s.last_time() == T[-1]


def test_missing_store_and_channel(tmp_path):
    with pytest.raises(PilotError, match="ingest"):
        Store(tmp_path / "no")
    with pytest.raises(PilotError):
        Store(tmp_path / "s", create=True).load("x")
