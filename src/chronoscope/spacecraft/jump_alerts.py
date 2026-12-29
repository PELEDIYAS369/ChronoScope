"""Research code of EXP-075: one live alert for a whole spacecraft that counts how far its channels jump, and sets its own level. Not used by
the product.

Three signs, each as how seldom any earlier day reached it:
  far        the mean, over the six channels that jumped furthest in the last hour, of the logarithm of their distance from everything before, in
             standard deviations. A jump counts when it is half as far again as anything the channel did in the three days before;
  together   how the change of all channels over eight hours compares with how they usually move together (EXP-074);
  weak signs the largest weighted sum of weak signs of any channel (EXP-073).
They are added as squares. The level is set every week from the past year alone: the lowest one that would have sent at most one message a month.

    python -m src.chronoscope.spacecraft.jump_alerts --get ROOT          Suzaku's housekeeping, shortened (about an hour)
    python -m src.chronoscope.spacecraft.jump_alerts --count ROOT        channels and troubles of the test, nothing scored
    python -m src.chronoscope.spacecraft.jump_alerts --test ROOT --json F    the test, once
"""

from __future__ import annotations

import argparse
import gzip
import http.client
import io
import json
import re
import time
import urllib.parse
import urllib.request
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import maximum_filter1d

from src.chronoscope.spacecraft import space_alerts as whole
from src.chronoscope.spacecraft import weighted_signs as signs

DAY, START = signs.DAY, signs.START
MONTH, YEAR, WEEK = 30.4, 365, 7 * DAY
HOUR, FURTHEST, NEWER = 4, 6, 1.5
CALM = DAY  # after a message, a day below the level before the next one
A_MONTH, FEWEST_DAYS, FIRST_LEVEL = 1.0, 60, 1.5
LEVELS = np.r_[np.arange(0.3, 3.01, 0.1), 3.5, 4.0]


# --------------------------------------------------------------------------- #
# The rule
# --------------------------------------------------------------------------- #


