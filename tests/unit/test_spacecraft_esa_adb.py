"""
Unit tests for the ESA Anomalies Dataset loader + per-event diagnosis.

Builds a tiny synthetic mission folder in the real ESA-AD layout (pickled
DataFrames with a .zip extension, labels.csv, anomaly_types.csv, ...), with a
known story: a telecommand fires, channel_1 drops 10 minutes before the label
starts, channel_2 follows 5 minutes after it, channel_3 is unrelated.
"""

import json

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft.esa_adb import (
    ESAMission,
    diagnose_event,
    main,
    null_events,
    onset_order,
    summarize_diagnoses,
)

T0 = pd.Timestamp("2004-03-10 12:00:00")  # label start of the anomaly


def _write_channel(folder, name, index, values):
    pd.DataFrame({name: values}, index=index).to_pickle(folder / f"{name}.zip")


@pytest.fixture()
def mission_root(tmp_path):
    rng = np.random.default_rng(3)
    root = tmp_path / "ESA-Mission1"
    (root / "channels").mkdir(parents=True)
    (root / "telecommands").mkdir()

    # irregular-ish sampling: ~every 30 s with jitter, 12 h of data
    n = 12 * 120
    idx = pd.date_range(T0 - pd.Timedelta(hours=8), periods=n, freq="30s")
    idx = idx + pd.to_timedelta(rng.integers(0, 5, n), unit="s")

    c1 = 28.0 + rng.normal(0, 0.05, n)  # bus voltage
    c1[idx >= T0 - pd.Timedelta(minutes=10)] -= 3.0
    c2 = 20.0 + rng.normal(0, 0.1, n)  # temperature
    c2[idx >= T0 + pd.Timedelta(minutes=5)] += 6.0
    c3 = 5.0 + rng.normal(0, 0.1, n)  # unrelated
    _write_channel(root / "channels", "channel_1", idx, c1)
    _write_channel(root / "channels", "channel_2", idx, c2)
    _write_channel(root / "channels", "channel_3", idx, c3)

    tc_times = pd.DatetimeIndex([T0 - pd.Timedelta(minutes=15), T0 - pd.Timedelta(hours=5)])
    pd.DataFrame({"TC_A": [1, 1]}, index=tc_times).to_pickle(root / "telecommands" / "TC_A.zip")
    pd.DataFrame({"TC_B": [1]}, index=pd.DatetimeIndex([T0 - pd.Timedelta(hours=3)])).to_pickle(
        root / "telecommands" / "TC_B.zip")

    pd.DataFrame({
        "ID": ["id_1", "id_1", "id_2"],
        "Channel": ["channel_1", "channel_2", "channel_3"],
        "StartTime": [f"{T0.isoformat()}Z", f"{(T0 + pd.Timedelta(minutes=2)).isoformat()}+00:00",
                      (T0 - pd.Timedelta(hours=7)).isoformat()],
        "EndTime": [(T0 + pd.Timedelta(minutes=40)).isoformat(), (T0 + pd.Timedelta(hours=1)).isoformat(),
                    (T0 - pd.Timedelta(hours=6)).isoformat()],
    }).to_csv(root / "labels.csv", index=False)
    pd.DataFrame({"ID": ["id_1", "id_2"], "Category": ["Anomaly", "Communication Gap"]}).to_csv(
        root / "anomaly_types.csv", index=False)
    pd.DataFrame({"Channel": ["channel_1", "channel_2", "channel_3"],
                  "Target": ["YES", "YES", "NO"]}).to_csv(root / "channels.csv", index=False)
    pd.DataFrame({"Telecommand": ["TC_A", "TC_B"], "Priority": [3, 1]}).to_csv(
        root / "telecommands.csv", index=False)
    return root


def test_rejects_non_mission_folder(tmp_path):
    with pytest.raises(FileNotFoundError):
        ESAMission(tmp_path)


def test_inventory(mission_root):
    m = ESAMission(mission_root)
    assert m.channels == ["channel_1", "channel_2", "channel_3"]
    assert m.telecommands == ["TC_A", "TC_B"]
    assert m.target_channels() == ["channel_1", "channel_2"]
    assert m.telecommand_priorities() == {"TC_A": 3, "TC_B": 1}


