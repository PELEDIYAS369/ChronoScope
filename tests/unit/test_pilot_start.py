"""pilot start: a team's file, however it is written, to a first test on its own past problems, with nothing guessed in silence."""

import gzip

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import blind, dates, demo, start as st
from src.chronoscope.pilot.cli import main as pilot
from src.chronoscope.pilot.config import PilotError, load_config, utc
from src.chronoscope.pilot.store import Store

T = pd.date_range("2026-01-01", periods=144 * 30, freq="10min")
FAULT = pd.Timestamp("2026-01-25 14:00")


def _table(times, **more):
    rng = np.random.default_rng(1)
    df = pd.DataFrame({"time": times} | {f"v{k}": np.round(rng.normal(size=len(T)) + 7, 3) for k in range(5)})
    df.loc[(T >= FAULT) & (T <= FAULT + pd.Timedelta("1h")), "v2"] += 30
    return df.assign(**more)


def _look(tmp_path, text, name="hk.csv", **options):
    p = tmp_path / name
    p.write_bytes(text if isinstance(text, bytes) else text.encode())
    return st.look(p, **options)


def _start(path, *more):
    return pilot(["start", str(path), "--out", str(path.parent / "out"), *map(str, more)])


# ------------------------------------------------------------------ the whole way


@pytest.mark.parametrize("fmt, problem", [("%Y-%m-%dT%H:%M:%SZ", "2026-01-25 14:00"), ("%d/%m/%Y %H:%M", "25/01/2026 14:00"),
                                          ("%m/%d/%Y %I:%M:%S %p", "1/25/2026 2:00 PM"), ("%Y-%jT%H:%M:%S.%fZ", "2026-01-25T15:00:00+01:00"),
                                          ("%d.%m.%y %H:%M", "25.01.26 14:00")])
def test_from_a_file_to_a_score(tmp_path, capsys, fmt, problem):
    _table(T.strftime(fmt)).to_csv(tmp_path / "hk.csv", index=False)
    (tmp_path / "p.csv").write_text(f"start\n{problem}\n", encoding="utf-8")
    assert _start(tmp_path / "hk.csv", "--problems", tmp_path / "p.csv") == 0
    said = capsys.readouterr().out
    assert "01 January 2026, 00:00:00 UTC" in said and "Do not look at them yet" in said
    out = tmp_path / "out"
    assert Store(out / "store").load("v2")[1].idxmax() in pd.date_range(FAULT, periods=7, freq="10min")
    assert (out / "test" / "channels.csv").read_text(encoding="utf-8-sig").split() == ["channel", "v0", "v1", "v2", "v3", "v4"]
    form = out / "test" / "form.csv"
    form.write_text(form.read_text(encoding="utf-8-sig").rstrip() + "v2\n", encoding="utf-8")
    assert pilot(["score", "--answers", str(out / "test" / "answers.json")]) == 0
    assert "ChronoScope  1 of 1" in capsys.readouterr().out


