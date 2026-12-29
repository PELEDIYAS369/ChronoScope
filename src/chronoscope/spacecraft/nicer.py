"""NICER, NASA's X-ray telescope on the International Space Station: its housekeeping from the public archive, shortened. Research code of EXP-076."""

from __future__ import annotations

import gzip
import io
import re
import warnings
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import jump_alerts as jumps
from src.chronoscope.spacecraft import space_alerts as whole

ZERO = pd.Timestamp("2014-01-01").timestamp()  # its clock starts here; leap seconds since (two) are left out
FINE = jumps.FINE

# Measured values: voltages, currents, temperatures, error counters, pointing errors, stars in view. No set points, no states and no count of
# photons from the sky, since these depend on the star that is looked at.
BOX = ("MPU_P33D_VOLT", "MPU_P5D_VOLT", "MPU_M5D_VOLT", "MPU_P33TEC_VOLT", "MPU_P33M_VOLT", "MPU_GNDD_VOLT", "MPU_HV_VOLT", "MPU_D_TEMP", "MPU_GNDA_VOLT", "MPU_M5A_VOLT",
       "MPU_P5A_VOLT", "MPU_P25R_VOLT", "MPU_P3R_VOLT", "MPU_A_TEMP", "MPU_PWRBRDG_TEMP", "MPU_BAD_CSUM", "MPU_INVALID_PKT", "MPU_INVALID_ID", "MPU_LOWMEM_FIFO", "MPU_LOWMEM_SCI")
DETECTOR = ("MPU_FPM_TEMP", "MPU_PID_TEMP", "MPU_HOTSIDE_TEMP", "MPU_TEC_I", "MPU_TEC_VOLT", "MPU_BIAS_VOLT")
POINTING = ("ST_VALID", "ST_OBJECTS", "ST_STARS", "ST_VIDEO_VDC", "ATT_ERR_AZ", "ATT_ERR_EL", "PPS_ERR_LOWPASS", "GPS_CONVERGED", "NUM_FPM_ON")


# --------------------------------------------------------------------------- #
# What its team wrote down (the page "NICER Significant Events" at heasarc.gsfc.nasa.gov/docs/nicer), universal time
# --------------------------------------------------------------------------- #