def test_events_group_by_id_and_skip_gaps(mission_root):
    m = ESAMission(mission_root)
    evs = m.events()
    assert [e.event_id for e in evs] == ["id_1"]  # the Communication Gap is not diagnosable
    ev = evs[0]
    assert ev.channels == ("channel_1", "channel_2")
    assert ev.start == T0  # tz suffixes parsed to naive UTC
    assert ev.end == T0 + pd.Timedelta(hours=1)
    assert len(m.events(categories=None)) == 2
    with pytest.raises(KeyError):
        m.event("nope")


def test_read_channel_and_window(mission_root):
    m = ESAMission(mission_root)
    s = m.read_channel("channel_1", T0 - pd.Timedelta(hours=1), T0)
    assert s.index.min() >= T0 - pd.Timedelta(hours=1)
    assert s.dtype == float
    win = m.window(m.event("id_1"), before=pd.Timedelta(hours=2), after=pd.Timedelta(minutes=30))
    assert list(win.columns) == ["channel_1", "channel_2"]
    assert pd.infer_freq(win.index) in ("30s", "30S")
    assert win.notna().all().all()  # zero-order hold fills the grid


def test_onset_order_finds_the_root_cause(mission_root):
    m = ESAMission(mission_root)
    ev = m.event("id_1")
    win = m.window(ev, channels=["channel_1", "channel_2", "channel_3"])
    onsets = onset_order(win, ev.start, labelled=ev.channels)
    assert onsets[0].channel == "channel_1"
    assert onsets[0].lead_seconds == pytest.approx(-600, abs=90)  # ~10 min before the label
    assert onsets[1].channel == "channel_2"
    assert onsets[1].lead_seconds == pytest.approx(300, abs=90)
    assert onsets[2].channel == "channel_3" and onsets[2].onset is None
    assert onsets[2].labelled is False


def test_onset_flat_baseline_counts_any_change():
    idx = pd.date_range("2001-01-01", periods=200, freq="30s")
    vals = np.zeros(200)
    vals[150:] = 1.0
    win = pd.DataFrame({"mode_flag": vals}, index=idx)
    onsets = onset_order(win, idx[140])
    assert onsets[0].onset == idx[150]


def test_diagnose_event_with_telecommands(mission_root):
    m = ESAMission(mission_root)
    d = diagnose_event(m, "id_1", context_channels=["channel_3"])
    assert d.first.channel == "channel_1"
    assert d.first.labelled
    assert [tc for tc, _ in d.telecommands_before] == ["TC_A"]  # TC_B was 3 h earlier
    text = d.summary()
    assert "First deviation: channel_1" in text and "TC_A" in text
    payload = d.to_dict()
    json.dumps(payload)  # serialisable
    assert payload["first_deviation"] == "channel_1"


def test_telecommand_priority_filter(mission_root):
    m = ESAMission(mission_root)
    d = diagnose_event(m, "id_1", tc_lookback=pd.Timedelta(hours=4), tc_min_priority=3)
    assert {tc for tc, _ in d.telecommands_before} == {"TC_A"}
    d_all = diagnose_event(m, "id_1", tc_lookback=pd.Timedelta(hours=4))
    assert {tc for tc, _ in d_all.telecommands_before} == {"TC_A", "TC_B"}


def test_summarize(mission_root):
    m = ESAMission(mission_root)
    s = summarize_diagnoses([diagnose_event(m, "id_1")])
    assert s["events"] == 1
    assert s["first_deviation_is_labelled_channel"] == 1
    assert s["first_deviation_before_label_start"] == 1
    assert s["telecommand_before_first_deviation"] == 1
    assert s["multi_channel_events_with_ordering"] == 1


def test_cli_list_event_and_json(mission_root, tmp_path, capsys):
    main(["--root", str(mission_root), "--list"])
    assert "1 diagnosable events" in capsys.readouterr().out
    out = tmp_path / "diag.json"
    main(["--root", str(mission_root), "--all", "--json", str(out)])
    payload = json.loads(out.read_text())
    assert payload["summary"]["events"] == 1
    assert payload["events"][0]["first_deviation"] == "channel_1"


def test_cli_all_channels_scans_unlabelled(mission_root, tmp_path):
    out = tmp_path / "diag_all.json"
    main(["--root", str(mission_root), "--all", "--json", str(out)])
    labelled_only = {o["channel"] for o in json.loads(out.read_text())["events"][0]["onsets"]}
    assert "channel_3" not in labelled_only
    main(["--root", str(mission_root), "--all", "--all-channels", "--json", str(out)])
    payload = json.loads(out.read_text())
    onsets = {o["channel"]: o for o in payload["events"][0]["onsets"]}
    assert "channel_3" in onsets and onsets["channel_3"]["labelled"] is False
    assert payload["events"][0]["first_deviation"] == "channel_1"
    assert "context_channels" in payload["settings"]