def test_the_example_needs_nothing_but_the_program(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert pilot(["start", "--example"]) == 0
    assert "write radio_temp; batt_voltage" in capsys.readouterr().out
    assert blind.read_answers("example_chronoscope/test/answers.json")["answers"][0]["ranking"][:3] == ["mode", "batt_voltage", "radio_temp"]


def test_the_installed_example_is_the_one_in_the_repository():
    for name in ("demosat.csv", "demosat.yaml"):
        assert (demo.EXAMPLE / name).read_bytes() == (demo.EXAMPLE.parents[3] / "examples" / "pilot" / name).read_bytes()


def test_a_second_run_uses_the_mapping_file_as_it_was_changed(tmp_path, capsys):
    p = tmp_path / "hk.csv"
    _table(T, mode=np.arange(len(T)) // 100 % 3).to_csv(p, index=False)
    assert _start(p) == 0
    assert "pilot start" in capsys.readouterr().out
    mapping = tmp_path / "out" / "mapping.yaml"
    mapping.write_text(mapping.read_text(encoding="utf-8") + '  status: ["mode"]\n', encoding="utf-8")
    assert _start(p) == 0 and Store(tmp_path / "out" / "store").kind("mode") == "status"
    assert _start(p, "--timezone", "Europe/Paris") == 1
    assert "start over" in capsys.readouterr().err


def test_problems_outside_the_data_stop_before_the_one_fair_run(tmp_path, capsys):
    p = tmp_path / "hk.csv"
    _table(T).to_csv(p, index=False)
    (tmp_path / "p.csv").write_text("start\n2026-01-25 14:00\n2025-01-25 14:00\n", encoding="utf-8")
    assert _start(p, "--problems", tmp_path / "p.csv") == 1
    assert "1 of the 2" in (err := capsys.readouterr().err) and "2 (25 January 2025, 14:00 UTC)" in err
    assert not (tmp_path / "out" / "test").exists()


def test_the_zone_counts_for_the_data_and_the_problems(tmp_path):
    p = tmp_path / "hk.csv"
    _table(T).to_csv(p, index=False)
    (tmp_path / "p.csv").write_text("start\n2026-01-25 14:00\n", encoding="utf-8")
    assert _start(p, "--problems", tmp_path / "p.csv", "--timezone", "Asia/Kolkata") == 0
    assert blind.read_answers(tmp_path / "out/test/answers.json")["answers"][0]["start"] == "2026-01-25T08:30:00Z"
    assert Store(tmp_path / "out/store").last_time() == T[-1] - pd.Timedelta("5h30min")
    assert _start(p, "--timezone", "Asia/Kolkata") == 0  # the same command again


def test_too_little_history_is_said_before_the_test(tmp_path, capsys):
    p = tmp_path / "hk.csv"
    _table(T).head(300).to_csv(p, index=False)
    (tmp_path / "p.csv").write_text("start\n2026-01-02 14:00\n", encoding="utf-8")
    assert _start(p, "--problems", tmp_path / "p.csv") == 1
    assert "NOT ENOUGH HISTORY" in capsys.readouterr().out and not (tmp_path / "out/test").exists()


# ------------------------------------------------------------------ what a file looks like


def test_excel_in_a_country_with_decimal_commas(tmp_path):
    text = "Export 1\nZeit;Temp [°C];n\n" + "".join(f"{d:02d}.01.2026 10:00;1.00{d % 10},5;-\n" for d in range(1, 29))
    f = _look(tmp_path, text.encode("cp1252"))
    assert {k: f.source[k] for k in ("delimiter", "skip_rows", "encoding", "decimal", "time_format")} == {
        "delimiter": ";", "skip_rows": 1, "encoding": "cp1252", "decimal": ",", "time_format": "%d.%m.%Y %H:%M"}
    assert f.units == {"Temp [°C]": "°C"}
    (tmp_path / "m.yaml").write_text(st._yaml("x", f), encoding="utf-8")
    from src.chronoscope.pilot.files import read_file
    got, bad = read_file(tmp_path / "hk.csv", load_config(tmp_path / "m.yaml"))
    assert bad == 0 and got["Temp [°C]"].iloc[0] == "1001.5" and got["Temp [°C]"].index[1] == pd.Timestamp("2026-01-02 10:00")


def test_one_row_per_sample_in_a_packed_folder(tmp_path):
    long = _table(T).melt("time", var_name="Parameter Name", value_name="Value").sort_values("time")
    long["time"] = long["time"].astype("datetime64[s]").astype("int64")
    d = tmp_path / "days"
    d.mkdir()
    for i, part in enumerate(np.array_split(np.arange(len(long)), 2)):
        with gzip.open(d / f"{i}.csv.gz", "wt", newline="") as fh:
            long.iloc[part].to_csv(fh, index=False)
    (d / "readme.md").write_text("x")
    f = st.look(d / "0.csv.gz")
    assert (f.source["layout"], f.source["channel_column"], f.source["value_column"], f.source["time_format"]) == ("long", "Parameter Name", "Value", "unix_s")


def test_parquet_with_the_time_as_index(tmp_path):
    df = _table(T).set_index("time")
    df.index.name = None
    df.to_parquet(tmp_path / "hk.parquet")
    assert _start(tmp_path / "hk.parquet") == 0
    assert Store(tmp_path / "out/store").last_time() == T[-1]


def test_words_for_no_value_and_a_counter_that_is_no_time(tmp_path):
    rows = "".join(f"{1767225600 + 60 * i},{1700000000 - i},{'N/A' if i % 9 == 0 else i / 7:},{'NONE' if i % 2 else 'SUN'}\n" for i in range(200))
    f = _look(tmp_path, "counter time,left,volt,state\n" + rows)
    assert f.source["time_column"] == "counter time" and "N/A" in f.source["missing"] and "NONE" not in f.source["missing"]


@pytest.mark.parametrize("text, says", [
    ("time,a\n" + "".join(f"0{1 + i % 9}/0{1 + i % 7}/2026 10:00,{i}\n" for i in range(50)), "two ways.*--time-format"),
    ("Date,Clock,a\n" + "".join(f"2026-01-{i:02d},10:00:00,{i}\n" for i in range(1, 29)), "together in one column"),
    ("Day,Time,a\n" + "".join(f"{i},10:{i}:00,{i}\n" for i in range(10, 29)), "only the time of day"),
    ("".join(f"2026-01-{i:02d} 10:00,{i}\n" for i in range(1, 29)), "no line with column names"),
    ("a,b\n" + "1,2\n" * 9, "cannot find a column with dates"),
    ("just text\n" * 9, "cannot see the columns"),
    ("time,parm,x\n" + "".join(f"2026-01-01 10:{i // 4:02d},p{i % 4},{i}\n" for i in range(100)), "--channel-column"),
])
def test_what_is_not_clear_is_asked_not_guessed(tmp_path, text, says):
    with pytest.raises(PilotError, match=says):
        _look(tmp_path, text)


@pytest.mark.parametrize("head, row, column, skip", [
    ("# station: X\n# made, by\ntime,a\n", "2026-01-{:02d} 10:00,1\n", "time", 2), ("# info\n#time,a\n", "2026-01-{:02d} 10:00,1\n", "#time", 1),
    ("t,a\nUTC,V\n", "{} Jan 2026 10:00:00.000,1\n", "t", 0), ('when,a\n', '"Jan {:02d}, 2026 10:00",1\n', "when", 0),
    ("a,rx_time,time\n", "1,2026-01-{0:02d}T10:00:09Z,2026-01-{0:02d}T10:00:00Z\n", "time", 0)])
def test_header_lines_and_month_names(tmp_path, head, row, column, skip):
    f = _look(tmp_path, head + "".join(row.format(d) for d in range(1, 29)))
    assert (f.source["time_column"], f.source.get("skip_rows", 0)) == (column, skip)
    assert f.exclude == (["rx_time"] if "rx_time" in head else [])
    assert "is read as 01 January 2026, 10:00:00 UTC" in " ".join(f.said)


@pytest.mark.parametrize("name, says", [("hk.xlsx", "cannot read"), ("hk.bin", "PILOT_QUICKSTART")])
def test_files_that_are_not_tables(tmp_path, name, says):
    with pytest.raises(PilotError, match=says):
        _look(tmp_path, "x", name)


def test_options_settle_what_is_open(tmp_path):
    text = "time,parm,x\n" + "".join(f"0{1 + i % 9}/0{1 + i % 7}/2026 10:00,p{i % 4},{i}\n" for i in range(50))
    f = _look(tmp_path, text, time_format="%m/%d/%Y %H:%M", channel_column="parm", value_column="x")
    assert f.source["layout"] == "long" and f.source["time_format"] == "%m/%d/%Y %H:%M"


# ------------------------------------------------------------------ a machine's own clock


def _clock(tmp_path, **more):
    df = _table((T - T[0]) // pd.Timedelta("1s") + 500, **more).rename(columns={"time": "OBT"})
    df.to_csv(tmp_path / "hk.csv")  # with pandas' row numbers in front, as many exports have
    return tmp_path / "hk.csv"


def test_a_clock_that_only_counts_is_named_and_can_be_used(tmp_path, capsys):
    p = _clock(tmp_path)
    assert _start(p) == 1
    assert '--time-column "OBT" --time-format unix_s --epoch' in capsys.readouterr().err
    zero = T[0] - pd.Timedelta("500s")
    a = int((FAULT - zero).total_seconds())
    (tmp_path / "p.csv").write_text(f"start,end\n{a},{a + 3600}\n", encoding="utf-8")
    assert _start(p, "--problems", tmp_path / "p.csv") == 1
    assert '--time-column "OBT" --time-format unix_s' in capsys.readouterr().err  # the telemetry's clock settles the list's too
    assert not (tmp_path / "out").exists()
    options = "--time-column", "OBT", "--epoch", f"{zero.isoformat()}Z", "--problems", tmp_path / "p.csv"
    assert _start(p, *options) == 0
    said = capsys.readouterr().out
    assert "'500' is read as 01 January 2026, 00:00:00 UTC" in said and "only numbers the rows is left out" in said
    store = Store(tmp_path / "out/store")
    assert store.last_time() == T[-1] and store.channels == ["v0", "v1", "v2", "v3", "v4"]
    answers = blind.read_answers(tmp_path / "out/test/answers.json")["answers"][0]
    assert answers["start"] == "2026-01-25T14:00:00Z" and answers["ranking"][0] == "v2"
    assert _start(p, *options[:4]) == 0  # the same options again


def _typed(*answers):
    """A person at the keyboard: gives these answers and keeps the questions."""
    left, asked = list(answers), []

    def ask(question):
        asked.append(question)
        return left.pop(0)
    return ask, asked


def test_a_person_is_asked_what_the_clock_counts(tmp_path):
    p = _clock(tmp_path, boot=np.arange(len(T)) + 3)
    ask, asked = _typed("1", "x", "2", "the first of May", "", "2026-01-01")
    f = st.look(p, ask=ask)
    assert "1  OBT" in asked[0] and "2  milliseconds: this file then covers 43.2 minutes" in asked[1] and asked[2] == asked[1]
    assert "cannot read the time" in asked[4]
    assert (f.source["time_column"], f.source["time_format"], f.source["epoch"]) == ("OBT", "unix_ms", "2026-01-01T00:00:00Z")
    ask, asked = _typed("1", "")
    f = st.look(_clock(tmp_path), ask=ask)  # one clock: only its unit and its start are asked
    assert len(asked) == 2 and f.source["time_format"] == "unix_s" and "epoch" not in f.source
    with pytest.raises(PilotError, match="no answer"):
        st.look(p, ask=_typed("", "", "")[0])


def test_a_list_of_counts_does_not_fit_a_telemetry_with_dates(tmp_path, capsys):
    _table(T).to_csv(tmp_path / "hk.csv", index=False)
    (tmp_path / "p.csv").write_text("start\n500\n", encoding="utf-8")
    assert _start(tmp_path / "hk.csv", "--problems", tmp_path / "p.csv") == 1
    assert "are counts, not dates" in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_without_the_moment_it_was_zero_the_counts_still_work(tmp_path):
    p = _clock(tmp_path)
    a = int((FAULT - T[0]).total_seconds()) + 500
    (tmp_path / "p.csv").write_text(f"start,end\n{a},{a + 3600}\n", encoding="utf-8")
    assert _start(p, "--time-column", "OBT", "--time-format", "unix_s", "--problems", tmp_path / "p.csv") == 0
    assert blind.read_answers(tmp_path / "out/test/answers.json")["answers"][0]["ranking"][0] == "v2"


def test_an_epoch_needs_a_clock_that_counts(tmp_path):
    with pytest.raises(PilotError, match="only counts"):
        _look(tmp_path, "time,a\n" + "".join(f"2026-01-{i:02d} 10:00,{i}\n" for i in range(1, 29)), epoch="2026-01-01")


def test_long_rows_of_digits_are_patterns_of_bits(tmp_path):
    f = _look(tmp_path, "time,flags,a\n" + "".join(f"2026-01-{i:02d} 10:00,{'1' * 39 + str(i % 2)},{i}\n" for i in range(1, 29)))
    assert f.status == ["flags"] and "patterns of bits" in " ".join(f.said)


# ------------------------------------------------------------------ a folder of files


def _folder(tmp_path, *formats, **columns):
    d = tmp_path / "hk"
    d.mkdir()
    df = _table(T)
    for i, (part, fmt) in enumerate(zip(np.array_split(np.arange(len(df)), len(formats)), formats)):
        df.iloc[part].assign(time=T[part].strftime(fmt)).to_csv(d / f"{i}.csv", index=False)
    return d


def test_files_that_write_the_time_in_different_ways(tmp_path, capsys):
    d = _folder(tmp_path, "%d.%m.%Y %H:%M", "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M")
    assert _start(d) == 0
    assert "1.csv writes them another way: '2026-01-11 00:00:00' is read as 11 January 2026" in capsys.readouterr().out
    assert load_config(tmp_path / "out/mapping.yaml").source["time_format"] == ["%d.%m.%Y %H:%M", "iso"]
    pd.testing.assert_index_equal(Store(tmp_path / "out/store").load("v2")[1].index, T, check_names=False, check_exact=True, exact=False)


def test_day_and_month_in_different_orders_are_refused(tmp_path):
    with pytest.raises(PilotError, match="mixed up"):
        st.look(_folder(tmp_path, "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M"))


def test_files_of_another_kind_are_left_out_and_named(tmp_path, capsys):
    d = _folder(tmp_path, "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M")
    (d / "0 first.csv").write_text("clock,x\n" + "1,2\n" * 9)
    (d / "notes.txt").write_text("only words here\n" * 9)
    assert _start(d) == 0
    said = capsys.readouterr().out
    assert "left out  2 of the 4 files, which have no column 'time': 0 first.csv, notes.txt" in said and "left out 2 files" in said
    store = Store(tmp_path / "out/store")
    assert store.last_time() == T[-1] and "x" not in store.channels
    assert _start(d) == 0 and "left out" not in capsys.readouterr().out  # nothing new: nothing is said again


def test_a_mapping_file_that_does_not_allow_other_files_stops_at_them(tmp_path):
    from src.chronoscope.pilot.sources import ingest

    d = _folder(tmp_path, "%Y-%m-%d %H:%M")
    (d / "2.csv").write_text("clock,x\n" + "1,2\n" * 9)
    (tmp_path / "m.yaml").write_text("source: {type: csv, path: hk, time_column: time}\n")
    with pytest.raises(PilotError, match="2.csv has no column 'time'"):
        ingest(load_config(tmp_path / "m.yaml"), Store(tmp_path / "s", create=True), log=lambda m: None)


def test_folders_in_the_folder_are_read_but_not_what_was_written_there_before(tmp_path, capsys, monkeypatch):
    d = _folder(tmp_path, "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M")
    for n in "01":
        (d / n).mkdir()
        (d / f"{n}.csv").rename(d / n / "hk.csv")
        (d / n / "._hk.csv").write_bytes(b"\0\5\26\7" * 50)  # what a Mac adds to a zip file
    monkeypatch.chdir(d)
    assert pilot(["start", "."]) == 0
    assert "hk.csv, the first of 2 files in 2 folders" in capsys.readouterr().out
    assert pilot(["start", ".", "--out", "again"]) == 0
    assert "the first of 2 files in 2 folders" in capsys.readouterr().out
    assert Store("again/store").last_time() == T[-1]


def test_two_machines_with_the_same_columns_are_not_mixed(tmp_path):
    d = tmp_path / "fleet"
    for n, shift in ("sat1", 0), ("sat2", 1):
        (d / n).mkdir(parents=True)
        df = _table(T)
        df["v0"] += shift * np.arange(len(df))
        df["v1"] += shift
        df.to_csv(d / n / "hk.csv", index=False)
    with pytest.raises(PilotError, match="two machines"):
        st.look(d)
    (d / "sat2/hk.csv").write_bytes((d / "sat1/hk.csv").read_bytes())  # a copy is no other machine
    assert st.look(d).source["subfolders"] is True


def test_a_failed_import_is_not_in_the_way_of_the_next_try(tmp_path, monkeypatch):
    from src.chronoscope.pilot import sources

    p = tmp_path / "hk.csv"
    _table(T).to_csv(p, index=False)
    with monkeypatch.context() as m:
        m.setattr(sources, "csv_parts", lambda *a: (_ for _ in ()).throw(PilotError("no")))
        assert _start(p) == 1
    assert _start(p, "--timezone", "Asia/Kolkata") == 0


# ------------------------------------------------------------------ spreadsheets


def _workbook(path, **sheets):
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def test_a_workbook_with_a_title_and_a_sheet_a_month(tmp_path, capsys):
    pytest.importorskip("openpyxl")
    df = _table(T.to_pydatetime(), mode=np.where(np.arange(len(T)) % 9, "SUN", "ECLIPSE"))
    df["on"] = np.arange(len(T)) % 7 > 2
    head, rows = ["Time", *df.columns[1:]], df.values.tolist()
    rows[100][1] = None
    half = len(rows) // 2
    p = _workbook(tmp_path / "hk.xlsx", Notes=[["made by", "Excel"]], Jan=[["Housekeeping"], [], head, *rows[:half], []], Jan2=[["More"], head, *rows[half:]])
    (tmp_path / "p.csv").write_text("start\n2026-01-25 14:00\n", encoding="utf-8")
    assert _start(p, "--problems", tmp_path / "p.csv") == 0
    said = capsys.readouterr().out
    assert "sheet Jan, Jan2 (not read: Notes)" in said and "01 January 2026, 00:00:00 UTC" in said
    store = Store(tmp_path / "out/store")
    pd.testing.assert_index_equal(store.load("v2")[1].index, T, check_names=False, exact=False)
    assert store.load("v2")[1].tolist() == df["v2"].tolist() and len(store.load("v0")[1]) == len(T) - 1
    assert store.kind("mode") == store.kind("on") == "status"
    assert blind.read_answers(tmp_path / "out/test/answers.json")["answers"][0]["ranking"][0] == "v2"


def test_a_workbook_where_excel_mixed_up_day_and_month_is_refused(tmp_path):
    pytest.importorskip("openpyxl")
    days = pd.date_range("2026-01-01", periods=40)
    cells = [d.strftime("%d/%m/%Y 10:00") if d.day > 12 else d.to_pydatetime() for d in days]
    with pytest.raises(PilotError, match="some times are dates and others are text"):
        st.look(_workbook(tmp_path / "hk.xlsx", a=[["time", "x"], *([c, i] for i, c in enumerate(cells))]))


# ------------------------------------------------------------------ dates


@pytest.mark.parametrize("text, day", [("16:43:55 - 28/04/2020", "2020-04-28 16:43:55"), ("9:05 2020-04-28", "2020-04-28 09:05"), ("10:00:00.5, 28 Apr 2020", "2020-04-28 10:00:00.5")])
def test_the_time_of_day_may_come_first(text, day):
    assert next(iter(dates.readings(pd.Series([text])).values()))[0] == pd.Timestamp(day)


def test_the_time_of_day_first_does_not_settle_day_and_month():
    assert len(dates.readings(pd.Series(["16:43 03/02/2026"]))) == 2


def test_a_few_lines_with_a_wrong_date_do_not_make_a_long_history(tmp_path, capsys):
    df = _table(T.strftime("%Y-%m-%d %H:%M:%S"))
    wrong = df.head(4).assign(time=["1970-01-01 00:00:03", "1970-01-01 00:00:13", "2098-01-01 00:00:00", "1650-01-01 00:00:00"])
    pd.concat([df.head(300), wrong, df.iloc[300:]]).to_csv(tmp_path / "hk.csv", index=False)
    (tmp_path / "p.csv").write_text("start,end\n2026-01-25 14:00,2026-01-25 18:00\n", encoding="utf-8")
    assert _start(tmp_path / "hk.csv", "--problems", tmp_path / "p.csv") == 0
    said = capsys.readouterr().out
    assert "15 samples are dated years away" in said and "30 days: 2026-01-01" in said and "1 rows dropped" in said
    from src.chronoscope.pilot.ranking import rank
    got = rank(Store(tmp_path / "out/store"), "2026-01-25 14:00", "2026-01-25 18:00")
    assert got.reference[0] == T[0] and got.ranked[0].channel == "v2" and sum(r.flagged for r in got.ranked) == 1


def test_a_date_that_countries_read_differently_is_refused_everywhere():
    for text in ("03/02/2026 14:00", "3-2-26", "03.02.2026"):
        with pytest.raises(PilotError, match="year first"):
            utc(text)
    assert utc("2026/02/03 14:00") == utc("2026-02-03T15:00:00+01:00") == pd.Timestamp("2026-02-03 14:00")


@pytest.mark.parametrize("text, says", [("start\n03/02/2026 10:00\n04/02/2026 10:00\n", "two ways"),
                                        ("start\n2026-01-02 10:00\n2026-01-03 10:00\nlast week\n", "cannot read the time 'last week'")])
def test_a_list_of_problems_with_unclear_dates(tmp_path, text, says):
    (tmp_path / "p.csv").write_text(text, encoding="utf-8")
    with pytest.raises(PilotError, match=says):
        blind.read_events(tmp_path / "p.csv")


@pytest.mark.parametrize("text", ["1767225600", "1767225600000", "20260101000000"])
def test_dates_written_as_one_number_are_not_counts(tmp_path, text):
    (tmp_path / "p.csv").write_text(f"start\n{text}\n", encoding="utf-8")
    assert blind.read_events(tmp_path / "p.csv", clock=("unix_s", "2020-01-01"))[0][0]["start"] == pd.Timestamp("2026-01-01")


def test_one_clear_date_settles_the_whole_list(tmp_path):
    (tmp_path / "p.csv").write_text("start,end\n03/02/2026 10:00,03/02/2026 11:00\n13/02/2026 10:00,\n", encoding="utf-8")
    assert [e["start"].month for e in blind.read_events(tmp_path / "p.csv")[0]] == [2, 2]


def test_the_order_of_a_recording_settles_the_day():
    t = pd.Series(pd.date_range("2026-01-05", "2026-02-10", freq="1h")).dt.strftime("%m/%d/%Y %H:%M")
    assert dates.choose(dates.readings(t), t[0], "", ordered=True) == "%m/%d/%Y %H:%M"
