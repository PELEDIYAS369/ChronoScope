"""EXP-064: a jump out of a calm spell, and the harness around the lake data."""

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.spacecraft import lake_sensors as s
from src.chronoscope.spacecraft.unexplained import CALM, out_of_calm, with_calm

N, EVENT = 6000, 12


def with_wild_days(jump: float) -> np.ndarray:
    rng = np.random.default_rng(0)
    v = rng.normal(0, 0.1, (N, 2))
    v[1000:1600, 0] = rng.normal(0, 30, 600)  # a storm in the past
    v[-EVENT + 2:, 0] += jump
    return v


def test_a_jump_out_of_a_calm_spell_stands_out_although_the_past_had_wilder_days():
    calm = out_of_calm(with_wild_days(5.0), N - EVENT, N, np.zeros(N, dtype=bool))
    assert calm[0] > 2 > calm[1]
    assert out_of_calm(with_wild_days(0.0), N - EVENT, N, np.zeros(N, dtype=bool))[0] < 1.5


def test_after_a_gap_nothing_is_called_calm():
    busy = np.zeros(N, dtype=bool)
    busy[N - EVENT - CALM:N - EVENT - 10] = True
    assert not out_of_calm(with_wild_days(5.0), N - EVENT, N, busy).any()
    assert not out_of_calm(np.random.default_rng(1).normal(size=(30, 2)), 20, 30, np.zeros(30, dtype=bool)).any()


def test_two_scores_that_agree_count_more_than_one_alone():
    x = with_calm(np.array([2.0, 2.0, 0.0]), np.array([2.0, 0.0, 2.0]))
    assert x[0] == 2.0 and x[1] == x[2] == 1.5


@pytest.mark.parametrize(("raw", "before", "name"), [
    ("wtr_surface", "", "Thermistor_surface"), ("wtr_4", "", "Thermistor_4"), ("doobs_5", "", "RDO_5"), ("dosat_5", "", None), ("doobs_1", "EXO", "EXODO_1"),
    ("Cond_9", "EXO", "EXOCond_9"), ("SpCond_9", "EXO", None), ("Lvl_psi", "EXO", "LvlPressure"), ("wtr_pt_13", "EXO", "LvlTemp"), ("EXO_battery", "EXO", None)])
def test_the_loggers_columns_are_named_like_the_sensors_in_the_notes(raw, before, name):
    assert s.sensor(raw, before) == name


def test_a_note_names_sensors_and_not_columns():
    order = ["Thermistor_1", "RDO_6", "RDOTemp_6", "EXOTemp_1", "EXOCond_1", "EXODO_1", "EXOPressure_1", "LvlPressure", "LvlTemp"]
    assert s.named("RDO_mgL_6", "RDOsat_percent_6", order) == ["RDO_6"]
    assert s.named("EXOCond_uScm_1.5", "EXOTDS_mgL_1.5", order) == ["EXOCond_1"]
    assert s.named("EXOTemp_C_1.5", "EXOWiper_V", order) == order[3:7]
    assert s.named("LvlPressure_psi_13", "LvlTemp_C_13", order) == order[7:]
    assert s.named("CO2_ppm_3", "NA", order) == []


def test_the_whole_way_on_invented_lakes(tmp_path):
    rng, n = np.random.default_rng(2), s.PAST + 2000
    index = pd.date_range("2020-01-01", periods=n, freq=s.STEP)
    for lake in s.LAKES:
        d = pd.DataFrame(rng.normal(size=(n, 9)).round(3), columns=[*(f"wtr_{k}" for k in range(1, 7)), "doobs_5", "EXO_wtr_1", "Cond_1"])
        if lake == "fcr":
            d.loc[s.PAST + 500, "doobs_5"] = 60.0
        d.insert(0, "TIMESTAMP", index.strftime("%Y-%m-%d %H:%M:%S"))
        d.to_csv(tmp_path / f"{lake}_1.csv", index=False)
        lines = ["Reservoir;Site;DataStream;TIMESTAMP_start;TIMESTAMP_end;start_parameter;end_parameter;flag;update_value;adjustment_code;notes"]
        if lake == "fcr":
            at = index[s.PAST + 500]
            lines += [f"FCR;50;CAT; {at - s.STEP / 2} EST; {at + s.STEP / 2} EST; RDO_mgL_5; RDOsat_percent_5;2;NA;NA; high; too high",
                      f"FCR;50;CAT; {at + pd.Timedelta('1h')} EST; {at + pd.Timedelta('2h')} EST; RDO_mgL_5; NA;2;NA;NA; the same trouble",
                      f"FCR;50;CAT; {at + pd.Timedelta('5D')} EST; {at + pd.Timedelta('5D')} EST; ThermistorTemp_C_1; NA;1;NA;NA; cleaned"]
        (tmp_path / f"{lake}_log.csv").write_text("\n".join(lines))
    assert s.count(tmp_path)["one sensor"] == {"fcr/RDO": 1}
    out = s.run(tmp_path, workers=1)
    assert out["failures"] == 1 and out["cases"][0]["named"] == ["fcr/RDO_5"] and out["first"]["new"] == 1.0
