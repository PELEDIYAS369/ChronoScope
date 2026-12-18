"""Orbits joined to the storm corpus (DEC-035): element sets, decay between epochs, Kp known at each epoch."""

import math

import pandas as pd
import pytest

from src.chronoscope.corpus import orbits as o


def omm(norad, epoch, mean_motion, *, ecc=0.0001, bstar=1e-4, name="SAT"):
    return {"NORAD_CAT_ID": norad, "OBJECT_NAME": name, "OBJECT_ID": "2022-010A", "EPOCH": epoch,
            "MEAN_MOTION": mean_motion, "ECCENTRICITY": ecc, "INCLINATION": 53.0, "BSTAR": bstar,
            "MEAN_MOTION_DOT": 1e-4, "MEAN_MOTION_DDOT": 0, "ELEMENT_SET_NO": 999, "REV_AT_EPOCH": 100}


def kp_table(start, values):
    ts = pd.date_range(start, periods=len(values), freq="3h", tz="UTC")
    return pd.DataFrame({"timestamp": ts, "kp": values})


class TestReadOmm:
    def test_iss_semi_major_axis_and_heights(self):
        # ISS element set from CelesTrak, 2026-12-17: about 412 x 422 km (Kepler's third law on the mean motion)
        df = o.read_omm([{"OBJECT_NAME": "ISS (ZARYA)", "OBJECT_ID": "1998-067A", "EPOCH": "2026-12-17T12:20:24.534240",
                          "MEAN_MOTION": 15.49907948, "ECCENTRICITY": 0.0006962, "INCLINATION": 51.6314,
                          "NORAD_CAT_ID": 25544, "BSTAR": 8.459e-5, "MEAN_MOTION_DOT": 4.36e-5,
                          "MEAN_MOTION_DDOT": 0}])
        row = df.iloc[0]
        assert row["semi_major_axis_km"] == pytest.approx(6795.1, abs=0.5)
        assert row["perigee_km"] == pytest.approx(412.3, abs=0.5)
        assert row["apogee_km"] == pytest.approx(421.7, abs=0.5)
        assert row["period_min"] == pytest.approx(92.9, abs=0.1)
        assert str(row["epoch"].tz) == "UTC"

    def test_strings_duplicates_and_bad_rows(self):
        rows = [omm("1", "2022-02-03T00:00:00", "15.9"), omm(1, "2022-02-03T00:00:00", 15.9),
                omm(2, "not a date", 15.0), omm(3, "2022-02-03T00:00:00", 0)]
        df = o.read_omm(rows)
        assert list(df["norad_id"]) == [1]

    def test_not_omm(self):
        with pytest.raises(ValueError):
            o.read_omm([{"name": "x"}])


class TestJoin:
    def test_epoch_uses_only_kp_known_by_then(self):
        # Kp 7 for 00-03 UT on day 2; an epoch at 02:00 must not see it (known only at 03:00).
        kp = kp_table("2022-02-01T00:00:00Z", [1] * 8 + [7] + [2] * 7)
        orbits = o.read_omm([omm(1, "2022-02-02T02:00:00", 15.9), omm(1, "2022-02-02T03:00:00", 15.9)])
        e = o.join_epochs(orbits, kp)
        assert e.loc[0, "kp_max"] == 1 and not e.loc[0, "storm_before_epoch"]
        assert e.loc[1, "kp_max"] == 7 and e.loc[1, "storm_before_epoch"] and e.loc[1, "kp_latest"] == 7
        assert e.loc[1, "kp_intervals"] == 8  # 24 h of 3-hour intervals
        assert e["kp_covered"].all()

    def test_decay_rate_and_storm_between_epochs(self):
        kp = kp_table("2022-02-01T00:00:00Z", [2] * 8 + [6, 6] + [2] * 14)
        # mean motion rises as the orbit shrinks: 15.90 -> 15.95 rev/day in one day
        orbits = o.read_omm([omm(1, "2022-02-02T00:00:00", 15.90), omm(1, "2022-02-03T00:00:00", 15.95),
                             omm(2, "2022-02-02T00:00:00", 15.0), omm(2, "2022-02-20T00:00:00", 15.0)])
        iv = o.join_intervals(orbits, kp, max_gap_days=10)
        assert len(iv) == 1  # satellite 2's pair is 18 days apart and is left out
        row = iv.iloc[0]
        a = lambda n: (o.MU_EARTH_KM3_S2 / (n * 2 * math.pi / 86400) ** 2) ** (1 / 3)
        assert row["decay_km_per_day"] == pytest.approx(a(15.95) - a(15.90), rel=1e-6)
        assert row["decay_km_per_day"] < 0
        assert row["kp_max"] == 6 and row["storm_fraction"] == pytest.approx(2 / 8)

    def test_build_writes_both_tables(self, tmp_path):
        kp = kp_table("2022-02-01T00:00:00Z", [2] * 24)
        orbits = o.read_omm([omm(1, "2022-02-02T12:00:00", 15.9), omm(1, "2022-02-03T12:00:00", 15.91)])
        summary = o.build(tmp_path, orbits, kp)
        assert summary["element_sets"] == 2 and summary["intervals"] == 1 and summary["with_kp_context"] == 2
        assert (tmp_path / o.EPOCHS_RELPATH).exists() and (tmp_path / o.INTERVALS_RELPATH).exists()

    def test_snapshot_round_trip(self, tmp_path):
        gp = o.read_omm([omm(1, "2022-02-02T12:00:00", 15.9)])
        o.snapshot(tmp_path, "test", gp=gp)
        o.snapshot(tmp_path, "test", gp=o.read_omm([omm(1, "2022-02-02T12:00:00", 15.9),
                                                     omm(1, "2022-02-03T12:00:00", 15.91)]))
        back = o.load_snapshots(tmp_path)
        assert len(back) == 2 and list(back["norad_id"]) == [1, 1]
        assert o.read_omm_like(back) is back
