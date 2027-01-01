"""INTEGRAL, ESA's gamma-ray satellite, 2003 to 2009, as test data of EXP-078: what its control team wrote down, and its housekeeping. Not used by
the product.

Sources: the weekly "INTEGRAL Mission Reports" of the mission operations centre, numbers 36 to 368 (jemx-arc.space.dtu.dk/sb/MOC_Mission_Reports), and
the housekeeping of every pointing in the public archive (bucket nasa-heasarc, integral/data/scw).
"""

from __future__ import annotations

import gzip
import re
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import rxte

# Its on-board clock counts 2^20 a second. The line through the ground station's time correlation fits revolutions 86 to 1178 within four seconds;
# the minute by which Terrestrial Time is ahead of UT is taken off.
ZERO = pd.Timestamp("2000-01-01").timestamp()
OFFSET, DRIFT, AT, AHEAD = 88134064.23, 6.169e-7, 22112336.0, 64.0
REVOLUTIONS = range(85, 856)  # 27 June 2003 to October 2009: from the first complete summer to the last report

# Problem reports about the spacecraft (INT_SC numbers), in UT, by when the problem happened, not when the report was written. Something on board stopped,
# went wrong or changed by itself. Without an end in the report, a day; only the day known, the whole day. Several within six hours are one.
TROUBLES = """
2003-07-11 16:33|2003-07-12 16:33|radiation monitor reset
2003-07-19 00:00|2003-07-20 00:00|radiation monitor reset
2003-08-05 08:26|2003-08-05 13:00|radiation monitor reset; shield detector 57 of the spectrometer lost
2003-08-24 07:53|2003-08-24 10:30|radiation monitor reset
2003-09-10 00:25|2003-09-10 00:28|imager, histograms stopped
2003-09-12 03:26|2003-09-13 03:26|spectrometer, shield electronics out of limits
2003-11-03 07:29|2003-11-03 07:52|battery regulator 2 switched off
2003-12-06 00:00|2003-12-09 00:00|spectrometer, detector 2 lost
2003-12-09 22:06|2003-12-10 00:51|imager, high voltage of a shield module broke down
2003-12-26 00:00|2003-12-27 00:00|radiation monitor reset
2004-05-13 08:59|2004-05-14 08:59|radiation monitor reset
2004-05-16 18:05|2004-05-16 20:29|radiation monitor reset
2004-05-19 00:00|2004-05-20 00:00|radiation monitor, counter jumped
2004-06-02 09:59|2004-06-03 09:59|imager, computer failed
2004-06-09 13:27|2004-06-09 16:05|radiation monitor reset
2004-06-12 20:35|2004-06-12 22:38|radiation monitor reset
2004-06-20 16:11|2004-06-24 16:30|X-ray monitor, program not loaded after eclipse
2004-07-17 08:20|2004-07-18 09:11|spectrometer, detector 17 lost
2004-07-29 12:03|2004-07-29 13:55|star tracker given up; power units switched by themselves
2004-08-02 00:00|2004-08-03 00:00|spectrometer, pulse shape rates zero
2004-09-10 15:28|2004-09-10 15:56|radiation monitor reset
2004-09-14 09:11|2004-09-15 09:11|radiation monitor reset
2004-10-28 01:42|2004-10-28 03:58|radiation monitor reset
2004-11-06 01:50|2004-11-06 04:01|radiation monitor reset; X-ray monitor, computer reset
2004-11-11 04:33|2004-11-11 07:25|battery regulator 2 switched off
2004-11-14 04:45|2004-11-15 04:45|star tracker given up
2004-12-01 04:09|2004-12-01 05:25|radiation monitor reset
2004-12-08 04:17|2004-12-08 07:26|X-ray monitor, program not loaded after eclipse
2004-12-11 21:06|2004-12-11 21:48|radiation monitor reset; spectrometer, packets leaking
2004-12-19 03:56|2004-12-20 03:56|rate sensor switched off
2004-12-22 01:40|2004-12-23 01:40|star tracker, processor fault
2005-01-08 10:04|2005-01-08 23:08|safe mode
2005-01-12 02:06|2005-01-13 02:06|imager, computer reset
2005-01-30 23:12|2005-01-31 23:12|radiation monitor reset
2005-02-11 11:34|2005-02-11 12:05|radiation monitor reset
2005-03-04 06:24|2005-03-04 06:58|radiation monitor reset
2005-05-11 11:07|2005-05-12 11:07|radiation monitor reset
2005-05-17 07:50|2005-05-17 08:35|radiation monitor reset
2005-05-18 16:21|2005-05-19 16:21|X-ray monitor, program not loaded after eclipse
2005-06-05 01:58|2005-06-07 00:00|imager, program error
2005-06-15 15:49|2005-06-16 15:49|radiation monitor reset
2005-07-22 06:43|2005-07-22 08:47|imager, shield reset itself
2005-07-30 08:04|2005-07-31 08:04|radiation monitor reset; X-ray monitor needed a restart
2005-09-07 00:00|2005-09-08 00:00|radiation monitor reset
2005-09-14 02:45|2005-09-15 02:45|imager, high voltage of a shield module broke down
2005-09-20 00:45|2005-09-20 08:33|radiation monitor reset
2005-09-23 10:54|2005-09-23 13:00|X-ray monitor, electronics switched off
2005-10-03 09:11|2005-10-04 09:11|imager, high voltage of a shield module broke down
2005-11-14 04:16|2005-11-15 04:16|X-ray monitor, program not loaded after eclipse
2005-11-21 05:16|2005-11-21 11:59|radiation monitor reset
2005-12-01 08:36|2005-12-02 08:36|power to the pulse shape unit switched off
2005-12-14 00:00|2005-12-15 00:00|battery regulator 2 switched off
2006-01-01 18:08|2006-01-02 18:08|imager, high voltage of a shield module broke down
2006-01-29 06:06|2006-01-30 06:06|imager, high voltage of a shield module broke down
2006-01-31 23:11|2006-02-01 23:11|radiation monitor, dose jumped
2006-02-13 03:18|2006-02-14 03:18|radiation monitor, counter jumped
2006-03-05 21:33|2006-03-05 21:38|spectrometer, pulse shape rates zero
2006-03-21 00:04|2006-03-22 00:04|power group switched off
2006-03-22 22:35|2006-03-23 22:35|imager, high voltage of a shield module broke down
2006-04-09 18:39|2006-04-10 18:39|radiation monitor reset
2006-04-15 12:37|2006-04-15 13:30|gyroscope, self-test failed
2006-04-24 14:51|2006-04-25 14:51|imager, high voltage of a calibration module broke down
2006-04-30 00:00|2006-05-01 00:00|radiation monitor reset
2006-05-20 17:59|2006-05-21 02:36|imager, shield counts too low
2006-05-30 20:39|2006-05-31 13:17|remote terminal failed
2006-06-10 12:18|2006-06-10 15:05|radiation monitor reset
2006-06-19 00:43|2006-06-19 04:19|imager, shield counts too low
2006-07-09 15:41|2006-07-09 19:20|power units switched by themselves
2006-07-21 11:48|2006-07-22 11:48|spectrometer, a threshold changed by itself
2006-08-06 05:04|2006-08-06 08:14|imager, detector module 6 latched up
2006-08-16 18:07|2006-08-16 22:00|radiation monitor reset
2006-09-08 19:59|2006-09-09 07:20|radiation monitor reset
2006-09-10 15:41|2006-09-10 18:29|radiation monitor reset
2006-09-18 16:23|2006-09-18 17:27|radiation monitor reset
2006-09-29 05:46|2006-09-29 06:47|radiation monitor reset
2006-09-30 00:23|2006-10-01 00:23|spectrometer, start after the belts failed
2006-10-26 20:22|2006-10-27 20:22|X-ray monitor, program not loaded after eclipse
2006-10-29 03:04|2006-10-29 10:13|spectrometer, shield detector 81; battery regulators switched off
2006-10-31 02:18|2006-10-31 03:54|radiation monitor reset
2006-12-02 10:46|2006-12-02 11:52|radiation monitor reset
2006-12-02 17:20|2006-12-02 18:25|imager, high voltage of a shield module broke down
2006-12-07 23:49|2006-12-08 23:49|radiation monitor reset
2006-12-13 10:39|2006-12-13 11:50|radiation monitor reset
2006-12-16 17:54|2006-12-17 17:54|power regulator, several states changed by themselves
2006-12-19 02:43|2006-12-20 02:43|imager, shield counts too low
2006-12-27 10:38|2006-12-27 12:22|imager, detector module 4 latched up
2006-12-30 14:08|2006-12-30 14:52|radiation monitor reset
2007-01-04 23:20|2007-01-05 00:09|radiation monitor reset
2007-01-12 00:39|2007-01-13 00:39|radiation monitor reset
2007-02-08 12:37|2007-02-09 08:59|imager, detector module 6 latched up
2007-02-11 20:34|2007-02-12 20:34|radiation monitor reset
2007-03-03 04:00|2007-03-03 04:38|spectrometer, pulse shape rates zero
2007-03-25 01:34|2007-03-26 01:34|radiation monitor reset
2007-04-03 17:20|2007-04-03 23:44|battery regulators switched off; imager, high voltage broke down, detector module 8 latched up
2007-04-05 17:39|2007-04-06 01:56|imager, shield counts too low
2007-04-12 11:47|2007-04-13 11:47|radiation monitor reset
2007-04-25 13:30|2007-04-26 13:30|radiation monitor reset
2007-04-30 07:54|2007-04-30 19:52|X-ray monitor, program not loaded after eclipse; imager, shield electronics
2007-05-23 21:33|2007-05-24 21:33|radiation monitor reset
2007-06-14 12:09|2007-06-14 23:58|safe mode, a wheel lost its power; radiation monitor reset
2007-07-08 18:44|2007-07-09 18:44|radiation monitor reset
2007-07-26 13:32|2007-07-26 17:51|radiation monitor reset
2007-08-01 04:10|2007-08-02 04:10|spectrometer, start after the belts failed
2007-08-08 10:32|2007-08-08 16:05|spectrometer, computer reset
2007-08-11 07:52|2007-08-11 20:00|X-ray monitor, computer crashed; imager, high voltage of three shield modules broke down
2007-08-15 04:43|2007-08-15 06:41|radiation monitor reset
2007-08-17 15:02|2007-08-18 00:57|spectrometer, computer stopped
2007-08-23 16:08|2007-08-24 16:08|radiation monitor reset
2007-09-03 12:04|2007-09-04 12:04|X-ray monitor, program errors
2007-09-09 19:22|2007-09-10 19:22|X-ray monitor, program errors
2007-09-14 22:47|2007-09-15 22:47|radiation monitor reset; X-ray monitor, program errors
2007-10-06 23:58|2007-10-07 23:58|radiation monitor reset
2007-10-11 04:42|2007-10-12 04:42|imager, high voltage of two shield modules broke down
2007-11-01 19:20|2007-11-02 19:20|X-ray monitor, program not loaded after eclipse
2007-11-04 22:34|2007-11-05 22:34|radiation monitor reset
2007-11-23 04:58|2007-11-24 04:58|radiation monitor reset
2007-12-02 21:31|2007-12-03 21:31|battery regulators switched off
2007-12-11 20:20|2007-12-12 20:20|radiation monitor reset
2008-01-03 00:00|2008-01-04 00:00|radiation monitor reset
2008-01-09 21:45|2008-01-10 21:45|radiation monitor reset
2008-01-31 15:05|2008-01-31 16:03|radiation monitor reset
2008-03-20 00:00|2008-03-21 00:00|imager, high voltage of a calibration module broke down
2008-03-31 02:11|2008-04-01 02:11|imager, shield electronics crashed
2008-04-11 00:00|2008-04-12 00:00|on-board monitoring, wrong reaction at eclipse
2008-04-22 04:37|2008-04-22 09:37|power line of the thruster electronics switched off
2008-05-15 19:00|2008-05-16 19:00|radiation monitor reset
2008-05-25 16:50|2008-05-26 16:50|radiation monitor reset
2008-06-07 12:44|2008-06-08 12:44|radiation monitor reset
2008-06-20 09:05|2008-06-20 10:01|imager, high voltage of a shield module broke down
2008-06-28 14:15|2008-06-29 14:15|power line of the compressors switched on by itself
2008-07-01 03:25|2008-07-02 03:25|imager, detector electronics latched up
2008-08-17 00:00|2008-08-18 00:00|radiation monitor reset
2008-09-07 08:31|2008-09-08 08:31|radiation monitor reset
2008-09-22 20:27|2008-09-23 07:01|X-ray monitor, program not loaded after eclipse
2008-09-27 10:48|2008-09-28 10:48|radiation monitor reset
2008-09-28 19:46|2008-09-28 20:39|X-ray monitor, program not loaded after eclipse
2008-10-01 22:05|2008-10-01 23:45|X-ray monitor, program not loaded after eclipse
2008-10-04 15:07|2008-10-05 15:07|radiation monitor reset
2008-10-28 04:52|2008-10-29 04:52|imager, high voltage of a shield module broke down
2008-11-01 13:28|2008-11-02 13:28|radiation monitor reset
2009-01-27 16:31|2009-01-27 17:38|radiation monitor reset
2009-01-29 15:45|2009-01-29 18:17|radiation monitor, counts far too low
2009-02-17 06:23|2009-02-18 06:23|radiation monitor reset
2009-02-19 00:00|2009-02-21 00:00|spectrometer, detector 5 lost
2009-02-21 00:36|2009-02-22 00:36|optical camera, pointing lost
2009-03-28 18:24|2009-03-29 18:24|radiation monitor reset
2009-04-02 19:41|2009-04-02 20:11|imager, detector module 3 latched up
2009-04-07 06:24|2009-04-08 06:24|radiation monitor reset
2009-04-09 04:37|2009-04-10 04:37|radiation monitor reset
2009-04-29 14:59|2009-04-29 15:18|relay of the compressors did not switch
2009-05-05 07:49|2009-05-06 07:49|radiation monitor reset
2009-05-15 17:49|2009-05-16 17:49|radiation monitor reset
2009-05-25 09:53|2009-05-25 11:28|power group switched off, half of the imager lost
2009-06-01 20:56|2009-06-02 20:56|radiation monitor reset
2009-06-09 01:29|2009-06-10 01:29|radiation monitor reset
2009-06-13 09:31|2009-06-14 09:31|radiation monitor reset
2009-06-26 00:00|2009-06-26 00:42|imager, detector module 1 latched up
2009-07-21 15:56|2009-07-21 16:10|imager, high voltage of a shield module broke down
2009-08-23 04:09|2009-08-23 05:25|radiation monitor reset
2009-10-05 05:13|2009-10-05 05:44|heater group switched off
"""
MONITOR = re.compile(r"^radiation monitor reset$")  # the commonest trouble, for a look without it

