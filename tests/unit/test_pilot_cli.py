import numpy as np
import pandas as pd
import pytest

from src.chronoscope.cli import main
from src.chronoscope.pilot import watch as w
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.storm import storm_check
from src.chronoscope.pilot.store import Store

T0, AT = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-20 12:00")


def _csv(path, upto=None, days=20):
    idx = pd.date_range(T0, periods=288 * days, freq="5min")
    rng = np.random.default_rng(1)
    df = pd.DataFrame({f"c{k}": rng.normal(size=len(idx)).round(4) for k in range(4)}, index=idx)
    df["mode"] = "NOMINAL"
    df.loc[AT:AT + pd.Timedelta("20min"), "c2"] += 30
    df.loc[AT:AT + pd.Timedelta("20min"), "mode"] = "SAFE"
    df.loc[:upto].to_csv(path, index_label="time")


@pytest.fixture
def sat(tmp_path):
    _csv(tmp_path / "t.csv")
    (tmp_path / "sat.yaml").write_text("name: DemoSat\nsource: {type: csv, path: t.csv, time_column: time}\n")
    return tmp_path


def _pilot(sat, *args):
    return main(["pilot", *args, "--store", str(sat / "s")])


def test_from_file_to_report(sat, capsys):
    assert _pilot(sat, "ingest", "--config", str(sat / "sat.yaml")) == 0
    assert _pilot(sat, "check", "--json", str(sat / "check.json")) == 0
    assert "4 numeric and 1 status channels, 20.0 days" in capsys.readouterr().out
    assert _pilot(sat, "rank", "--time", str(AT)) == 0
    assert "does not find the cause" in capsys.readouterr().out
    assert _pilot(sat, "report", "--time", f"{AT}Z", "--out", str(sat / "out")) == 0
    out = capsys.readouterr().out
    assert {x.split()[1] for x in out.splitlines() if x.strip().startswith(("1.", "2."))} == {"c2", "mode"}
    assert sorted(p.suffix for p in (sat / "out").iterdir()) == [".html", ".md"]


def test_mistakes_print_one_line(sat, capsys):
    assert _pilot(sat, "check") == 1
    assert _pilot(sat, "ingest", "--config", str(sat / "nope.yaml")) == 1
    err = capsys.readouterr().err
    assert err.count("Error:") == 2 and "Traceback" not in err


def test_other_commands_still_work(capsys):
    assert main([]) == 0


# -- watch ------------------------------------------------------------------ #


def test_watch_alerts_then_reports_a_marked_anomaly(sat):
    _csv(sat / "t.csv", upto=AT - pd.Timedelta("1h"))
    cfg, st, log = load_config(sat / "sat.yaml"), Store(sat / "s", create=True), []
    w.watch(cfg, st, sat / "out", cycles=1, log=log.append)
    assert not any(w.PREFIX in x for x in log)  # the first import is not news
    w.mark(st, AT)
    w.watch(cfg, st, sat / "out", cycles=1, log=log.append)
    assert "waiting for data" in log[-1]
    _csv(sat / "t.csv", upto=AT + pd.Timedelta("1h"))
    w.watch(cfg, st, sat / "out", cycles=2, sleep=lambda s: None, log=log.append)
    found = [x for x in log if w.PREFIX in x]
    assert len(found) == 2 and "new state 'SAFE'" in found[1] and " c2: " in found[0]
    assert (st.root / "alerts.log").read_text().count(w.PREFIX) == 2
    assert sum("report written" in x for x in log) == 1
    assert (sat / "out" / "anomaly_20260120T120000.html").exists()


def test_watch_rewrites_a_report_when_late_data_arrive(tmp_path):
    idx = pd.date_range(T0, periods=288 * 20, freq="5min")
    rng = np.random.default_rng(2)
    eps = pd.DataFrame({"volt": rng.normal(size=len(idx)).round(4)}, index=idx)
    obc = pd.DataFrame({"obc_temp": rng.normal(size=len(idx)).round(4)}, index=idx)
    obc.loc[AT:AT + pd.Timedelta("20min"), "obc_temp"] += 30
    eps.loc[:AT + pd.Timedelta("1h")].to_csv(tmp_path / "eps.csv", index_label="time")
    obc.loc[:AT - pd.Timedelta("1h")].to_csv(tmp_path / "obc.csv", index_label="time")  # downlinked later
    (tmp_path / "sat.yaml").write_text("source: {type: csv, path: '*.csv', time_column: time}\n")
    cfg, st, log = load_config(tmp_path / "sat.yaml"), Store(tmp_path / "s", create=True), []
    w.watch(cfg, st, tmp_path / "out", cycles=1, log=log.append)
    w.mark(st, AT)
    w.watch(cfg, st, tmp_path / "out", cycles=1, log=log.append)
    page = tmp_path / "out" / "anomaly_20260120T120000.html"
    assert sum("report written" in x for x in log) == 1 and "obc_temp" in page.read_text()
    first = page.read_text()
    w.watch(cfg, st, tmp_path / "out", cycles=1, log=log.append)  # nothing new: left alone
    assert not any("late" in x for x in log)
    obc.loc[:AT + pd.Timedelta("1h")].to_csv(tmp_path / "obc.csv", index_label="time")
    w.watch(cfg, st, tmp_path / "out", cycles=1, log=log.append)
    assert sum("updated with data that arrived late" in x for x in log) == 1
    assert page.read_text() != first
    md = (tmp_path / "out" / "anomaly_20260120T120000.md").read_text()
    assert md.index("obc_temp") < md.index("volt")  # the late spike now ranks first


