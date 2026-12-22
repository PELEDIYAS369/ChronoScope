"""EXP-039's loader, weeks and scoring, on made-up stations."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import heating as h

T = pd.Timestamp


def _write(root, days=260, fault_day=250):
    (root / "operational_data").mkdir(parents=True)
    t = pd.date_range("2020-01-01", periods=days * 144, freq="10min")
    rng = np.random.default_rng(1)
    x = pd.DataFrame({c: 50 + rng.normal(size=len(t)) for c in
                      ("s_dhw_supply_temperature", "s_hc1_supply_temperature", "p_net_supply_temperature")}, index=t)
    x["p_net_meter_energy"] = np.arange(len(t))
    report = t[0] + fault_day * h.DAY
    x.loc[report - pd.Timedelta(hours=12):report, "s_dhw_supply_temperature"] = 10
    x.to_csv(root / "operational_data" / "substation_1.csv", sep=";", index_label="timestamp")
    (root / "faults.csv").write_text(
        "Event ID;substation ID;Report date;Problem EN;Possible anomaly start;Training start;Training end;efd_possible\n"
        f"1;1;{report};no DHW;;{t[0]};;True\n2;1;{report};no heat;;;;False\n")
    (root / "normal_events.csv").write_text("Event ID;substation ID;Event start;Event end;Training start;Training end\n"
                                            f"3;1;{t[0] + 200 * h.DAY};{t[0] + 207 * h.DAY};{t[0]};{t[0] + 200 * h.DAY}\n")
    (root / "disturbances.csv").write_text(f"substation ID;Event start;type\n1;{report};fault\n")
    return report


def test_a_cold_hot_water_tank_is_found_and_named(tmp_path):
    report = _write(tmp_path)
    result, rows = h.run(tmp_path, processes=1)
    fault = next(r for r in rows if r["kind"] == "fault")
    assert fault["end"] == report and fault["channels"] == ["s_dhw_supply_temperature"] and fault["pointed"] == fault["missed"] == "water"
    assert result["alert"]["fault"] == [1, 1] and result["alert"]["picked"] == [0, 1] and result["alert"]["ordinary"] == [0, 2]
    assert result["report"]["water"] == [1, 1] and result["report"]["heating"] == [0, 0] and not result["B"]


@pytest.mark.parametrize("text, missed", [("no DHW", "water"), ("no heat", "heating"), ("not enough heat", "heating"),
                                          ("no heat and no DHW", None), ("leakage", None), ("no hot water", "water"), (np.nan, None)])
def test_complaint(text, missed):
    assert h.complaint(text) == missed


def test_a_fault_visible_for_long_is_judged_on_its_first_week():
    f = pd.DataFrame({"Event ID": [1, 2], "station": 1, "Report date": T("2020-06-30"), "Problem EN": "no heat", "efd_possible": True,
                      "Possible anomaly start": [T("2020-05-01"), T("2020-06-28")], "Training start": T("2019-01-01"),
                      "Training end": [T("2020-04-01"), T("2020-06-29")]})
    a, b = h.fault_weeks(f)
    assert (a["start"], a["end"], a["to"]) == (T("2020-05-01"), T("2020-05-08"), T("2020-04-01"))
    assert (b["start"], b["end"], b["to"]) == (T("2020-06-23"), T("2020-06-30"), T("2020-06-16"))  # never closer than 14 days


def test_ordinary_weeks_stay_away_from_listed_work():
    first, listed = T("2020-01-01"), pd.Series([T("2020-07-10")])
    weeks = h.ordinary_weeks(1, first, T("2020-09-10"), listed)
    assert [w["start"] for w in weeks] == [T("2020-07-27"), T("2020-08-24")]  # day 180 is 29 June, 11 days before the listed work
    assert all(w["to"] == w["start"] - h.WEEK for w in weeks)


def test_pointed_needs_both_parts():
    assert h.pointed([("p_net_flow", 9.0), ("s_hc1_x", 3.0), ("s_dhw_x", 1.0)]) == "heating"
    assert h.pointed([("s_hc1_x", 3.0)]) is None and h.pointed("not enough history") is None


def test_balanced_counts_both_parts_equally():
    rows = [{"missed": "water", "pointed": "water"}] + [{"missed": "heating", "pointed": p} for p in ("water", "water", "water", "heating")]
    assert h.balanced(rows) == pytest.approx((1 + 0.25) / 2)
    assert np.isnan(h.balanced(rows[1:]))


def test_matched_weeks_have_the_same_length_of_history_and_no_work_nearby(monkeypatch):
    x = pd.DataFrame({"a": 1.0}, index=pd.date_range("2018-01-01", "2020-12-31", freq="6h"))
    seen = []
    monkeypatch.setattr(h, "judge", lambda x, w, reports: seen.append(w) or {"samples": 1008, "past_days": 100, "alert": True, "plain": False})
    fault = {"id": 7, "from": T("2020-02-20"), "to": T("2020-06-01"), "start": T("2020-06-08"), "end": T("2020-06-15"), "past_days": 100}
    rows = h.like(x, 1, [fault], pd.Series([T("2020-06-15")]), pd.Series([], dtype="datetime64[ns]"))
    assert [w["end"].date().isoformat() for w in seen[:4]] == ["2018-06-01", "2018-06-15", "2018-06-29", "2018-07-13"]
    assert all(w["to"] - w["from"] == T("2020-06-01") - T("2020-02-20") and w["start"] - w["to"] == h.WEEK for w in seen)
    assert {w["end"].year for w in seen} == {2018, 2019, 2020} and len(rows) == len(seen) == 12  # two of 2020's are too close to the report
    assert rows[0] == {"fault": 7, "station": 1, "alert": True, "plain": False}