def furthest(far: np.ndarray) -> np.ndarray:
    """The mean logarithm of the FURTHEST largest new distances within the last hour."""
    new = np.zeros(far.shape, np.float32)
    for c in range(far.shape[1]):
        x = np.nan_to_num(far[:, c], posinf=1e9).astype(np.float32)
        before = np.r_[0, maximum_filter1d(x, whole.QUIET, origin=(whole.QUIET - 1) // 2, mode="constant")[:-1]]
        new[:, c] = np.where(x > NEWER * before, x, 0)
    top = new.copy()
    for k in range(1, HOUR):
        top[k:] = np.maximum(top[k:], new[:-k])
    k = min(FURTHEST, top.shape[1])
    return np.log10(np.maximum(-np.partition(-top, range(k), 1)[:, :k], 1)).mean(1)


def rarity(x: np.ndarray, there: np.ndarray) -> np.ndarray:
    """-log10 of the share of earlier days that reached each sample; 0 where there is nothing."""
    y = np.where(there & np.isfinite(x), x, np.nan).astype(float)
    y[:START] = np.nan
    t, out = np.flatnonzero(np.isfinite(y)), np.zeros(len(y))
    out[t] = signs._ever(y, t, True)
    out[np.nan_to_num(y) <= 0] = 0
    return out


def strength(s: dict[str, np.ndarray], there: np.ndarray) -> np.ndarray:
    parts = (rarity(furthest(s["far"]), there), s["together"], rarity(s["top"], there))
    return np.sqrt(sum(p.astype(np.float32) ** 2 for p in parts))


def begins(high: np.ndarray, level: float, calm: int = CALM) -> np.ndarray:
    out = np.zeros(len(high), bool)
    t = np.flatnonzero(high >= level)
    out[t[np.diff(t, prepend=-(10 ** 9)) > calm]] = True
    return out


def tuned(high: np.ndarray, t: np.ndarray, there: np.ndarray, a_month: float = A_MONTH) -> tuple[np.ndarray, np.ndarray]:
    """(when there is a message, the level of every week). Only messages from before a week decide about its level."""
    on = [begins(high, level) for level in LEVELS]
    for o in on:
        o[:START] = False
    told, days = [whole.messages(o, t) for o in on], np.cumsum(there) / DAY
    out, levels = np.zeros(len(high), bool), []
    for a in range(START, len(high), WEEK):
        b = max(START, a - YEAR * DAY)
        span, k = days[a] - days[b], int(np.argmin(np.abs(LEVELS - FIRST_LEVEL)))
        if span >= FEWEST_DAYS:
            k = len(LEVELS) - 1
            while k and np.searchsorted(told[k - 1], t[a]) - np.searchsorted(told[k - 1], t[b]) <= a_month * span / MONTH:
                k -= 1
        levels.append(LEVELS[k])
        out[a:a + WEEK] = on[k][a:a + WEEK]
    return out, np.array(levels)


# --------------------------------------------------------------------------- #
# Suzaku: what its team wrote down (www-xray.isas.jaxa.jp/suzaku/log: operation, xis, hxd), in UT
# --------------------------------------------------------------------------- #

# begin, end, what. Without a time in the log, the whole day. Entries less than six hours apart about the same thing are one trouble.
TROUBLES = """
2005-12-14 12:23|2005-12-15 23:40|safe hold, angular momentum
2006-02-02 12:42|2006-02-02 19:50|camera halted, program error
2006-02-22 00:00|2006-02-23 00:00|attitude error 63
2006-03-19 00:00|2006-03-21 00:00|attitude error 63
2006-03-25 10:38|2006-03-27 22:40|safe hold, particles in the sun sensor
2006-04-10 04:55|2006-04-10 10:27|recorder stopped
2006-04-12 21:56|2006-04-13 13:48|recorder stopped
2006-05-24 10:00|2006-05-29 16:40|noisy detector W01
2006-08-01 03:15|2006-08-02 05:35|star tracker, particles
2006-08-09 23:41|2006-08-11 02:07|star tracker, safe hold
2006-09-08 00:00|2006-09-09 00:00|attitude error 63
2006-09-20 00:00|2006-09-21 00:00|noisy detector W10
2006-11-09 01:04|2006-11-10 01:04|camera 2 lost
2006-11-18 08:43|2006-11-21 00:33|safe hold, wrong attitude parameter
2007-03-05 00:00|2007-03-06 00:00|attitude error 63
2007-06-01 00:00|2007-06-02 00:00|attitude error 63
2007-07-01 06:23|2007-07-02 13:45|recorder protection error
2007-07-28 00:00|2007-07-29 00:00|noisy detector W10
2007-12-08 04:48|2007-12-12 00:30|camera 0, flipped bit
2008-01-30 18:55|2008-02-06 04:50|camera processor failed
2009-05-10 11:13|2009-05-12 14:15|safe hold, wheel too fast
2009-06-16 22:27|2009-06-17 18:27|angular momentum error
2009-06-23 02:00|2009-06-24 02:00|camera 0 damaged
2009-06-27 17:27|2009-07-01 18:09|detector computer halted
2009-07-06 10:37|2009-07-07 05:27|wrong dark frames
2009-08-28 03:27|2009-08-28 09:52|angular momentum error
2009-08-29 00:16|2009-08-29 08:09|angular momentum error
2009-09-08 06:45|2009-09-09 02:40|angular momentum error
2009-09-09 23:11|2009-09-10 03:01|angular momentum error
2009-09-13 00:20|2009-09-13 18:45|noisy detector W01
2009-09-15 18:05|2009-09-16 07:18|angular momentum error
2009-10-12 04:00|2009-10-14 12:10|camera 0 did not start again
2009-10-13 17:38|2009-10-14 11:29|angular momentum error
2009-11-03 09:15|2009-11-03 21:14|angular momentum error
2009-11-19 15:59|2009-11-19 16:10|angular momentum error
2009-11-28 15:50|2009-11-29 23:03|angular momentum error
2009-12-07 21:00|2009-12-08 07:05|angular momentum error
2009-12-14 14:00|2009-12-15 01:45|angular momentum error
2009-12-18 00:00|2009-12-19 00:00|camera 1 anomaly
2010-04-08 00:18|2010-04-09 00:16|data handling stopped
2010-06-07 11:39|2010-06-07 20:03|wrong dark frames
2010-09-29 05:40|2010-10-02 05:32|star tracker, faint stars
2011-03-09 02:15|2011-03-11 03:10|camera processor halted
2012-01-22 00:00|2012-01-24 00:00|star tracker failure
2012-01-24 01:27|2012-01-31 10:02|low voltage, safe hold
2012-04-22 00:00|2012-04-27 09:20|noisy detector W10
2012-07-31 00:00|2012-08-02 00:00|star tracker failure
2012-08-11 00:00|2012-08-14 00:00|star tracker failure
2013-04-25 09:00|2013-04-27 02:10|recorder did not answer
2013-07-02 07:15|2013-07-02 16:45|star tracker failure
2013-07-27 10:14|2013-07-29 09:33|star tracker failure
2013-07-30 15:39|2013-07-31 09:46|star tracker failure
2013-08-15 04:02|2013-08-15 10:14|star tracker failure
2013-08-16 19:25|2013-08-18 12:00|star tracker failure
2013-08-29 21:19|2013-08-31 23:07|star tracker failure
2013-10-06 17:33|2013-10-09 21:35|camera telemetry lost
2013-10-12 18:20|2013-10-14 17:40|camera 0 corrupted
2013-12-17 08:39|2013-12-19 12:04|star tracker failure
2013-12-25 18:55|2013-12-26 14:30|star tracker failure
2013-12-31 01:30|2014-01-03 15:30|star tracker failure
2014-01-06 11:03|2014-01-06 15:52|star tracker failure
2014-01-09 18:39|2014-01-10 18:39|low voltage, safe hold
2014-01-13 00:00|2014-01-24 00:00|low voltage, many times
2014-03-16 09:10|2014-03-21 02:15|star tracker failure
2014-04-28 22:01|2014-04-30 15:05|star tracker failure
2014-05-15 20:26|2014-05-16 20:26|low voltage, safe hold
2014-07-01 05:10|2014-07-03 10:54|two cameras went off
2014-08-20 00:00|2014-08-25 00:00|star tracker failure
2014-08-28 04:27|2014-08-29 04:27|low voltage, safe hold
2014-09-04 00:11|2014-09-05 00:11|low voltage, safe hold
2014-11-27 21:17|2014-11-28 09:10|cameras went off
2014-12-24 08:16|2014-12-27 17:00|low voltage
2015-01-03 07:59|2015-01-04 07:59|low voltage, safe hold
2015-01-10 20:55|2015-01-11 20:55|low voltage, safe hold
2015-01-30 18:20|2015-02-03 21:13|two cameras went off
2015-03-05 18:31|2015-03-12 03:14|two cameras went off
2015-05-26 14:48|2015-05-27 14:48|low voltage
"""
# Neither right nor wrong: planned work, mistakes in the plan of an observation, solar flares, and a time without housekeeping.
NEITHER = """
2005-12-30 12:19|2006-01-04 12:45
2006-03-29 20:13|2006-03-29 23:11
2006-07-31 23:40|2006-08-01 03:20
2006-09-06 05:20|2006-09-06 13:20
2006-10-03 23:35|2006-10-04 23:30
2006-11-17 02:20|2006-11-17 04:05
2006-11-22 11:03|2006-11-23 02:10
2006-12-05 10:25|2006-12-05 10:35
2006-12-06 19:20|2006-12-06 19:30
2006-12-13 03:50|2006-12-13 04:04
2006-12-30 05:04|2007-01-04 03:16
2007-02-20 04:11|2007-02-21 02:34
2007-04-10 00:00|2007-04-11 00:00
2007-07-30 16:45|2007-07-31 16:50
2007-08-29 06:10|2007-08-30 02:33
2008-02-22 11:40|2008-02-22 20:30
2009-11-29 10:00|2009-12-04 10:32
2009-12-18 03:21|2009-12-18 03:21
2010-06-15 00:00|2010-06-16 00:00
2011-07-22 00:00|2011-08-10 00:00
2011-09-14 10:09|2011-09-15 10:50
2011-10-15 02:10|2011-10-15 13:04
2012-04-27 09:20|2012-04-27 11:03
2012-06-08 19:45|2012-06-09 14:46
2012-06-25 06:40|2012-06-25 08:20
2012-07-11 21:00|2012-07-14 03:45
2012-07-23 20:05|2012-07-23 23:22
2014-01-22 00:00|2014-01-23 00:00
2014-02-22 00:00|2014-02-23 00:00
2014-03-26 00:00|2014-03-27 00:00
2014-06-18 20:30|2014-06-19 07:40
2014-06-20 00:52|2014-06-20 07:30
2015-01-05 00:00|2015-01-06 00:00
"""

# A temperature of one camera that the housekeeping gave wrongly, mostly for one orbit (begin + minutes). There are twice as many as other troubles,
# and nothing on board stopped, so they are counted for themselves; a message at such a time is not wrong.
READINGS = """
2005-09-04T04:55+644 2005-10-04T08:24+105 2005-11-22T14:33+735 2005-11-27T01:04+102 2006-01-05T05:49+102 2006-02-17T13:56+101 2006-03-10T05:06+39
2006-04-20T13:05+96 2006-05-11T16:27+103 2006-05-11T18:09+102 2006-06-07T05:48+103 2006-06-16T02:16+101 2006-06-29T05:09+640 2006-07-23T11:59+100
2006-09-21T07:41+100 2006-10-27T08:58+102 2006-11-07T07:38+1447 2006-11-09T01:56+101 2006-11-20T17:12+102 2006-12-05T15:13+101 2007-01-10T18:06+102
2007-03-05T03:12+635 2007-04-08T06:13+100 2007-04-08T21:45+104 2007-06-22T10:06+102 2007-07-20T02:40+99 2007-08-17T16:25+15741 2007-10-08T11:24+99
2007-10-29T07:18+638 2007-11-05T21:08+100 2007-12-19T23:40+99 2007-12-23T02:53+96 2008-04-21T14:05+101 2008-08-01T05:05+100 2008-09-10T07:36+102
2008-09-18T15:43+630 2008-10-27T09:55+102 2008-12-06T19:12+99 2009-02-18T02:03+101 2009-04-13T05:46+100 2009-05-18T08:22+102 2010-01-12T12:22+102
2010-01-27T05:07+102 2010-02-02T08:16+99 2010-02-18T04:11+638 2010-02-25T12:53+102 2010-03-04T14:21+101 2010-03-13T05:36+100 2010-03-23T11:50+636
2010-04-05T20:19+102 2010-05-07T09:01+100 2010-05-23T03:21+97 2010-06-01T13:30+102 2010-06-09T19:55+95 2010-06-18T14:32+98 2010-07-19T23:50+97
2010-07-23T13:37+101 2010-07-23T18:41+100 2010-08-05T04:41+102 2010-08-06T08:03+102 2010-09-07T15:36+102 2010-09-12T10:20+102 2010-09-18T08:25+103
2010-09-18T15:11+99 2010-10-07T00:57+101 2010-10-15T17:50+102 2010-10-21T00:23+100 2010-10-28T00:02+92 2010-12-16T17:26+100 2011-01-03T13:17+97
2011-02-09T20:29+94 2011-03-08T07:32+95 2011-03-14T16:08+101 2011-04-04T06:46+103 2011-04-09T13:17+100 2011-04-25T21:21+102 2011-05-07T00:12+100
2011-06-21T15:36+102 2011-07-07T13:10+102 2011-07-16T12:43+99 2011-07-22T14:00+633 2011-07-31T00:11+101 2011-08-09T01:24+100 2011-08-10T23:38+99
2011-08-15T18:20+102 2011-08-26T07:38+102 2011-08-27T12:40+102 2011-09-11T06:53+99 2011-09-16T06:34+100 2011-09-23T18:20+103 2011-10-03T16:09+101
2011-10-12T22:14+637 2011-10-24T06:35+101 2011-11-08T21:13+101 2011-11-14T01:58+100 2011-11-18T18:57+102 2011-11-20T20:32+199 2011-11-30T09:46+102
2011-12-07T16:02+99 2011-12-21T01:41+100 2012-01-15T17:13+100 2012-02-01T07:37+101 2012-03-01T01:58+639 2012-04-20T19:24+99 2012-05-07T02:54+102
2012-05-12T04:13+100 2012-06-21T11:29+100 2012-06-30T04:00+101 2012-07-16T18:10+102 2012-07-30T10:17+102 2012-08-01T15:13+101 2012-10-04T05:03+102
2012-10-16T05:39+99 2012-11-06T19:14+99 2012-11-14T05:01+103 2012-11-22T06:00+101 2012-12-04T20:20+102 2012-12-24T20:44+1338 2013-01-14T23:25+103
2013-01-21T00:34+100 2013-01-30T15:06+102 2013-02-12T19:29+1339 2013-02-28T15:20+640 2013-03-22T22:05+99 2013-03-25T02:45+635 2013-04-13T09:41+101
2013-05-18T18:01+99 2013-06-07T05:41+101 2013-06-09T03:46+101 2013-06-14T03:14+100 2013-06-22T17:46+101 2013-06-28T15:25+101 2013-07-05T22:57+95
2013-07-11T08:52+102 2013-07-13T10:21+101 2013-08-03T07:52+98 2013-08-07T08:53+640 2013-08-20T14:40+101 2013-09-30T16:50+102 2013-10-20T12:44+101
2013-10-24T15:32+97 2013-11-04T04:08+102 2013-11-21T00:16+99 2013-12-01T11:05+102 2013-12-04T19:03+98 2013-12-15T05:53+98 2014-01-08T18:05+102
2014-01-13T20:46+133 2014-02-21T17:17+102 2014-03-01T23:32+2657 2014-04-05T04:08+99 2014-04-05T19:32+103 2014-05-08T12:37+99 2014-06-26T08:11+301
2014-06-29T11:02+99 2014-07-10T22:56+101 2014-07-15T22:06+101 2014-07-21T22:45+99 2014-07-28T11:26+103 2014-08-03T18:50+100 2014-08-08T16:17+100
2014-08-24T00:07+101 2014-10-01T03:48+102 2014-10-22T01:42+100 2014-10-24T18:25+101 2014-11-05T22:49+91 2014-11-08T08:53+102 2014-12-05T22:29+111
2014-12-20T14:30+101 2014-12-22T21:25+1333 2015-02-03T17:50+180 2015-02-12T10:25+101 2015-02-23T14:45+9 2015-02-28T01:58+102 2015-03-12T03:14+91
2015-03-22T03:50+627 2015-04-04T08:04+101 2015-05-30T07:23+101
"""


def noted(text: str) -> list[tuple[str, float, float]]:
    rows = [r.split("|") for r in text.strip().splitlines()]
    return [(r[2] if len(r) > 2 else "", *(pd.Timestamp(q).timestamp() for q in r[:2])) for r in rows]


def misread() -> list[tuple[str, float, float]]:
    pairs = [(pd.Timestamp(a).timestamp(), 60.0 * int(m)) for a, m in (r.split("+") for r in READINGS.split())]
    return [("temperature given wrongly", a, a + m) for a, m in pairs]


# --------------------------------------------------------------------------- #
# Suzaku: its housekeeping
# --------------------------------------------------------------------------- #

BUCKET = "https://nasa-heasarc.s3.amazonaws.com/"
SUZAKU = pd.Timestamp("2000-01-01").timestamp()  # its clock starts here; leap seconds since (one to four) are left out
FINE = 300


def _web(url: str) -> bytes:
    for k in range(6):
        try:
            with urllib.request.urlopen(url, timeout=120) as h:
                return h.read()
        except (OSError, http.client.IncompleteRead):
            if k == 5:
                raise
            time.sleep(2 ** k)
    raise AssertionError


def _listing(prefix: str, deep: bool = False) -> list[str]:
    out, more = [], ""
    while True:
        x = _web(f"{BUCKET}?list-type=2&prefix={prefix}{'' if deep else '&delimiter=/'}{more}").decode()
        out += re.findall("<Key>([^<]+)</Key>", x) if deep else re.findall("<CommonPrefixes><Prefix>([^<]+)", x)
        found = re.search("<NextContinuationToken>([^<]+)", x)
        if not found:
            return out
        more = "&continuation-token=" + urllib.parse.quote(found[1], safe="")


def wanted(table: str, column: str, unit: str | None) -> bool:
    """Measured values: temperatures, voltages, currents, pressures, wheels, pointing errors, stars in view. No clocks, set points or states."""
    if table == "428_DHU_HK_D":
        return column.endswith("_CAL") and not re.search(r"TIME|CNTR|_TI_|QP\d|XRS_FW", column)
    if table == "430_DHU_HK_A":
        return column.endswith("_CAL") and unit == "degC" and "_SET_" not in column and not column.startswith("XRS_")
    if table == "448_AOCU_3_HK":
        return column.endswith("_TRK_NUM")
    if table == "448_AOCU_8_HK":
        return column.endswith("_CAL") and bool(re.search(r"_ST[AB]\d_RES_|DIS_TRQ", column))
    return table in ("HXD_HK", "XIS_AE_TCE_I") and column.endswith("_CAL")


def _observation(job: tuple[str, Path]) -> str:
    from astropy.io import fits  # only needed to shorten the files

    prefix, root = job
    out = root / (prefix.strip("/").split("/")[-1] + ".npz")
    if out.exists():
        return out.stem
    found: dict[str, np.ndarray] = {}
    for key in (k for part in ("auxil/", "hxd/hk/", "xis/hk/") for k in _listing(prefix + part, True)):
        if not re.search(r"/ae\d+(xi\d_\d|hxd_\d)?\.hk(\.gz)?$", key):
            continue
        raw = _web(BUCKET + key)
        with fits.open(io.BytesIO(gzip.decompress(raw) if key.endswith(".gz") else raw)) as h, warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for e in h[1:]:
                columns = [c.name for c in e.columns if wanted(e.name, c.name, c.unit)] if e.header["NAXIS2"] else []
                for c in columns:
                    u, m = whole._binned(np.asarray(e.data["TIME"], float), np.asarray(e.data[c], float), FINE)
                    if len(u):
                        found[f"{e.name}/{c}"] = np.vstack([u, m])
    axes: dict[bytes, str] = {}
    small = {}
    for c, a in found.items():  # every table has few different time axes: keep each once
        n = axes.setdefault(a[0].tobytes(), str(len(axes)))
        small[f"t:{n}"], small[f"{n}|{c}"] = a[0].astype(np.int32), a[1:].astype(np.float32)
    part = out.with_suffix(".part")
    with part.open("wb") as h:
        np.savez_compressed(h, **small)
    part.rename(out)
    return out.stem


def get(root: Path, workers: int = 6) -> None:
    (root / "suzaku/bins").mkdir(parents=True, exist_ok=True)
    jobs = [(p, root / "suzaku/bins") for a in _listing("suzaku/data/obs/") for p in _listing(a)]
    with ProcessPoolExecutor(workers) as pool:
        for n, _ in enumerate(pool.map(_observation, jobs), 1):
            if n % 100 == 0:
                print(n, "of", len(jobs), flush=True)


def _bins(path: Path) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Five-minute values of one observation as [mean, lowest, highest] of every 15 minutes."""
    out = {}
    with np.load(path) as z:
        for k in z.files:
            if k.startswith("t:"):
                continue
            n, name = k.split("|", 1)
            t, (mean, lo, hi) = z["t:" + n] // (900 // FINE), z[k]
            u, i = np.unique(t, return_index=True)
            out[re.sub(r"^.*/", "", name)] = u, np.stack([np.add.reduceat(mean, i) / np.diff(np.r_[i, len(t)]), np.minimum.reduceat(lo, i), np.maximum.reduceat(hi, i)])
    return out


def read(root: Path, workers: int = 4) -> tuple[pd.DataFrame, int]:
    begin, end = (int((pd.Timestamp(q).timestamp() - SUZAKU) // 900) for q in ("2005-07-10", "2015-09-02"))
    files, v, at = sorted((root / "suzaku/bins").glob("*.npz")), np.zeros((3, 0, 0), np.float32), {}
    with ProcessPoolExecutor(workers) as pool:
        for p in pool.map(_bins, files, chunksize=8):
            if not at:
                at = {k: i for i, k in enumerate(sorted(p))}
                v = np.full((3, end - begin, len(at)), np.nan, np.float32)
            for k, (u, m) in p.items():
                ok = (u >= begin) & (u < end)
                if k in at and ok.any():  # two observations can share a quarter of an hour: the later one stays
                    v[:, u[ok] - begin, at[k]] = m[:, ok]
    index = pd.DatetimeIndex(pd.to_datetime(SUZAKU + 900.0 * np.arange(begin, end), unit="s"))
    some = np.flatnonzero(np.isfinite(v[0]).any(1))
    v, index = v[:, some[0]:some[-1] + 1], index[some[0]:some[-1] + 1]
    return whole.prepare(v, list(at), index)


# --------------------------------------------------------------------------- #
# The test
# --------------------------------------------------------------------------- #


def usable(found: list[tuple[str, float, float]], t: np.ndarray, there: np.ndarray) -> list[tuple[str, float, float]]:
    return [(n, a, b) for n, a, b in found if a >= t[START] and there[(t >= a - 3600) & (t <= min(b, a + 86400) + 6 * 3600)].any()]


def judge(s: dict[str, np.ndarray], t: np.ndarray, there: np.ndarray, found: list[tuple[str, float, float]], neither: list[tuple[float, float]],
          aside: list[tuple[str, float, float]] = []) -> dict:  # noqa: B006 (never changed)
    """``found``: the troubles; ``aside``: others that are counted for themselves; every rule is counted as in EXP-074."""
    months = there[START:].sum() / DAY / MONTH
    high = strength(s, there)
    new, levels = tuned(high, t, there)
    limit = [f"limit at {k}" for k in whole.LEVELS]
    on = {"new": new, "today": whole.quiet(s["today"], 1), "rule of EXP-074": whole.alarms(s)["new"]} | {n: whole.quiet(s["far"], k) for n, k in zip(limit, whole.LEVELS)}
    rules, hit, late, span = {}, {}, {}, t[-1] - t[START]
    for k, o in on.items():
        o[:START] = False
        told = whole.messages(o, t)
        hours, bad = whole.compare(told, found, neither + [(a, b) for _, a, b in aside])
        late[k], hit[k], got = hours, np.isfinite(hours).astype(float), hours[np.isfinite(hours)]
        moved = [np.isfinite(whole.compare(np.sort(t[START] + (told - t[START] + d) % span), found, neither)[0]).mean() for d in np.random.default_rng(whole.SEED).uniform(30 * 86400, span - 30 * 86400, 50)]
        rules[k] = {"found": int(hit[k].sum()), "share": round(float(hit[k].mean()), 3), "wrong": int(bad.sum()), "wrong a month": round(float(bad.sum() / months), 3), "messages": len(told),
                    "within an hour": int((got <= 1).sum()), "median hours": round(float(np.median(got)), 1) if len(got) else None, "by chance": round(float(np.mean(moved)), 3),
                    "found of the others": int(np.isfinite(whole.compare(told, aside, [])[0]).sum()),
                    "wrong ones": [str(pd.Timestamp(q, unit="s"))[:16] for q in told[bad]]}
    # the limit at the level that finds most without more wrong messages than the new rule: chosen on the test itself, in favour of the limit
    level = max((k for k in limit if rules[k]["wrong"] <= rules["new"]["wrong"]), key=lambda k: (rules[k]["found"], -rules[k]["wrong"]), default=limit[-1])
    draw = np.random.default_rng(whole.SEED).integers(0, len(found), (whole.DRAWS, len(found)))

    def lead(other: str) -> list[float]:
        d = hit["new"] - hit[other]
        return [round(float(q), 3) for q in (d.mean(), *np.quantile(d[draw].mean(1), [0.025, 0.975]))]

    ahead = {"today": lead("today"), "limit": lead(level)}
    return {"troubles": len(found), "others": len(aside), "months": round(float(months), 1), "limit used": level, "levels of the new rule": [round(float(q), 1) for q in np.quantile(levels, [0, 0.5, 1])], "rules": rules, "ahead of": ahead,
            "each": {f"{pd.Timestamp(a, unit='s'):%Y-%m-%d} {n}": {k: None if np.isnan(late[k][i]) else round(float(late[k][i]), 1) for k in ("new", "today", level)} for i, (n, a, _) in enumerate(found)},
            "questions": {"1 usable": bool(rules["new"]["share"] >= 0.4 and rules["new"]["wrong a month"] <= 1.0),
                          "2 better than today's alert": bool(ahead["today"][1] > 0 and rules["new"]["wrong"] <= rules["today"]["wrong"]),
                          "3 better than a simple limit": bool(ahead["limit"][1] > 0)}}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    p.add_argument("--get", type=Path)
    p.add_argument("--count", type=Path)
    p.add_argument("--test", type=Path)
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    if a.get:
        get(a.get)
        return
    if a.test and (a.json is None or a.json.exists()):
        p.error("--test needs --json with a new file: the test is run once")
    root = a.count or a.test
    if root is None:
        p.error("one of --get, --count, --test")
    v, plain = read(root)
    t, there = (v.index - pd.Timestamp(0)).total_seconds().to_numpy(float), v.iloc[:, :plain].notna().any(axis=1).to_numpy()
    found, aside, neither = usable(noted(TROUBLES), t, there), usable(misread(), t, there), [(b, e) for _, b, e in noted(NEITHER)]
    print({"from": str(v.index[0]), "judged from": str(v.index[START]), "to": str(v.index[-1]), "channels": plain, "with spreads": v.shape[1], "samples": len(v), "with readings": int(there.sum()),
           "troubles": f"{len(found)} of {len(noted(TROUBLES))}", "wrong temperatures": f"{len(aside)} of {len(misread())}"}, flush=True)
    if a.count:
        return
    s = whole.scores(v, plain)
    np.savez(a.json.with_suffix(".npz"), t=t, there=there, **s)
    out = judge(s, t, there, found, neither, aside)
    a.json.write_text(json.dumps(out, indent=1))
    for k, r in out["rules"].items():
        print(f"{k:16s}", {n: q for n, q in r.items() if n != "wrong ones"})
    print(json.dumps({k: q for k, q in out.items() if k != "rules"}, indent=1))


if __name__ == "__main__":
    main()