# Neither right nor wrong. Problem reports whose time could not be found (the day of the report and the two before it), about programs, packets and
# commands with nothing wrong on board, and the known times of planned tests of the detectors ("annealing").
NEITHER = """
2003-07-14 00:00|2003-07-17 00:00
2003-07-29 00:00|2003-08-01 00:00
2003-08-30 00:00|2003-09-02 00:00
2003-11-11 23:27|2003-11-27 00:00
2003-11-16 00:00|2003-11-21 00:00
2004-04-24 00:00|2004-04-27 00:00
2004-07-05 00:00|2004-07-08 00:00
2004-08-30 00:00|2004-09-02 00:00
2004-09-06 00:00|2004-09-09 00:00
2004-09-13 00:00|2004-09-14 00:00
2004-11-16 00:00|2004-11-20 00:00
2004-11-27 00:00|2004-11-30 00:00
2005-03-17 00:00|2005-03-20 00:00
2005-03-28 00:00|2005-03-31 00:00
2005-11-09 00:00|2005-11-12 00:00
2005-12-03 00:00|2005-12-06 00:00
2006-01-24 00:00|2006-01-26 00:00
2007-02-10 00:00|2007-02-13 00:00
2007-03-06 00:00|2007-03-09 00:00
2007-07-28 00:00|2007-07-31 00:00
2007-09-11 00:00|2007-09-14 00:00
2007-11-13 00:00|2007-11-16 00:00
2007-11-25 00:00|2007-11-28 00:00
2008-02-02 00:00|2008-02-05 00:00
2008-02-16 00:00|2008-02-18 00:00
2008-02-27 00:00|2008-03-01 00:00
2008-05-26 00:00|2008-05-29 00:00
2008-10-12 00:00|2008-10-15 00:00
2009-03-30 00:00|2009-04-02 00:00
2009-06-27 00:00|2009-07-03 00:00
"""

