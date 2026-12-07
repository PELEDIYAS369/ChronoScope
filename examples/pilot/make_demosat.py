"""Writes demosat.csv: 26 days of INVENTED telemetry with one invented fault (2026-01-25 14:00 UTC)."""

from pathlib import Path

import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
t = pd.date_range("2026-01-01", "2026-01-27", freq="10min", inclusive="left")
h = (t - t[0]).total_seconds().to_numpy() / 3600
orbit = np.sin(2 * np.pi * h / 1.55)
fault = (t >= "2026-01-25 14:00") & (t < "2026-01-25 16:00")


def noise(s):
    return rng.normal(scale=s, size=len(t))


df = pd.DataFrame({
    "batt_voltage": 7.6 + 0.25 * orbit + noise(0.03) - 0.9 * fault,
    "batt_temp": 12 + 4 * orbit + noise(0.4),
    "solar_current": np.clip(0.5 + 0.6 * orbit, 0, None) + noise(0.02),
    "obc_temp": 18 + 3 * np.sin(2 * np.pi * h / 24) + noise(0.5),
    "radio_temp": 22 + 2 * orbit + noise(0.6) + 25 * fault,
    "gyro_rate": noise(0.08),
}, index=t).round(3)
df["mode"] = np.where(fault, "SAFE", np.where(rng.random(len(t)) < 0.03, "DOWNLINK", "NOMINAL"))
df.to_csv(Path(__file__).with_name("demosat.csv"), index_label="time_utc", lineterminator="\n")
