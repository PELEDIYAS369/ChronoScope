import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.cli import main
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.fleet import (
    Satellite,
    chance_of,
    find_stores,
    fleet,
    html,
    write,
)
from src.chronoscope.pilot.ranking import ChannelResult, RankResult
from src.chronoscope.pilot.sources import ingest
from src.chronoscope.pilot.store import Store

T0, AT = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-20 12:00")


def _sat(root, name, *, hit=False, days=20, seed=1, cut=None, start=T0):
    """A store for one satellite. hit=True puts an event in c2 and mode at AT."""
    folder = root / name
    folder.mkdir(parents=True)
    idx = pd.date_range(start, periods=288 * days, freq="5min")
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({f"c{k}": rng.normal(size=len(idx)).round(4) for k in range(4)}, index=idx)
    df["mode"] = "NOMINAL"
    if hit:
        df.loc[AT:AT + pd.Timedelta("20min"), "c2"] += 30
        df.loc[AT:AT + pd.Timedelta("20min"), "mode"] = "SAFE"
    df.loc[:cut].to_csv(folder / "t.csv", index_label="time")
    (folder / "sat.yaml").write_text(f"name: {name}\nsource: {{type: csv, path: t.csv, time_column: time}}\n")
    store = Store(folder / "store", create=True)
    ingest(load_config(folder / "sat.yaml"), store)
    return folder / "store"


@pytest.fixture
def three(tmp_path):
    return [_sat(tmp_path, "SAT-A", hit=True, seed=1), _sat(tmp_path, "SAT-B", hit=True, seed=2),
            _sat(tmp_path, "SAT-C", seed=3)]


def test_event_on_two_satellites_gives_a_shared_factor_hint(three):
    f = fleet(three, AT)
    by = {s.name: s for s in f.satellites}
    assert set(by["SAT-A"].unusual) >= {"c2", "mode"} and set(by["SAT-B"].unusual) >= {"c2", "mode"}
    assert {x.channel for x in by["SAT-A"].result.ranked[:2]} == {"c2", "mode"}
    assert not by["SAT-C"].unusual
    assert f.summary() == f"2 of 3 satellites stood out at {AT:%Y-%m-%d %H:%M} UTC."
    hints = f.hints()
    assert "shared factor" in hints[0] and "not a finding" in hints[0]
    assert "c2 (2 satellites)" in hints[1] and "mode (2 satellites)" in hints[1]


def test_event_on_one_satellite_gives_no_hint(tmp_path):
    f = fleet([_sat(tmp_path, "SAT-A", hit=True), _sat(tmp_path, "SAT-C", seed=3)], AT)
    assert len(f.flagged) == 1 and f.hints() == []


def test_snapshot_ranks_each_satellites_latest_hour(tmp_path):
    a = _sat(tmp_path, "SAT-A", hit=True, cut=AT + pd.Timedelta("30min"))  # its latest hour holds the event
    c = _sat(tmp_path, "SAT-C", seed=3)
    f = fleet([a, c])
    assert f.mode == "snapshot"
    by = {s.name: s for s in f.satellites}
    assert "c2" in by["SAT-A"].unusual and not by["SAT-C"].unusual
    assert by["SAT-A"].result.window[1] >= by["SAT-A"].last_data
    # SAT-A stopped about 11.5 days before SAT-C: say so
    assert any("No data for" in n for n in by["SAT-A"].notes) and not by["SAT-C"].notes


def test_a_bad_store_does_not_stop_the_others(tmp_path, three):
    short = _sat(tmp_path, "SAT-NEW", days=3, start=AT - pd.Timedelta("2D"))  # too little history
    f = fleet(three + [short], AT)
    bad = next(s for s in f.satellites if s.name == "SAT-NEW")
    assert bad.result is None and "history" in bad.error
    assert "could not be ranked" in f.summary()
    late = fleet([three[0], _sat(tmp_path, "SAT-OLD", cut=AT - pd.Timedelta("2D"))], AT)
    assert "no data at that time" in late.satellites[1].error