# --------------------------------------------------------------------------- #
# Its housekeeping
# --------------------------------------------------------------------------- #

FILES = ("sc_hk", "spi_hk", "ibis_hk", "jmx1_hk", "jmx2_hk", "omc_hk", "sc_modes")
RARELY = re.compile("^SPI.*-480|-ORHK")  # tables sent once in half an hour: their measured values are left out
NOT = re.compile("^(SSC|PACK_TIME)$|TIME")
FEW = 12  # as many values as a status signal may show at all (EXP-077); here three days are read at once


def clock(x: np.ndarray) -> np.ndarray:
    """On-board time (four signed 16-bit words) as seconds since ZERO, UT."""
    w = x.astype(np.int64) + 32768
    s = (w[:, 0] * 2.0 ** 48 + w[:, 1] * 2.0 ** 32 + w[:, 2] * 2.0 ** 16 + w[:, 3]) / 2 ** 20
    return s + OFFSET + DRIFT * (s - AT) - AHEAD


def windows(revolution: int) -> list[str]:
    """Pointings and the times without a plan, the latest version of each. The short slews between them are left out."""
    at: dict[str, str] = {}
    for p in sorted(rxte.listing(f"integral/data/scw/{revolution:04d}/")):
        m = re.search(r"/(\d{11}[02])\.\d{3}/$", p)
        if m:
            at[m[1]] = p
    return list(at.values())