# Unexpected troubles on board: something failed, stopped or protected itself, and the log gives its begin. Entries on the same thing or less than
# six hours apart are one; an entry without an end lasts a day.
TROUBLES = """
2017-07-18 20:40|2017-07-18 21:01|detector box 3 went off
2017-11-04 13:56|2017-11-05 01:59|star tracker reset itself, safe mode
2017-12-15 21:58|2017-12-15 22:23|position solution diverged
2017-12-27 21:04|2017-12-27 21:37|position solution diverged
2018-03-05 19:59|2018-03-05 22:30|detector box 5 went off, overcurrent
2018-06-25 13:45|2018-06-25 14:35|safe mode
2018-07-24 18:14|2018-07-24 20:21|position solution diverged
2018-11-03 12:24|2018-11-03 17:22|computer reset itself, safe mode
2019-07-08 14:18|2019-07-23 21:11|detector box 2 gave wrong times
2019-07-22 01:12|2019-07-23 01:12|no GPS, safe mode
2019-09-20 10:54|2019-09-20 15:06|computer reset itself, safe mode
2019-11-12 02:30|2019-11-13 02:30|no GPS, safe mode
2020-01-26 05:18|2020-01-27 05:18|detector box 4 went off
2020-03-04 06:46|2020-03-04 12:56|no GPS, safe mode
2020-03-06 06:50|2020-03-06 07:28|no GPS, safe mode
2020-04-19 04:55|2020-04-19 05:24|no GPS, safe mode
2020-05-06 21:03|2020-05-06 21:27|no GPS, safe mode
2020-10-15 02:35|2020-10-16 02:35|motor overcurrent, safe mode
2020-10-30 12:49|2020-10-31 12:49|motor overcurrent, safe mode
2020-11-21 07:49|2020-11-21 10:28|computer reset itself
2020-12-28 02:46|2020-12-29 02:46|detector box 4 went off
2021-05-17 00:21|2021-05-17 13:51|no GPS, safe mode
2021-06-25 04:01|2021-06-25 05:55|no GPS, safe mode
2021-08-08 09:46|2021-08-08 10:40|detector box 5 went off
2021-08-27 04:32|2021-08-27 12:02|star tracker stuck
2021-09-16 23:12|2021-09-17 12:04|star tracker stuck
2021-11-30 22:38|2021-12-01 15:58|star tracker stuck
2022-02-05 21:58|2022-02-05 23:23|detector box 7 went off
2022-09-08 10:17|2022-09-08 12:15|detector box 4 went off
2022-10-30 11:08|2022-10-30 14:04|detector box 1 went off
2022-12-15 03:00|2022-12-15 18:03|star tracker diverged, safe mode
2023-01-03 03:32|2023-01-03 13:37|no GPS, safe mode
2023-01-04 10:53|2023-01-04 22:25|motor stuck, safe mode
2023-02-09 04:09|2023-02-09 13:56|star tracker stuck
2023-05-22 13:45|2023-05-23 13:45|light leak
2023-07-05 22:03|2023-07-06 13:16|star tracker stuck
2023-07-25 12:27|2023-07-25 15:55|star tracker stuck
2023-08-03 15:49|2023-08-03 16:47|no GPS, safe mode
2023-08-24 08:41|2023-08-24 09:10|no GPS, safe mode
2023-09-18 08:35|2023-09-18 09:13|position solution diverged
2023-10-03 06:24|2023-10-03 12:51|position solution diverged
2023-10-06 10:45|2023-10-06 13:48|position solution diverged
2023-10-08 11:10|2023-10-08 22:07|star tracker stuck, position solution diverged
2023-10-28 05:28|2023-10-28 06:26|no GPS, safe mode
2023-11-02 03:04|2023-11-02 03:50|no GPS, safe mode
2023-11-03 23:50|2023-11-04 00:07|no GPS, safe mode
2023-11-14 09:31|2023-11-14 14:08|star tracker stuck
2023-11-16 18:14|2023-11-16 18:41|no GPS, safe mode
2023-11-17 10:36|2023-11-17 14:39|star tracker stuck
2023-11-18 18:16|2023-11-18 18:35|no GPS, safe mode
2024-02-23 18:24|2024-02-26 14:59|star tracker stuck
2024-02-28 10:56|2024-02-28 13:50|star tracker stuck
2024-04-19 04:41|2024-04-19 12:30|no GPS, safe mode twice
2024-05-05 23:03|2024-05-06 21:39|star tracker stuck, position solution diverged
2024-05-08 09:37|2024-05-08 13:04|star tracker stuck
2024-06-02 01:34|2024-06-02 03:56|computer reset itself
2024-06-11 00:37|2024-06-11 01:00|star tracker stuck
2024-07-17 01:38|2024-07-17 14:57|star tracker stuck
2024-08-02 03:45|2024-08-02 09:44|star tracker stuck
2024-08-16 18:09|2024-08-16 18:19|star tracker stuck
2024-10-02 17:53|2024-10-02 18:54|star tracker stuck
2024-10-17 09:13|2024-10-17 09:36|star tracker stuck
2024-12-19 05:43|2024-12-19 06:08|star tracker stuck
2025-01-06 21:26|2025-01-06 22:13|star tracker stuck
2025-02-20 18:09|2025-02-20 19:47|detector box 7 went off
2025-03-27 21:37|2025-03-28 00:26|computer reset itself
2025-04-25 23:20|2025-04-25 23:54|motor overcurrent, safe mode
2025-05-23 14:04|2025-05-23 14:25|star tracker stuck
2025-06-16 20:48|2025-06-17 23:59|motor stuck
2025-07-04 06:27|2025-07-05 13:35|too hot, detector box 2 and then everything went off
"""
# Neither right nor wrong: planned work on the instrument (folded away, switched off, repaired or set anew), mistakes of people, troubles of the
# station it stands on, troubles whose begin the log does not give (the two days before they were noticed), and the time after its motor and its cooling had failed.
NEITHER = """
2017-07-31 15:40|2017-07-31 17:25
2017-11-18 20:49|2017-11-20 20:49
2017-12-04 17:17|2017-12-06 17:17
2018-01-07 17:35|2018-01-09 17:35
2018-01-16 15:19|2018-01-18 15:19
2018-02-20 19:14|2018-02-22 19:14
2018-03-23 19:32|2018-03-23 19:43
2018-04-08 15:50|2018-04-09 07:40
2018-04-17 13:40|2018-04-20 02:00
2018-05-16 09:02|2018-05-16 22:56
2018-07-21 00:00|2018-07-22 00:00
2018-08-29 09:45|2018-08-30 09:45
2018-11-19 14:49|2018-11-19 18:11
2019-01-02 23:45|2019-01-04 09:59
2019-02-02 14:15|2019-02-04 14:15
2019-02-21 16:28|2019-02-22 10:50
2019-04-08 09:47|2019-04-08 20:30
2019-04-11 12:42|2019-04-11 14:03
2019-04-24 13:26|2019-04-26 23:59
2019-04-29 12:00|2019-05-02 12:59
2019-06-13 11:00|2019-06-13 18:44
2019-06-18 11:47|2019-06-19 06:45
2019-08-28 09:08|2019-08-29 05:00
2019-09-07 17:36|2019-09-09 17:36
2019-09-24 00:51|2019-09-24 04:38
2019-10-13 03:15|2019-10-19 17:13
2019-11-08 12:47|2019-11-09 07:58
2019-11-09 12:17|2019-11-10 06:40
2019-11-10 12:17|2019-11-10 22:15
2019-11-11 12:09|2019-11-12 00:23
2019-11-15 10:41|2019-11-15 19:24
2019-11-22 10:26|2019-11-22 18:38
2019-12-02 10:10|2019-12-02 19:01
2020-01-04 20:14|2020-01-06 20:14
2020-01-14 14:31|2020-01-14 21:40
2020-01-25 10:05|2020-01-25 19:23
2020-03-16 12:35|2020-03-17 06:51
2020-03-17 12:37|2020-03-18 06:36
2020-03-18 13:07|2020-03-19 06:14
2020-03-19 19:02|2020-03-20 06:42
2020-07-18 14:37|2020-07-20 14:37
2020-07-22 17:21|2020-07-22 17:21
2020-07-23 17:22|2020-07-23 17:22
2020-07-23 20:29|2020-07-23 20:29
2020-07-27 12:57|2020-07-27 12:57
2020-07-27 16:30|2020-07-27 16:30
2020-07-31 19:14|2020-07-31 19:14
2020-07-31 20:19|2020-07-31 20:19
2020-08-07 12:34|2020-08-07 12:34
2020-08-07 13:25|2020-08-07 13:25
2020-08-14 14:57|2020-08-14 14:57
2020-08-14 15:02|2020-08-14 15:02
2020-08-21 14:30|2020-08-21 14:30
2020-08-21 14:40|2020-08-21 14:40
2020-08-28 15:15|2020-08-28 15:15
2020-08-28 15:31|2020-08-28 15:31
2020-09-01 12:23|2020-09-01 22:43
2020-09-01 21:49|2020-09-03 21:49
2020-09-04 20:26|2020-09-04 20:26
2020-09-14 16:28|2020-09-14 16:28
2020-09-14 16:38|2020-09-14 16:38
2020-09-21 16:03|2020-09-21 16:03
2020-09-21 16:12|2020-09-21 16:12
2020-09-28 13:49|2020-09-28 13:49
2020-09-28 13:58|2020-09-28 13:58
2020-10-05 16:08|2020-10-05 16:08
2020-10-05 16:12|2020-10-05 16:12
2020-10-12 15:45|2020-10-12 15:45
2020-10-12 15:46|2020-10-12 15:46
2020-10-19 16:47|2020-10-19 16:47
2020-10-19 16:55|2020-10-19 16:55
2020-10-26 14:27|2020-10-26 14:27
2020-10-26 14:29|2020-10-26 14:29
2020-11-02 13:47|2020-11-02 13:47
2020-11-02 13:49|2020-11-02 13:49
2020-11-05 03:52|2020-11-07 03:52
2020-11-09 16:24|2020-11-09 16:24
2020-11-09 16:28|2020-11-09 16:28
2020-11-14 14:17|2020-11-16 14:17
2020-11-16 14:24|2020-11-16 14:24
2020-11-23 16:39|2020-11-23 16:39
2020-11-23 16:42|2020-11-23 16:42
2020-11-25 00:10|2020-11-26 07:12
2020-11-27 14:06|2020-11-28 02:54
2020-12-07 19:49|2020-12-07 19:49
2020-12-07 19:53|2020-12-07 19:53
2020-12-12 09:40|2020-12-23 22:30
2021-01-26 14:22|2021-01-26 14:22
2021-02-02 14:20|2021-02-02 14:20
2021-02-09 07:30|2021-02-10 23:59
2021-02-12 09:06|2021-02-12 14:15
2021-02-12 14:15|2021-02-12 14:15
2021-02-16 16:58|2021-02-16 16:58
2021-02-16 16:58|2021-02-17 16:58
2021-03-05 18:18|2021-03-06 18:18
2021-04-20 05:15|2021-04-20 10:59
2021-04-21 13:21|2021-04-22 09:10
2021-04-22 13:04|2021-04-23 01:03
2021-04-23 13:14|2021-04-24 01:04
2021-04-24 13:05|2021-04-25 09:03
2021-04-26 13:23|2021-04-28 13:23
2021-05-05 13:15|2021-05-07 13:15
2021-05-17 14:10|2021-05-18 14:10
2021-07-29 16:34|2021-07-29 17:28
2021-08-11 16:22|2021-08-11 21:32
2021-09-21 18:43|2021-09-22 05:23
2021-09-22 18:47|2021-09-23 04:49
2021-09-28 11:20|2021-09-29 11:20
2021-10-15 08:45|2021-10-15 22:00
2021-12-26 12:45|2021-12-27 07:16
2021-12-27 12:42|2021-12-28 06:26
2021-12-28 13:05|2021-12-29 04:04
2022-06-08 14:45|2022-06-10 14:45
2022-07-31 12:20|2022-08-01 05:08
2022-08-01 12:20|2022-08-02 04:22
2022-08-02 12:18|2022-08-03 00:18
2022-11-02 15:16|2022-11-02 15:23
2022-11-05 15:56|2022-11-08 23:35
2022-12-03 07:00|2022-12-06 15:00
2023-01-24 18:07|2023-01-24 18:07
2023-01-31 17:12|2023-01-31 17:12
2023-02-19 14:24|2023-02-21 14:26
2023-02-26 00:55|2023-02-26 01:54
2023-03-27 10:54|2023-03-28 00:15
2023-03-28 20:48|2023-03-29 14:07
2023-04-01 11:59|2023-04-02 05:56
2023-04-02 11:55|2023-04-03 03:54
2023-04-03 11:59|2023-04-04 05:14
2023-05-31 21:19|2023-05-31 21:19
2023-05-31 22:10|2023-05-31 22:10
2023-05-31 23:19|2023-05-31 23:19
2023-06-01 00:29|2023-06-01 00:29
2023-06-01 14:00|2023-06-01 14:00
2023-06-01 15:40|2023-06-01 15:40
2023-06-01 20:34|2023-06-01 20:34
2023-06-02 14:55|2023-06-02 14:55
2023-06-06 19:36|2023-06-06 19:36
2023-07-24 15:40|2023-07-24 17:40
2023-08-01 08:19|2023-08-01 11:21
2023-08-08 05:23|2023-08-10 05:23
2023-09-25 12:13|2023-09-26 09:17
2023-09-26 12:34|2023-09-27 03:48
2023-09-27 12:51|2023-09-28 02:40
2023-10-09 16:58|2023-10-10 16:07
2023-12-01 19:50|2023-12-01 19:50
2023-12-01 19:50|2023-12-01 20:47
2023-12-04 16:50|2023-12-04 17:05
2024-03-19 11:49|2024-03-20 15:56
2024-03-26 09:58|2024-03-27 02:37
2024-03-29 12:11|2024-03-31 11:23
2024-04-01 12:10|2024-04-02 00:51
2024-05-01 20:47|2024-05-03 20:47
2024-11-16 21:19|2024-11-17 06:10
2024-11-17 11:45|2024-11-18 06:18
2024-11-18 11:34|2024-11-19 06:03
2024-11-20 03:03|2024-11-21 03:03
2025-01-16 16:05|2025-01-16 21:01
2025-01-16 19:15|2025-01-16 19:15
2025-01-17 16:36|2025-01-17 16:57
2025-01-20 17:41|2025-01-20 17:41
2025-01-24 20:27|2025-01-24 20:27
2025-02-28 18:01|2025-02-28 19:34
2025-02-28 18:18|2025-02-28 18:18
2025-03-04 16:15|2025-03-04 16:15
2025-03-11 14:07|2025-03-11 14:07
2025-03-11 18:01|2025-03-11 18:01
2025-03-11 18:32|2025-03-11 18:32
2025-03-12 16:05|2025-03-12 16:05
2025-03-12 16:18|2025-03-12 16:18
2025-03-12 16:40|2025-03-12 16:40
2025-03-24 16:26|2025-03-24 16:33
2025-04-28 12:21|2025-04-29 05:58
2025-04-29 12:34|2025-04-30 01:28
2025-06-05 14:51|2025-06-05 14:56
2025-06-06 13:24|2025-06-06 13:32
2025-06-10 16:13|2025-06-10 20:07
2025-06-13 14:38|2025-06-13 17:40
2025-07-01 16:00|2025-07-02 16:00
2025-07-05 13:35|2025-12-31 23:59
"""


