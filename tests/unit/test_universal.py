"""Any input in one language, and questions answered from it (EXP-068)."""

import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.universal import forecast, greenbyte, honest, language, picture, space, table
from src.chronoscope.universal.__main__ import main
from src.chronoscope.universal.ask import ask
from src.chronoscope.universal.convert import convert
from src.chronoscope.universal.language import RecordError, Statement, iso

DAY = pd.Timedelta(days=1)
T0 = pd.Timestamp("2020-01-01")


def event(machine, day, text="Pump stuck", role="problem", hours=1.0):
    a = T0 + day * DAY
    return Statement("event", machine, text, {"role": role, "from": iso(a), "to": iso(a + pd.Timedelta(hours=hours))})


def watched(machine, days):
    return Statement("watched", machine, "", {"from": iso(T0), "to": iso(T0 + days * DAY)})


def test_the_language_reads_back_what_it_wrote():
    odd = [Statement("text", "a b", 'He said "no" \\ é\nnew line = 1', {"at": "1,2,3,4", "sure": "0.5", "note": 'x "y" =z'}), event("K 1", 3), watched("K01", 9)]
    assert language.loads(language.dumps(odd)) == odd


@pytest.mark.parametrize(("line", "why"), [
    ('text p "x" sure=1', "above 0 and below 1"),
    ('text p "x" sure=0', "above 0 and below 1"),
    ('rumour p "x"', "starts with 'rumour'"),
    ('event K "x" role=problem', "needs from"),
    ('event K "x" role=odd from=2020-01-01T00:00:00Z', "role"),
    ('event K "x" role=problem from=2020-01-02T00:00:00Z to=2020-01-01T00:00:00Z', "end is before"),
    ('event K "x" role=problem from=01/02/2020', "not a time"),
    ('text p "x" a=1 a=2', "twice"),
    ('text p "x', "cannot read"),
    ('text p', "a word, a source and a text"),
])
def test_a_wrong_line_is_refused_by_its_number(line, why):
    with pytest.raises(RecordError, match=f"line 3: .*{why}"):
        language.loads(f'{language.HEADER}\ntext p "fine"\n{line}\n')


def test_episodes_join_close_stops_and_see_whether_the_problem_came_back():
    rec = [watched("A", 60), event("A", 0), event("A", 0.05, "Manual stop", "work"), event("A", 5), event("A", 45)]
    first, second, last = forecast.episodes(rec)
    assert first.worked and not second.worked
    assert first.back == {1: False, 7: True, 30: True}
    assert second.before == 1 and second.back[30] is False
    assert last.back == {1: False, 7: False, 30: None}  # the record ends before 30 days are over


def test_a_chance_uses_only_what_was_known_then():
    rec = [watched("A", 1000)] + [event("A", 40 * i) for i in range(20)]
    every = forecast.episodes(rec)
    now = every[15]
    before = forecast.chances(every, now)
    later = forecast.episodes(rec + [event("A", 40 * i + 0.5) for i in range(15, 20)])
    again = next(m for m in later if m.start == now.start)
    assert [c.chance for c in before] == [c.chance for c in forecast.chances(later, again)]
    assert all(0 < c.low < c.chance < c.high < 1 for c in before)
    assert before[1].chance < 0.2  # it never came back within a week
    assert forecast.chances(every, every[5]) == []  # too few cases: not known


def test_chances_are_kept_on_a_made_up_machine():
    rng = np.random.default_rng(1)
    rec, day = [watched("A", 40_000)], 0.0
    for back in rng.random(700) < 0.5:
        rec.append(event("A", day))
        day += 2 if back else 50
    every = forecast.episodes(rec)
    got = [(c.chance, m.back[7]) for i, m in enumerate(every) for c in forecast.chances(every[:i], m) if c.days == 7]
    assert honest.kept(*zip(*got, strict=True))["gap"] < 0.08


def test_nothing_is_promised():
    assert (forecast.percent(0.999), forecast.percent(0.001), forecast.percent(0.5)) == ("over 99%", "under 1%", "50%")


def test_questions_about_machines():
    rec = [watched("A", 1000), watched("B", 1000)] + [event("A", 40 * i) for i in range(20)] + [event("B", 3, "Fan broken")]
    assert ask(rec, "How many times did A have a stuck pump?").text == '20 times "Pump stuck" at A'
    assert "Back within 7 days" in ask(rec, "Will the stuck pump at A come back?").text
    assert not ask(rec, "Will the fan broken at B come back?").known
    assert not ask(rec, "Will it happen again?").known  # which machine?
    assert "nobody wrote down a cause" in ask(rec, "Why was the pump stuck at A?").text
    assert not ask(rec, "How often did A have an oil leak?").known
    rec.append(Statement("cause", "A", "worn seal", {"from": iso(T0), "by": "site team"}))
    assert "worn seal" in ask(rec, "What was the cause of the stuck pump at A?").text