def _window(prefix: str) -> tuple[list[tuple[str, np.ndarray, list[str], np.ndarray]], list[tuple[str, np.ndarray, list[str], np.ndarray]]]:
    """Whole numbers and measured values of one window: (table, seconds, columns, rows)."""
    whole, real = [], []
    here = {k.rsplit("/", 1)[-1] for k in rxte.listing(prefix, True)}
    for f in FILES:
        if f + ".fits.gz" not in here:
            continue
        found = {e.name: e for e in rxte.tables(gzip.decompress(rxte.web(f"{rxte.BUCKET}{prefix}{f}.fits.gz")))}
        for name, e in found.items():
            if name.endswith("-HRW"):
                pair = found.get(name[:-3] + "CNV")
                if pair is None or pair.n != e.n:
                    continue
                t, skip = clock(pair.raw("OB_TIME")), set(pair.columns)
            elif "OB_TIME" in e.columns:
                t, skip = clock(e.raw("OB_TIME")), set()
            else:
                continue
            tag = name.replace(".", "").rsplit("-", 1)[0]
            q = [k for k, c in e.columns.items() if c[0] in "BIJL" and c[1] == 1 and k not in skip and not NOT.search(k)]
            if q:
                whole.append((tag, t, q, np.concatenate([e.raw(k) for k in q], 1).astype(np.int32)))
            q = [k for k, c in e.columns.items() if c[:2] == ("E", 1)]
            if q and not RARELY.search(name):
                real.append((tag, t, q, np.concatenate([e.raw(k) for k in q], 1).astype(np.float32)))
    return whole, real