def binned(t: np.ndarray, x: np.ndarray, width: float = FINE) -> tuple[np.ndarray, np.ndarray]:
    """(bin numbers, [mean, lowest, highest] of each bin and column); nan where a column has no value."""
    o = np.argsort(t, kind="stable")
    o = o[np.isfinite(t[o])]
    b, x = np.floor(t[o] / width).astype(np.int64), x[o]
    u, i = np.unique(b, return_index=True)
    ok = np.isfinite(x)
    n = np.add.reduceat(ok.astype(np.float32), i)
    with np.errstate(all="ignore"):
        mean = np.add.reduceat(np.where(ok, x, 0).astype(np.float64), i) / np.where(n > 0, n, np.nan)
    lo, hi = np.minimum.reduceat(np.where(ok, x, np.inf), i), np.maximum.reduceat(np.where(ok, x, -np.inf), i)
    return u, np.stack([mean, np.where(n > 0, lo, np.nan), np.where(n > 0, hi, np.nan)])


def _observation(job: tuple[str, Path]) -> str:
    from astropy.io import fits  # only needed to shorten the files

    prefix, root = job
    out = root / (prefix.strip("/").split("/")[-1] + ".npz")
    if out.exists():
        return out.stem
    found: dict[str, np.ndarray] = {}
    for key in jumps._listing(prefix, True):
        box = re.search(r"_0mpu(\d)\.hk(\.gz)?$", key)
        if not box and not re.search(r"/ni\d+\.mkf(\.gz)?$", key):
            continue
        raw = jumps._web(jumps.BUCKET + key)
        with fits.open(io.BytesIO(gzip.decompress(raw) if key.endswith(".gz") else raw)) as h, warnings.catch_warnings():
            warnings.simplefilter("ignore")
            e = h[1]
            if not e.header["NAXIS2"]:
                continue
            t, there = np.asarray(e.data["TIME"], float), set(e.columns.names)
            names, x = [], []
            for c in (BOX + DETECTOR if box else POINTING):
                if c in there:
                    y = np.asarray(e.data[c], np.float32)
                    y = y[:, None] if y.ndim == 1 else y
                    names += [(f"{box[1]}/" if box else "") + c.removeprefix("MPU_") + (f"_{k}" if y.shape[1] > 1 else "") for k in range(y.shape[1])]
                    x.append(y)
            u, m = binned(t, np.concatenate(x, 1))
            found |= {n: np.vstack([u, m[:, :, k]]) for k, n in enumerate(names)}
    axes: dict[bytes, str] = {}
    small = {}
    for c, a in found.items():
        n = axes.setdefault(a[0].tobytes(), str(len(axes)))
        small[f"t:{n}"], small[f"{n}|{c}"] = a[0].astype(np.int32), a[1:].astype(np.float32)
    part = out.with_suffix(".part")
    with part.open("wb") as h:
        np.savez_compressed(h, **small)
    part.rename(out)
    return out.stem