def test_watch_survives_a_bad_round(sat):
    cfg, log = load_config(sat / "sat.yaml"), []
    (sat / "t.csv").unlink()
    w.watch(cfg, Store(sat / "s", create=True), sat / "out", cycles=2, sleep=lambda s: None, log=log.append)
    assert len(log) == 2 and "will retry" in log[0]


def test_limits_decide_when_given(tmp_path):
    st = Store(tmp_path / "s", create=True)
    idx = pd.date_range(T0, periods=200, freq="5min")
    st.append({"v": pd.Series(np.r_[np.full(199, 7.0), 8.5], index=idx)})
    for lim, n in (([6, 8], 1), ([6, 9], 0), ([None, 8], 1), ([6, None], 0), ([None, None], 0)):
        st.meta["limits"] = {"v": lim}
        assert len(w.alerts(st, idx[-2], 90)) == n
    assert w.alerts(st, None, 90) == []


def test_a_failing_alert_check_does_not_stop_reports(sat, monkeypatch):
    def broken(*a, **k):
        raise ValueError("bad limits")

    monkeypatch.setattr(w, "arrival_alerts", broken)  # what a live round calls
    _csv(sat / "t.csv", upto=AT - pd.Timedelta("1h"))
    cfg, st, log = load_config(sat / "sat.yaml"), Store(sat / "s", create=True), []
    w.cycle(cfg, st, sat / "out", log=log.append)
    w.mark(st, AT)
    _csv(sat / "t.csv", upto=AT + pd.Timedelta("1h"))
    w.cycle(cfg, st, sat / "out", log=log.append)
    assert any("cannot check the alert limits" in x for x in log)
    assert (sat / "out" / "anomaly_20260120T120000.html").exists()


def test_mark_checks_the_times(tmp_path):
    st = Store(tmp_path / "s", create=True)
    with pytest.raises(PilotError):
        w.mark(st, AT, T0)
    assert w.marked(st) == []


# -- storm ------------------------------------------------------------------ #


def test_storm_check(tmp_path):
    idx = pd.date_range("2026-01-01", periods=24 * 60, freq="1h")
    storm = (idx.day % 5 == 0)
    resets = np.cumsum(storm & (idx.hour % 6 == 3) | (idx.day % 5 == 2) & (idx.hour == 3))
    st = Store(tmp_path / "s", create=True)
    st.append({"reset_count": pd.Series(resets, index=idx), "mode": pd.Series("x", index=idx)})
    kp = pd.Series(np.where(storm, 6.0, 1.0), index=idx.tz_localize("UTC"))
    r = storm_check(st, kp)
    assert r["channel"] == "reset_count" and "more frequent in storms" in r["verdict"]
    assert "Not enough data" in storm_check(st, kp, storm_kp=9)["verdict"]
    for bad in ({"reset_counter": "mode"}, {"uptime": "nope"}):
        with pytest.raises(PilotError):
            storm_check(st, kp, **bad)


def test_storm_output_says_how_kp_5_minus_counts(tmp_path, capsys):
    idx = pd.date_range("2026-01-01", periods=24 * 60, freq="1h")
    st = Store(tmp_path / "s", create=True)
    st.append({"reset_count": pd.Series(np.cumsum(idx.hour == 3), index=idx)})
    pd.DataFrame({"timestamp": idx.tz_localize("UTC"), "kp": np.where(idx.day % 5 == 0, 6.0, 1.0)}).to_parquet(
        tmp_path / "kp.parquet")
    base = ["pilot", "storm", "--store", str(tmp_path / "s"), "--kp", str(tmp_path / "kp.parquet")]
    assert main(base) == 0
    assert "5- (4.67)" in capsys.readouterr().out
    assert main(base + ["--storm-kp", "4.67"]) == 0
    assert "5- (4.67)" not in capsys.readouterr().out