def test_a_table_and_questions_about_it(tmp_path):
    f = tmp_path / "t.csv"
    f.write_text("time,oil_temp,state\n2020-01-01T00:00:00Z,5,ON\n2020-01-02T00:00:00Z,9.5,ON\n2020-01-03T00:00:00Z,,OFF\n")
    rec = language.loads(language.dumps(convert(f)))
    a = ask(rec, "What is the highest oil temp?")
    assert a.text == "oil_temp: max 9.5, at 2020-01-02T00:00:00Z" and a.sure is None
    assert ask(rec, "average oil temp").text == "oil_temp: mean 7.25"
    assert not ask(rec, "What is the highest wind speed?").known
    assert table.read("t", f)[1].more["empty"] == "1"


def test_text_needs_more_than_one_shared_word():
    rec = [Statement("text", "p", t) for t in ("The pump was replaced in May", "Nothing else to report", "The licence is free")]
    assert ask(rec, "When was the pump replaced?").text == 'It says: "The pump was replaced in May"'
    assert not ask(rec, "What does the licence cost per year?").known


def _sky(shape=(1300, 1500), seed=0):
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 1, shape)
    y, z = np.mgrid[:shape[0], :shape[1]]
    at = [(int(a), int(b)) for a in range(60, 1260, 150) for b in range(60, 1460, 150)] + [(700, 1024)]  # the last one lies on the border of two tiles
    for a, b in at:
        near = np.s_[a - 15:a + 16, b - 15:b + 16]
        x[near] += 12 * np.exp(-((y[near] - a) ** 2 + (z[near] - b) ** 2) / 8)
    return x.astype(np.float32), at


def test_objects_are_found_once_and_noise_is_not():
    x, at = _sky()
    got = picture.objects("s", x)
    peaks = np.array([list(map(int, s.more["peak"].split(","))) for s in got])
    far = [min(np.hypot(p[0] - b, p[1] - a) for a, b in at) for p in peaks]
    assert len(got) == len(at) and max(far) < 4
    assert all(0 < s.sure < 1 for s in got)
    assert "bright objects were found" in ask(got, "How many stars are there?").text


def test_pure_noise_and_an_empty_picture_hold_nothing():
    assert len(picture.objects("s", np.random.default_rng(3).normal(0, 1, (1100, 1100)).astype(np.float32))) <= 2
    assert picture.objects("s", np.zeros((300, 300), np.float32)) == []


def test_a_fits_file_is_read_and_a_cube_refused(tmp_path):
    x = np.arange(12, dtype=">f4").reshape(3, 4)

    def write(axes):
        cards = ["SIMPLE  =                    T", "BITPIX  =                  -32", f"NAXIS   =                    {axes}", "NAXIS1  =                    4 / wide", "NAXIS2  =                    3", "END"]
        f = tmp_path / f"{axes}.fits"
        f.write_bytes("".join(c.ljust(80) for c in cards).ljust(2880).encode() + x.tobytes().ljust(2880, b"\0"))
        return f
    assert np.array_equal(picture.fits(write(2)), x)
    with pytest.raises(ValueError, match="flat picture"):
        picture.fits(write(3))


def test_a_line_is_as_sure_as_its_worst_word():
    assert picture.line_sure([96, 20]) < 0.3 < 0.9 < picture.line_sure([96, 95])


@pytest.mark.skipif(not shutil.which("tesseract"), reason="needs Tesseract")
def test_words_in_a_picture(tmp_path):
    image = pytest.importorskip("PIL.Image")
    from PIL import ImageDraw, ImageFont
    im = image.new("RGB", (900, 200), "white")
    ImageDraw.Draw(im).text((30, 60), "The engine passed its test on Monday", "black", ImageFont.load_default(32))
    im.save(tmp_path / "p.png")
    a = ask(convert(tmp_path / "p.png"), "Which day was it when the engine passed the test?")
    assert "Monday" in a.text and 0.5 < a.sure < 1


def test_a_status_log(tmp_path):
    head = ["# This file was exported by Greenbyte", "#", "# Turbine: Kelmarsh 3", "# Turbine type: X", "# Time zone: UTC",
            "# Time interval: 2020-01-01 00:00:00 - 2021-01-01 00:00:00 (366 days)", "#", "#", "#"]
    rows = ["Timestamp start,Timestamp end,Duration,Status,Code,Message,Service contract category,IEC category",
            "2020-02-01 00:00:00,2020-02-01 01:00:00,-,Stop,5,Gear oil hot,,Forced outage", "2020-02-02 00:00:00,-,-,Stop,20,Manual stop - on site,,Scheduled Maintenance",
            "2020-02-03 02:00:00,2020-02-03 01:00:00,-,Stop,7,Battery test,,Technical Standby", "2020-02-04 00:00:00,-,-,Informational,0,System OK,,Full Performance"]
    f = tmp_path / "Status.csv"
    f.write_text("\n".join(head + rows))
    got = greenbyte.read([f])
    assert [(s.word, s.more.get("role"), s.end is None) for s in got] == [
        ("watched", None, False), ("event", "problem", False), ("event", "work", True), ("event", "stop", True)]
    assert {s.source for s in convert(f)} == {"Status", "K03"}