def test_pcmci_on_window(mission_root):
    pytest.importorskip("tigramite")
    m = ESAMission(mission_root)
    d = diagnose_event(m, "id_1", pcmci=True, tau_max=3)
    assert isinstance(d.causal_edges, list)
    for e in d.causal_edges:
        assert {"source", "target", "lag", "strength", "p"} <= set(e)


# --------------------------------------------------------------------------- #
# DEC-016: calibrated thresholds, evidence ranking, chance and null baselines
# --------------------------------------------------------------------------- #


def _noisy_window(seed=1):
    """'noisy' is a quantised channel that blips every 15 min (incl. right at the
    search start); 'cause' steps at T-5 min. Mirrors EXP-008's failure mode."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2003-01-01", periods=6 * 120 + 120, freq="30s")
    t0 = idx[6 * 120]
    noisy = np.full(len(idx), 10.0)
    for start in range(1, len(idx) - 2, 30):  # 2-sample blip every 15 min
        noisy[start:start + 2] += 1.0
    cause = rng.normal(0, 1, len(idx))
    cause[idx >= t0 - pd.Timedelta(minutes=5)] += 25
    return pd.DataFrame({"noisy": noisy, "cause": cause}, index=idx), t0


def test_uncalibrated_noisy_channel_wins_by_time():
    win, t0 = _noisy_window()
    onsets = onset_order(win, t0, labelled=("cause",))
    assert onsets[0].channel == "noisy"  # the EXP-008 failure mode


def test_calibration_suppresses_noisy_channel():
    win, t0 = _noisy_window()
    onsets = onset_order(win, t0, labelled=("cause",), calibrate=True)
    first = onsets[0]
    assert first.channel == "cause"
    assert first.lead_seconds == pytest.approx(-300, abs=60)
    noisy = next(o for o in onsets if o.channel == "noisy")
    assert noisy.threshold > 4  # raised to its own normal noise level
    assert first.evidence > 1


def test_rank_by_evidence():
    win, t0 = _noisy_window()
    onsets = onset_order(win, t0, labelled=("cause",), rank="evidence")
    assert onsets[0].channel == "cause"
    with pytest.raises(ValueError):
        onset_order(win, t0, rank="bogus")


def test_summary_chance_and_rank(mission_root):
    m = ESAMission(mission_root)
    d = diagnose_event(m, "id_1", context_channels=["channel_3"])
    s = summarize_diagnoses([d])
    # both deviating channels are labelled -> chance of a labelled first pick = 1
    assert s["chance_expected_first_labelled"] == 1.0
    assert s["labelled_rank_median"] == 1.0
    assert s["labelled_in_top3"] == 1
    assert s["median_channels_deviating"] == 2.0


def test_search_lead_moves_the_search_window(mission_root):
    m = ESAMission(mission_root)
    d = diagnose_event(m, "id_1", search_lead=pd.Timedelta(hours=2), calibrate=True)
    assert d.first.channel == "channel_1"
    assert d.first.lead_seconds == pytest.approx(-600, abs=90)


def test_null_events_avoid_labels(mission_root):
    m = ESAMission(mission_root)
    nulls = null_events(m, 3, guard=pd.Timedelta(minutes=10), seed=4)
    labels = pd.read_csv(mission_root / "labels.csv")
    for ev in nulls:
        assert ev.category == "Null" and ev.channels == ()
        for _, row in labels.iterrows():
            s = pd.Timestamp(row["StartTime"]).tz_localize(None) if pd.Timestamp(row["StartTime"]).tzinfo else pd.Timestamp(row["StartTime"])
            e = pd.Timestamp(row["EndTime"])
            e = e.tz_localize(None) if e.tzinfo else e
            assert not (s <= ev.end + pd.Timedelta(minutes=10) and e >= ev.start - pd.Timedelta(minutes=10))


def test_cli_null_and_calibrate(mission_root, tmp_path):
    out = tmp_path / "null.json"
    main(["--root", str(mission_root), "--all", "--calibrate", "--rank", "evidence",
          "--search-lead", "1h", "--null", "2", "--null-guard", "5min", "--json", str(out)])
    payload = json.loads(out.read_text())
    assert payload["null"]["null_windows"] >= 1
    assert payload["events"][0]["first_deviation"] == "channel_1"