def test_folder_of_stores_and_mistakes(tmp_path, three):
    fleet_dir = tmp_path / "fleet"
    fleet_dir.mkdir()
    for s in three:
        s.rename(fleet_dir / s.parent.name)
    assert [p.name for p in find_stores([fleet_dir])] == ["SAT-A", "SAT-B", "SAT-C"]
    with pytest.raises(PilotError, match="holds none"):
        find_stores([tmp_path / "SAT-A"])
    with pytest.raises(PilotError, match="no telemetry store"):
        find_stores([tmp_path / "missing"])
    with pytest.raises(PilotError, match="twice"):
        find_stores([fleet_dir / "SAT-A", fleet_dir / "SAT-A"])
    with pytest.raises(PilotError, match="--end needs --time"):
        fleet([fleet_dir], end=AT)


def test_same_name_twice_shows_the_folder(tmp_path):
    a = _sat(tmp_path / "x", "SAT", hit=True)
    b = _sat(tmp_path / "y", "SAT", hit=True, seed=2)
    names = [s.name for s in fleet([a, b], AT).satellites]
    assert names == [f"SAT ({a})", f"SAT ({b})"]


def test_page_and_json(tmp_path, three):
    f = fleet(three, AT)
    page, data = write(f, tmp_path / "out")
    text = page.read_text(encoding="utf-8")
    assert "<script" not in text and "default-src 'none'" in text
    assert text.index("SAT-A") < text.index("SAT-C")  # satellites with unusual channels first
    d = json.loads(data.read_text(encoding="utf-8"))
    assert d["mode"] == "event" and d["time"] == "2026-01-20T12:00:00Z"
    assert {c["channel"] for c in d["shared_channels"]} >= {"c2", "mode"}
    row = next(r for r in d["satellites"] if r["satellite"] == "SAT-A")
    assert row["unusual"] >= 2 and {t["channel"] for t in row["top3"][:2]} == {"c2", "mode"}
    words = text.split("</style>")[1].lower() + data.read_text(encoding="utf-8").lower()
    for word in ("root cause", "open source", "100%"):
        assert word not in words


def test_names_are_escaped(tmp_path):
    a = _sat(tmp_path, "SAT-A", hit=True)
    st = Store(a)
    st.meta["name"] = "<img src=x onerror=alert(1)>"
    st.save()
    assert "<img" not in html(fleet([a], AT)) and "&lt;img" in html(fleet([a], AT))


def test_cli(tmp_path, three, capsys):
    out = tmp_path / "out"
    assert main(["pilot", "fleet", "--stores", *map(str, three), "--time", f"{AT}Z", "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "2 of 3 satellites stood out" in text and "Hint:" in text and "saved" in text
    assert (out / "fleet.html").exists() and (out / "fleet.json").exists()
    assert main(["pilot", "fleet", "--stores", str(tmp_path / "missing")]) == 1
    assert "no telemetry store" in capsys.readouterr().err


def test_one_unusual_channel_among_many_is_not_standing_out():
    def sat(scores):
        r = RankResult(AT, AT, (AT, AT), (T0, AT),
                       ranked=[ChannelResult(f"ch{i}", "numeric", v, 1.0) for i, v in enumerate(scores)])
        return Satellite("S", "s", AT, r)

    assert sat([4.0] + [0.5] * 30).unusual == ["ch0"] and not sat([4.0] + [0.5] * 30).stands_out
    assert not sat([4.0, 3.5, 3.4] + [0.5] * 28).stands_out  # 3 of 31: chance gives that 2.6% of the time
    assert sat([4.0, 3.5, 3.4, 3.3] + [0.5] * 27).stands_out  # 4 of 31: 0.4%
    assert sat([12.0] + [0.5] * 30).stands_out  # far beyond anything seen on noise
    assert sat([4.0, 3.5]).stands_out  # 2 of 2
    assert not sat([1.0] * 5).stands_out
    assert chance_of(0, 31) == 1.0 and 0.02 < chance_of(3, 31) < 0.03 and chance_of(4, 31) < 0.01