def test_command_line(tmp_path, capsys):
    f = tmp_path / "notes.txt"
    f.write_text("The valve was opened by hand\n")
    assert main(["convert", str(f), "--out", str(tmp_path / "x.rec")]) == 0
    assert main(["ask", str(tmp_path / "x.rec"), "Who opened the valve by hand?"]) == 0
    assert "opened by hand" in capsys.readouterr().out
    (tmp_path / "x.zip").write_bytes(b"")
    assert main(["convert", str(tmp_path / "x.zip"), "--out", str(tmp_path / "y.rec")]) == 1


def test_true_words_and_the_gap(tmp_path):
    page = [["Pump", 0, 0, 40, 10], ["stuck", 50, 0, 40, 10], ["below", 0, 30, 40, 10]]
    assert honest.true_words(json.loads(json.dumps(page)), (0, 0, 90, 10)) == "Pump stuck"
    assert honest.same("“Pump” stuck", '"Pump"stuck')
    assert honest.kept([0.5, 0.5, 0.9, 0.9], [True, False, True, True])["gap"] == 0.05


def test_a_forecast_learns_from_its_mistakes():
    """A pump that came back at once for a long time and then stays quiet: the chance must fall within months."""
    days = [2 * i for i in range(60)] + [120 + 40 * i for i in range(20)]
    every = forecast.episodes([watched("A", 2000)] + [event("A", d) for d in days])
    said = [next((c.chance for c in got if c.days == 7), None) for got in forecast.all_chances(every)]
    assert said[59] > 0.8 and said[70] < 0.45 and said[78] < 0.3


def test_problem_records_of_esa(tmp_path):
    m = tmp_path / "M9"
    m.mkdir()
    (m / "labels.csv").write_text("ID,Channel,StartTime,EndTime\nid_1,c1,2001-01-01T00:00:00Z,2001-01-01T01:00:00.5Z\nid_1,c2,2001-01-01T00:30:00Z,2001-01-01T02:00:00Z\n"
                                  "id_2,c1,2001-02-01T00:00:00Z,2001-02-01T01:00:00Z\n")
    (m / "anomaly_types.csv").write_text("ID,Class,Category\nid_1,class_4,Anomaly\nid_2,class_5,Communication Gap\n")
    got = convert(m)
    assert [(s.word, s.text, s.more.get("role")) for s in got[1:]] == [("watched", "", None), ("event", "class_4", "problem"), ("event", "class_5", "stop")]
    assert got[2].more["channels"] == "2" and got[2].end == pd.Timestamp("2001-01-01 02:00")


def test_storms_and_flares(tmp_path):
    kp = [2, 5.33, 6.67, 3, 5, 1]
    (tmp_path / "kp.json").write_text(json.dumps([{"time_tag": f"2026-12-24T{3 * i:02d}:00:00", "Kp": k} for i, k in enumerate(kp)]))
    (tmp_path / "fl.json").write_text(json.dumps([
        {"begin_time": "2026-12-24T01:00:00Z", "max_time": "2026-12-24T01:10:00Z", "end_time": e, "max_class": c} for c, e in (("C9.9", "2026-12-24T01:20:00Z"), ("M1.2", None))]))
    rec = language.loads(language.dumps(convert(tmp_path / "kp.json") + convert(tmp_path / "fl.json")))
    storms = [s for s in rec if s.text.startswith("geomagnetic")]
    assert [(s.text, s.end - s.start) for s in storms] == [("geomagnetic storm G2", pd.Timedelta(hours=6)), ("geomagnetic storm G1", pd.Timedelta(hours=3))]
    assert "M1.2" in ask(rec, "What was the strongest solar flare?").text
    assert ask(rec, "How many solar flares were there?").text.startswith("2 times")
    assert ask(rec, "What was the highest Kp index?").text == "Kp index: max 6.67, at 2026-12-24T06:00:00Z"
    (tmp_path / "x.json").write_text("{}")
    with pytest.raises(ValueError, match="cannot|can be read"):
        convert(tmp_path / "x.json")


def test_a_spacecraft_with_a_known_problem(tmp_path):
    here = Path(__file__).parents[2] / "examples" / "pilot"
    text = (here / "demosat.yaml").read_text(encoding="utf-8").replace("demosat.csv", (here / "demosat.csv").as_posix())
    f = tmp_path / "sat.yaml"
    f.write_text(text + "\nknown_events:\n  - {start: 2026-01-25T14:00:00Z, end: 2026-01-25T16:00:00Z, name: Radio too hot, cause: worn cell, fix: radio off}\n", encoding="utf-8")
    rec = language.loads(language.dumps(convert(f)))
    a = ask(rec, "Which channels should I check first for the hot radio?")
    assert {s.text for s in a.because} >= {"radio_temp"} and all(s.word == "affected" for s in a.because)
    assert "worn cell" in ask(rec, "Why did the hot radio happen?").text
    assert "radio off" in ask(rec, "How was the hot radio fixed?").text
    assert ask(rec, "What is the lowest batt voltage?").known