def _tried(job: tuple[str, Path]) -> str:
    try:
        return _observation(job)
    except Exception as e:  # noqa: BLE001 (one broken file must not stop the others)
        return f"FAILED {job[0]} {e!r}"[:200]


def get(root: Path, workers: int = 16) -> None:
    (root / "nicer/bins").mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as threads:
        jobs = [(p, root / "nicer/bins") for q in threads.map(jumps._listing, jumps._listing("nicer/data/obs/")) for p in q]
    with ProcessPoolExecutor(workers) as pool:
        for n, done in enumerate(pool.map(_tried, jobs, chunksize=4), 1):
            if n % 500 == 0 or done.startswith("FAILED"):
                print(n, "of", len(jobs), done, flush=True)


def _bins(path: Path) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Five-minute values of one observation as [mean, lowest, highest] of every 15 minutes."""
    out = {}
    with np.load(path) as z:
        groups: dict[str, list[str]] = {}
        for k in z.files:
            if not k.startswith("t:"):
                groups.setdefault(k.split("|", 1)[0], []).append(k)
        for n, keys in groups.items():
            u, i = np.unique(z["t:" + n] // (900 // FINE), return_index=True)
            x = np.stack([z[k] for k in keys])  # channel, [mean, lowest, highest], time
            ok = np.isfinite(x[:, 0])
            with np.errstate(all="ignore"):
                mean = np.add.reduceat(np.where(ok, x[:, 0], 0), i, 1) / np.add.reduceat(ok.astype(np.float32), i, 1)
            lo = np.fmin.reduceat(x[:, 1], i, 1)
            hi = np.fmax.reduceat(x[:, 2], i, 1)
            out |= {k.split("|", 1)[1]: (u, np.stack([mean[c], lo[c], hi[c]])) for c, k in enumerate(keys)}
    return out


def read(root: Path, workers: int = 3) -> tuple[pd.DataFrame, int]:
    begin, end = (int((pd.Timestamp(q).timestamp() - ZERO) // 900) for q in ("2017-06-01", "2025-09-01"))
    files = sorted((root / "nicer/bins").glob("*.npz"))
    names = [f"{b}/{c.removeprefix('MPU_')}" for b in range(7) for c in BOX] + [f"{b}/{c.removeprefix('MPU_')}_{k}" for b in range(7) for c in DETECTOR for k in range(8)] + list(POINTING)
    at = {k: i for i, k in enumerate(sorted(names))}
    table = root / "nicer/table.npy"
    if not table.exists():  # a quarter of an hour of reading, once
        v = np.full((3, end - begin, len(at)), np.nan, np.float32)
        with ProcessPoolExecutor(workers) as pool:
            for p in pool.map(_bins, files, chunksize=32):
                for k, (u, m) in p.items():
                    ok = (u >= begin) & (u < end) & np.isfinite(m[0])
                    if k in at and ok.any():  # two observations can share a quarter of an hour: the later one stays
                        v[:, u[ok] - begin, at[k]] = m[:, ok]
        np.save(root / "nicer/part.npy", v)
        (root / "nicer/part.npy").rename(table)
    v = np.load(table)
    index = pd.DatetimeIndex(pd.to_datetime(ZERO + 900.0 * np.arange(begin, end), unit="s"))
    some = np.flatnonzero(np.isfinite(v[0]).any(1))
    v, index = v[:, some[0]:some[-1] + 1], index[some[0]:some[-1] + 1]
    return whole.prepare(v, list(at), index)
