"""Sensor failures of a simulated drone (EXP-060)."""

import numpy as np
import pytest

from src.chronoscope.spacecraft import drone_sensors as ds
from src.chronoscope.spacecraft import unexplained


def test_where_no_channel_stands_out_the_old_order_stays():
    rest, alone = np.array([2.0, 0.1]), np.array([0.5, 1.0])
    assert unexplained.order(rest, alone) is alone
    alone[1] = 1.4
    assert unexplained.order(rest, alone) is rest


def test_the_sensor_comes_from_the_name_of_the_log():
    names = {"GPS": "GPS", "RC": "RC", "Accelerometer": "Accelerometer", "Gyro": "Gyroscope", "Compass": "Compass", "Barometer": "Barometer"}
    assert {k: ds.kind_of(f"2022-07-26 06-46-30 ({k} Failure)") for k in names} == names
    assert ds.kind_of("2022-07-26 05-49-12 (No Failure)") == ""
    with pytest.raises(ValueError):
        ds.kind_of("2022-07-26 05-49-12 (Engine Failure)")


def test_a_failure_starts_when_a_setting_of_the_simulator_changes():
    start = [(0, "SIM_GPS_DISABLE", 0.0), (0, "MIS_TOTAL", 11.0)]
    assert ds.injected([*start, (5, "MIS_TOTAL", 0.0), (6, "SIM_GPS_DISABLE", 0.0), (9, "SIM_GPS_DISABLE", 1.0)]) == 9
    assert ds.injected(start) is None


def _save(folder, name, v, names, fails=None):
    np.savez_compressed(folder / f"{name}.npz", t=np.arange(len(v)) * ds.STEP, v=v, names=np.array(names), when=-1 if fails is None else fails * ds.STEP)


def test_earlier_flights_count_up_to_their_own_failure(tmp_path):
    rng = np.random.default_rng(0)
    names = ["GPS.Lat", "GPS.Status", "IMU.AccX", "IMU.GyrX", "BARO.Alt"]
    flights = [rng.normal(size=(2000, 5)) for _ in range(3)]
    flights[1][1500:, 2] = 1e6  # a failure in an earlier flight is not part of the past
    flights[2][1000:, 0] += 30
    _save(tmp_path, "2022-01-01 (No Failure)", flights[0], names)
    _save(tmp_path, "2022-01-02 (Accelerometer Failure)", flights[1], names, 1500)
    _save(tmp_path, "2022-01-03 (GPS Failure)", flights[2], names, 1000)
    out = ds.run(tmp_path, workers=1)
    gps = next(r for r in out["cases"] if r["kind"] == "GPS")
    assert (gps["flights"], gps["past"], gps["samples"]) == (2, 4500, ds.HALF_MINUTE)
    assert gps["fixed"]["first"] == gps["shipped"]["first"] == 1.0
    assert out["question 1"]["verdict"] == "PASS"