def test_storm_needs_a_counter(tmp_path):
    st = Store(tmp_path / "s", create=True)
    st.append({"volt": pd.Series([1.0], index=[T0])})
    with pytest.raises(PilotError, match="--reset-counter"):
        storm_check(st, pd.Series(dtype=float))


def test_the_quick_start_example(tmp_path, capsys):
    from pathlib import Path

    example = Path(__file__).parents[2] / "examples" / "pilot" / "demosat.yaml"
    s = ["--store", str(tmp_path / "s")]
    assert main(["pilot", "ingest", *s, "--config", str(example)]) == 0
    assert main(["pilot", "report", *s, "--time", "2026-01-25T14:00:00Z", "--end", "2026-01-25T16:00:00Z"]) == 0
    out = capsys.readouterr().out
    top = {x.split()[1] for x in out.splitlines() if x.strip()[:2] in ("1.", "2.", "3.")}
    assert top == {"mode", "radio_temp", "batt_voltage"}


def test_the_cubesat_housekeeping_template(tmp_path):
    """The template in examples/pilot loads, every grouped channel is listed, and numeric modes are status."""
    import shutil
    from pathlib import Path

    from src.chronoscope.pilot.hints import groups
    from src.chronoscope.pilot.ranking import rank

    template = Path(__file__).parents[2] / "examples" / "pilot" / "cubesat_housekeeping.yaml"
    cfg = load_config(template)
    assert set(cfg.groups) == set(cfg.units) | set(cfg.status)
    assert set(cfg.groups.values()) == {"power", "attitude", "comms", "computer", "thermal"}
    # a few days of invented data with a power fault, read through a copy of the template
    t = pd.date_range("2026-01-01", "2026-01-08", freq="10min", inclusive="left", tz="UTC")
    rng = np.random.default_rng(5)
    fault = (t >= "2026-01-07 06:00") & (t < "2026-01-07 07:00")
    data = {c: rng.normal(size=len(t)) for c in cfg.units}
    data["batt_voltage"] = 7.6 + rng.normal(scale=0.03, size=len(t)) - 0.8 * fault
    for m in cfg.status:
        data[m] = np.where(fault & (m == "eps_mode"), 2, 0)
    (tmp_path / "housekeeping").mkdir()
    pd.DataFrame(data, index=t.strftime("%Y-%m-%dT%H:%M:%SZ")).to_csv(
        tmp_path / "housekeeping" / "hk.csv", index_label="time_utc")
    shutil.copy(template, tmp_path / "mapping.yaml")
    assert main(["pilot", "ingest", "--store", str(tmp_path / "s"), "--config", str(tmp_path / "mapping.yaml")]) == 0
    st = Store(tmp_path / "s")
    r = rank(st, "2026-01-07T06:00:00Z", "2026-01-07T07:00:00Z")
    assert {x.channel for x in r.ranked[:2]} == {"eps_mode", "batt_voltage"}
    assert groups(st, r).startswith("Unusual channels by subsystem: power")


def test_watch_survives_the_unexpected(sat, monkeypatch):
    def broken(*a, **k):
        raise KeyError("odd answer")

    monkeypatch.setattr(w, "ingest", broken)
    log = []
    w.watch(load_config(sat / "sat.yaml"), Store(sat / "s", create=True), sat / "out", cycles=2, sleep=lambda s: None, log=log.append)
    assert len(log) == 2 and "will retry" in log[0]


def test_ingest_warns_when_samples_share_a_time(tmp_path, capsys):
    # a coarse 1-second clock with several packets per second (as in NASA's CTIM packets, EXP-024)
    idx = pd.DatetimeIndex(["2026-01-01 00:00:00", "2026-01-01 00:00:00", "2026-01-01 00:00:01"])
    pd.DataFrame({"time": idx, "volt": [1.0, 2.0, 3.0]}).to_csv(tmp_path / "t.csv", index=False)
    (tmp_path / "sat.yaml").write_text("name: S\nsource: {type: csv, path: t.csv, time_column: time}\n")
    assert main(["pilot", "ingest", "--config", str(tmp_path / "sat.yaml"), "--store", str(tmp_path / "s")]) == 0
    out = capsys.readouterr().out
    assert "2 new samples" in out and "Warning: 1 samples had the same time" in out
    assert Store(tmp_path / "s").load("volt")[1].tolist() == [2.0, 3.0]  # the last one is kept