def _joined(parts: list[tuple[str, np.ndarray, list[str], np.ndarray]]) -> dict[str, tuple[np.ndarray, list[str], np.ndarray]]:
    """All windows of one table, in order of time. A window with other columns than the first is left out."""
    out = {}
    for tag in dict.fromkeys(p[0] for p in parts):
        same = [p for p in parts if p[0] == tag]
        same = [p for p in same if p[2] == same[0][2]]
        t, x = np.concatenate([p[1] for p in same]), np.concatenate([p[3] for p in same])
        o = np.argsort(t, kind="stable")
        o = o[(t[o] > 0) & (t[o] < 2 ** 30)]
        if len(o):
            out[tag] = (t[o], same[0][2], x[o])
    return out


def _measured(t: np.ndarray, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mean, lowest and highest value of every quarter of an hour."""
    u, i = np.unique(np.floor(t / 900).astype(np.int64), return_index=True)
    good = np.isfinite(x) & (np.abs(x) < 1e30)
    n = np.add.reduceat(good.astype(np.float32), i)
    with np.errstate(all="ignore"):
        m = np.stack([np.add.reduceat(np.where(good, x, 0), i) / n, np.minimum.reduceat(np.where(good, x, np.inf), i), np.maximum.reduceat(np.where(good, x, -np.inf), i)])
    m[:, n == 0] = np.nan
    return u, m


def _revolution(job: tuple[int, Path]) -> str:
    revolution, root = job
    out = root / f"{revolution:04d}.npz"
    if out.exists():
        return ""
    with ThreadPoolExecutor(16) as threads:
        got = list(threads.map(_window, windows(revolution)))
    names: list[str] = []
    rows, many, small = [], [], {}
    for tag, (t, cols, x) in _joined([p for w, _ in got for p in w]).items():
        b = np.floor(t / 900).astype(np.int64)
        small["b:" + tag] = np.unique(b)
        for c, r in zip(cols, rxte.runs(b, x, FEW)):
            if r is None:
                many.append(len(names))
            else:
                rows += [(len(names), *z) for z in r]
            names.append(f"{tag}/{c}")
    for tag, (t, cols, x) in _joined([p for _, r in got for p in r]).items():
        u, m = _measured(t, x)
        small |= {"u:" + tag: u, "c:" + tag: np.array(cols, "U"), "v:" + tag: m}
    if not names:
        return f"no housekeeping in revolution {revolution}"
    part = out.with_suffix(".part")
    with part.open("wb") as h:
        np.savez_compressed(h, lab=np.array(names, "U"), rows=np.array(rows, np.int64).reshape(-1, 4), many=np.array(many, np.int32), **small)
    part.rename(out)
    return ""


def get(root: Path, workers: int = 4) -> None:
    """The housekeeping of all revolutions, shortened. Can be stopped and started again."""
    (root / "integral").mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(workers) as pool:
        for n, r in enumerate(pool.map(_revolution, [(k, root / "integral") for k in REVOLUTIONS]), 1):
            if r or n % 20 == 0:
                print(n, "of", len(REVOLUTIONS), r, flush=True)


def files(root: Path) -> list[Path]:
    return sorted((root / "integral").glob("*.npz"))


def read(root: Path) -> tuple[pd.DataFrame, int]:
    """The measured values as one table, as in EXP-074 to EXP-077."""
    return rxte.joined(files(root), ZERO, "2003-06-01", "2009-11-01")
