# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
ChronoScope AI — NOAA's definitive DSCOVR 1-minute files (post-2019 plasma, DEC-006 / DEC-034)

CDAWeb's DSCOVR_H1_FC plasma dataset stops at 2019-06-27 (DEC-006). NOAA keeps publishing DSCOVR's
Level 2 one-minute averages as one netCDF file per product per day:

    oe_f1m_dscovr_s20220203000000_e20220203235959_p20220204022204_pub.nc      (sometimes .nc.gz)
      f1m = Faraday cup plasma (proton density, speed, temperature, velocity)
      m1m = magnetometer (field components, |B|)

The ``p...`` part is when NOAA processed the file. A day can be reprocessed, so the newest file wins.

Where the files are (checked from GitHub's runners in EXP-026, because this sandbox cannot reach them):
NOAA NCEI is the archive of record. Its old listing (https://www.ngdc.noaa.gov/dscovr/data/YYYY/MM/) now
redirects to NOAA's new cloud archive (archive.data.noaa.gov), a browser app with no plain listing to read.
NASA's Solar Data Base (SDB) mirrors the same NOAA files with a plain monthly listing on four hosts; those
are ``DEFAULT_BASES``, tried in order. Pass ``bases=`` to use another mirror.

How far the files go (December 2026): the SDB mirrors hold July 2016 to January 2026 and nothing after.
NOAA's space weather centre stopped processing DSCOVR on 30 June 2026; its real-time solar wind now comes
from SOLAR-1, with ACE and IMAP as backups (see noaa_dscovr.py).

Output: TelemetryPackets with exactly the parameter keys that the CDAWeb archive ingester writes
(noaa_dscovr_archive.py), so the corpus writer, the plausibility filter and the hourly feature matrix work
unchanged. ``archive_dataset`` says where each row came from (``NCEI_DSCOVR_F1M`` / ``NCEI_DSCOVR_M1M``).

Two differences from the CDAWeb data, recorded so nobody mistakes one for the other:
  * MAG here is 1-minute averages, not 1-second samples, so an hourly minimum of Bz is less extreme.
  * The plasma files carry temperature, not CDAWeb's thermal speed. ``thermal_speed_km_s`` is derived as
    the most probable proton speed sqrt(2kT/m_p), the convention CDAWeb's THERMAL_SPD follows
    (85,000 K -> 37.5 km/s, as in the HAPI tests).
"""

from __future__ import annotations

import gzip
import io
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Iterator, Sequence

import numpy as np
import requests
import structlog

from src.chronoscope.domain.constants import SPACECRAFT_DSCOVR
from src.chronoscope.domain.exceptions import DataSourceUnavailableError, PacketParseError
from src.chronoscope.domain.models import PacketType, TelemetryPacket
from src.chronoscope.ingestion.base import BaseIngester

logger = structlog.get_logger(__name__)

PRODUCT_PLASMA = "f1m"
PRODUCT_MAG = "m1m"
DATASET_NAMES = {PRODUCT_PLASMA: "NCEI_DSCOVR_F1M", PRODUCT_MAG: "NCEI_DSCOVR_M1M"}

# Monthly listing pages (NASA SDB mirrors of NOAA's files), tried in order. {y} = year, {m} = month.
DEFAULT_BASES: tuple[str, ...] = (
    "https://soho.nascom.nasa.gov/sdb/dscovr/{y:04d}/{m:02d}/",
    "https://umbra.nascom.nasa.gov/sdb/dscovr/{y:04d}/{m:02d}/",
    "https://sohoftp.nascom.nasa.gov/sdb/dscovr/{y:04d}/{m:02d}/",
    "https://lasco6.nascom.nasa.gov/pub/sdb/dscovr/{y:04d}/{m:02d}/",
)

# Same APIDs as the other DSCOVR ingesters; downstream code tells sources apart by `source`.
APID_PLASMA = 0x64
APID_MAGNETIC = 0x65

FILE_RE = re.compile(
    r"oe_(?P<product>f1m|m1m)_dscovr_s(?P<day>\d{8})\d{6}_e\d{14}_p(?P<processed>\d{14})_pub\.nc(?:\.gz)?"
)

# Most probable proton thermal speed per sqrt(K): sqrt(2 k_B / m_p), in km/s.
_THERMAL_SPEED_PER_ROOT_K = math.sqrt(2 * 1.380649e-23 / 1.67262192e-27) / 1000.0

USER_AGENT = "ChronoScope (DSCOVR definitive data reader)"


@dataclass(frozen=True)
class DayFile:
    """One daily file in a listing."""

    product: str
    day: date
    processed: datetime
    url: str


def parse_listing(html: str, base_url: str) -> list[DayFile]:
    """Every f1m/m1m file named in a directory listing page, with absolute URLs."""
    out: dict[str, DayFile] = {}
    for m in FILE_RE.finditer(html):
        name = m.group(0)
        if name in out:
            continue
        day = datetime.strptime(m.group("day"), "%Y%m%d").date()
        processed = datetime.strptime(m.group("processed"), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        out[name] = DayFile(m.group("product"), day, processed, base_url.rstrip("/") + "/" + name)
    return sorted(out.values(), key=lambda f: (f.product, f.day, f.processed))


def newest_per_day(files: Iterable[DayFile]) -> dict[tuple[str, date], DayFile]:
    """Keep the most recently processed file for each (product, day)."""
    best: dict[tuple[str, date], DayFile] = {}
    for f in files:
        key = (f.product, f.day)
        if key not in best or f.processed > best[key].processed:
            best[key] = f
    return best


# --------------------------------------------------------------------------- #
# netCDF reading (classic netCDF3 through SciPy; netCDF4/HDF5 through h5py if installed)
# --------------------------------------------------------------------------- #

@dataclass
class NcVariable:
    data: np.ndarray
    attrs: dict


def _clean_attr(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, np.ndarray):
        return value.tolist() if value.size != 1 else value.item()
    if isinstance(value, np.generic):
        return value.item()
    return value


def read_netcdf(raw: bytes) -> dict[str, NcVariable]:
    """All variables of a (possibly gzipped) netCDF file, as arrays with their attributes."""
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    if raw[:3] == b"CDF":
        from scipy.io import netcdf_file

        with netcdf_file(io.BytesIO(raw), mmap=False) as nc:
            return {name: NcVariable(np.array(v.data), {k: _clean_attr(a) for k, a in v._attributes.items()})
                    for name, v in nc.variables.items()}
    if raw[:4] == b"\x89HDF":
        try:
            import h5py
        except ImportError as e:
            raise PacketParseError("this DSCOVR file is netCDF4/HDF5; install h5py to read it "
                                   '(pip install "chronoscope[ncei] @ git+https://github.com/PELEDIYAS369/ChronoScope")',
                                   None) from e
        out: dict[str, NcVariable] = {}
        with h5py.File(io.BytesIO(raw), "r") as f:
            for name, d in f.items():
                if hasattr(d, "dtype") and d.dtype.kind in "iufb":
                    out[name] = NcVariable(np.array(d[()]), {k: _clean_attr(a) for k, a in d.attrs.items()})
        return out
    raise PacketParseError(f"not a netCDF file (starts with {raw[:4]!r})", None)


_UNIT_SECONDS = {"milliseconds": 1e-3, "millisecond": 1e-3, "ms": 1e-3, "seconds": 1.0, "second": 1.0,
                 "s": 1.0, "minutes": 60.0, "hours": 3600.0, "days": 86400.0}


def decode_times(var: NcVariable) -> list[datetime]:
    """CF-style times ('<unit> since <epoch>') as UTC datetimes."""
    units = str(var.attrs.get("units", "")).strip()
    m = re.match(r"(\w+)\s+since\s+(.+)", units)
    if not m or m.group(1).lower() not in _UNIT_SECONDS:
        raise PacketParseError(f"unknown time units {units!r}", None)
    scale = _UNIT_SECONDS[m.group(1).lower()]
    epoch_text = m.group(2).strip().replace("Z", "").replace("T", " ").replace("UTC", "").strip()
    epoch = datetime.fromisoformat(epoch_text)
    epoch = epoch.replace(tzinfo=timezone.utc) if epoch.tzinfo is None else epoch.astimezone(timezone.utc)
    values = np.asarray(var.data, dtype="float64").ravel()
    return [epoch + timedelta(seconds=float(v) * scale) for v in values]


def masked(var: NcVariable | None, n: int, *, signed: bool = False) -> np.ndarray:
    """A variable as float64 with fill/missing values and out-of-range values set to NaN.

    ``signed`` marks a vector component (GSE velocity or field), which is negative as often as not.
    NOAA's f1m files up to 2019 carry the bulk speed's range (189 to 1111 km/s, or 169 to 1516 in 2016)
    as valid_min/valid_max of proton_vx/vy/vz_gse, so applying it as written would blank every minute of
    the sunward-negative vx and all 2016-2019 plasma with it (EXP-026). When such a range sits wholly
    above zero, a signed component is checked by size only: |value| <= the larger end of the range.
    A range that already allows negative values (from mid-2019 on: -1111 to 1111) is applied as written.
    """
    if var is None:
        return np.full(n, np.nan)
    arr = np.asarray(var.data, dtype="float64").ravel().copy()
    for key in ("_FillValue", "missing_value"):
        fill = var.attrs.get(key)
        if fill is None:
            continue
        for f in np.atleast_1d(np.asarray(fill, dtype="float64")):
            arr[arr == f] = np.nan
    lo, hi = _attr_float(var, "valid_min"), _attr_float(var, "valid_max")
    if signed and lo is not None and lo > 0:
        bound = max(abs(lo), abs(hi)) if hi is not None else abs(lo)
        lo, hi = -bound, bound
    if lo is not None:
        arr[arr < lo] = np.nan
    if hi is not None:
        arr[arr > hi] = np.nan
    return arr


def _attr_float(var: NcVariable, key: str) -> float | None:
    value = var.attrs.get(key)
    return None if value is None else float(np.asarray(value).ravel()[0])


def _pick(variables: dict[str, NcVariable], *names: str) -> NcVariable | None:
    for n in names:
        if n in variables:
            return variables[n]
    return None


def plasma_rows(variables: dict[str, NcVariable]) -> list[dict]:
    """One dict per minute in an f1m file, keyed like the CDAWeb plasma packets."""
    times = decode_times(variables["time"])
    n = len(times)
    density = masked(_pick(variables, "proton_density"), n)
    speed = masked(_pick(variables, "proton_speed"), n)
    temp = masked(_pick(variables, "proton_temperature"), n)
    vx = masked(_pick(variables, "proton_vx_gse"), n, signed=True)
    vy = masked(_pick(variables, "proton_vy_gse"), n, signed=True)
    vz = masked(_pick(variables, "proton_vz_gse"), n, signed=True)
    if np.isnan(speed).all() and not np.isnan(vx).all():
        speed = np.sqrt(vx ** 2 + vy ** 2 + vz ** 2)
    quality = masked(_pick(variables, "overall_quality"), n)
    thermal = _THERMAL_SPEED_PER_ROOT_K * np.sqrt(np.where(temp >= 0, temp, np.nan))
    rows = []
    for i, t in enumerate(times):
        rows.append({
            "timestamp": t,
            "proton_density_n_cc": float(density[i]),
            "bulk_speed_km_s": float(speed[i]),
            "ion_temperature_k": float(temp[i]),
            "vx_gse_km_s": float(vx[i]),
            "vy_gse_km_s": float(vy[i]),
            "vz_gse_km_s": float(vz[i]),
            "thermal_speed_km_s": float(thermal[i]),
            # NOAA: overall_quality 0 = normal, 1 = suspect, 2 = error. The corpus keeps DQF == 0 only,
            # so suspect and error minutes are dropped, and so is a minute with no flag at all.
            "data_quality_flag": float(quality[i]) if not math.isnan(quality[i]) else 1.0,
        })
    return rows


def magnetic_rows(variables: dict[str, NcVariable]) -> list[dict]:
    """One dict per minute in an m1m file, keyed like the CDAWeb MAG packets (GSE components)."""
    times = decode_times(variables["time"])
    n = len(times)
    bx = masked(_pick(variables, "bx_gse"), n, signed=True)
    by = masked(_pick(variables, "by_gse"), n, signed=True)
    bz = masked(_pick(variables, "bz_gse"), n, signed=True)
    bt = masked(_pick(variables, "bt"), n)
    if np.isnan(bt).all() and not np.isnan(bx).all():
        bt = np.sqrt(bx ** 2 + by ** 2 + bz ** 2)
    quality = masked(_pick(variables, "overall_quality"), n)
    rows = []
    for i, t in enumerate(times):
        if not math.isnan(quality[i]) and quality[i] != 0:
            continue  # flagged bad by NOAA; the MAG table has no quality column, so drop it here
        rows.append({"timestamp": t, "bx_gse_nt": float(bx[i]), "by_gse_nt": float(by[i]),
                     "bz_gse_nt": float(bz[i]), "bt_nt": float(bt[i])})
    return rows


# --------------------------------------------------------------------------- #
# Ingester
# --------------------------------------------------------------------------- #

class NCEIDscovrIngester(BaseIngester):
    """
    Reads NOAA's daily DSCOVR f1m/m1m files for a time range and yields TelemetryPackets.

    ``products`` picks which files to read: ("f1m",) for plasma only (the DEC-006 gap), or both.
    """

    def __init__(self, products: Sequence[str] = (PRODUCT_PLASMA,), *, bases: Sequence[str] = DEFAULT_BASES,
                 timeout_seconds: int = 120, session: requests.Session | None = None,
                 cache_dir: str | Path | None = None):
        super().__init__(source_name="ncei_dscovr")
        unknown = set(products) - set(DATASET_NAMES)
        if unknown:
            raise ValueError(f"unknown DSCOVR products {sorted(unknown)}; use f1m and/or m1m")
        self.products = tuple(products)
        self.bases = tuple(bases)
        self.timeout = timeout_seconds
        # (connect, read): a mirror that does not answer at all is skipped after 10 s, not a full timeout
        self._timeouts = (min(10, timeout_seconds), timeout_seconds)
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", USER_AGENT)
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._listings: dict[tuple[int, int], list[DayFile]] = {}

    # -- BaseIngester ------------------------------------------------------
    def is_available(self) -> bool:
        today = datetime.now(timezone.utc)
        try:
            return bool(self.month_files(today.year, today.month) or self.month_files(*_previous_month(today)))
        except DataSourceUnavailableError:
            return False

    def get_available_spacecraft(self) -> list[str]:
        return [SPACECRAFT_DSCOVR]

    def fetch_packets(self, spacecraft_id: str, start_time: datetime,
                      end_time: datetime) -> Iterator[TelemetryPacket]:
        """Packets with start_time <= t < end_time, plasma first then MAG, each in time order."""
        if spacecraft_id != SPACECRAFT_DSCOVR:
            self.logger.warning("unsupported_spacecraft", spacecraft_id=spacecraft_id)
            return
        start_time, end_time = _utc(start_time), _utc(end_time)
        for product in self.products:
            sequence = 0
            for f in self.files_for(product, start_time, end_time):
                rows = self.read_day(f)
                for row in rows:
                    t = row["timestamp"]
                    if not (start_time <= t < end_time):
                        continue
                    yield self._packet(product, row, sequence)
                    sequence += 1

    # -- files -------------------------------------------------------------
    def month_files(self, year: int, month: int) -> list[DayFile]:
        """The files of one month, from the first base whose listing names any (cached)."""
        key = (year, month)
        if key in self._listings:
            return self._listings[key]
        errors = []
        for tmpl in self.bases:
            url = tmpl.format(y=year, m=month)
            try:
                r = self.session.get(url, timeout=self._timeouts)
            except requests.RequestException as e:
                errors.append(f"{url}: {e}")
                continue
            if r.status_code == 404:
                errors.append(f"{url}: 404")
                continue
            if r.status_code != 200:
                errors.append(f"{url}: HTTP {r.status_code}")
                continue
            files = parse_listing(r.text, r.url if isinstance(r.url, str) and r.url else url)
            if files:
                self._listings[key] = files
                return files
            if _is_directory_index(r.text):
                # A mirror's own folder listing with no DSCOVR files: the month has none (the mirrors are copies,
                # so asking the others only costs time). A page that is not a listing falls through instead.
                self._listings[key] = []
                return []
            errors.append(f"{url}: no DSCOVR files listed")
        if errors and all("no DSCOVR files" in e or "404" in e for e in errors):
            self._listings[key] = []
            return []
        raise DataSourceUnavailableError(", ".join(b.split("/{")[0] for b in self.bases), "; ".join(errors))

    def files_for(self, product: str, start: datetime, end: datetime) -> list[DayFile]:
        """The newest file of each day that overlaps [start, end), oldest day first."""
        out = []
        for year, month in _months(start, end):
            best = newest_per_day(f for f in self.month_files(year, month) if f.product == product)
            out += [f for (_p, day), f in sorted(best.items(), key=lambda kv: kv[0][1])
                    if start.date() <= day <= (end - timedelta(microseconds=1)).date()]
        return out

    def download(self, f: DayFile) -> bytes:
        """The file's bytes, from the cache folder if it holds them (files are named by processing time).

        Otherwise from the mirror that listed it, then the same file on the other mirrors: they are copies
        with the same folders, and one mirror dropping a download (EXP-026: 4 of 460) should not cost
        the day."""
        name = f.url.rsplit("/", 1)[-1]
        cached = self.cache_dir / name if self.cache_dir is not None else None
        if cached is not None and cached.exists():
            return cached.read_bytes()
        others = (tmpl.format(y=f.day.year, m=f.day.month) + name for tmpl in self.bases)
        errors = []
        for url in dict.fromkeys([f.url, *others]):
            try:
                r = self.session.get(url, timeout=self._timeouts)
            except requests.RequestException as e:
                errors.append(f"{url}: {e}")
                continue
            if r.status_code != 200:
                errors.append(f"{url}: HTTP {r.status_code}")
                continue
            raw = r.content
            if cached is not None:
                cached.parent.mkdir(parents=True, exist_ok=True)
                tmp = cached.with_suffix(cached.suffix + ".part")
                tmp.write_bytes(raw)
                tmp.replace(cached)
            return raw
        raise DataSourceUnavailableError(f.url, "; ".join(errors))

    def read_day(self, f: DayFile) -> list[dict]:
        variables = read_netcdf(self.download(f))
        return plasma_rows(variables) if f.product == PRODUCT_PLASMA else magnetic_rows(variables)

    def _packet(self, product: str, row: dict, sequence: int) -> TelemetryPacket:
        import struct

        params = {k: v for k, v in row.items() if k != "timestamp"}
        if product == PRODUCT_PLASMA:
            params.update(data_type="plasma", data_level="definitive", archive_dataset=DATASET_NAMES[product])
            raw = struct.pack(">fff", *(_finite(params[k]) for k in
                                        ("proton_density_n_cc", "bulk_speed_km_s", "ion_temperature_k")))
            apid = APID_PLASMA
        else:
            params.update(data_type="magnetic", data_level="definitive", archive_dataset=DATASET_NAMES[product])
            raw = struct.pack(">ffff", *(_finite(params[k]) for k in ("bx_gse_nt", "by_gse_nt", "bz_gse_nt", "bt_nt")))
            apid = APID_MAGNETIC
        return TelemetryPacket.create(spacecraft_id=SPACECRAFT_DSCOVR, packet_type=PacketType.TELEMETRY, apid=apid,
                                      sequence_count=sequence % 16384, raw_bytes=raw, parameters=params,
                                      source=self.source_name, timestamp=row["timestamp"])


def _is_directory_index(html: str) -> bool:
    """A web server's folder listing ("Index of ..."), as the SDB mirrors serve."""
    return bool(re.search(r"<title>\s*Index of\b", html or "", re.I)) or "Parent Directory" in (html or "")


def _finite(v: float) -> float:
    return v if isinstance(v, float) and math.isfinite(v) else 0.0


def _utc(t: datetime) -> datetime:
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def _months(start: datetime, end: datetime) -> list[tuple[int, int]]:
    last = end - timedelta(microseconds=1)
    y, m, out = start.year, start.month, []
    while (y, m) <= (last.year, last.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _previous_month(t: datetime) -> tuple[int, int]:
    return (t.year - 1, 12) if t.month == 1 else (t.year, t.month - 1)


# --------------------------------------------------------------------------- #
# CLI: download a range into a cache folder (in parallel), then read it offline
# --------------------------------------------------------------------------- #

def download_range(start: datetime, end: datetime, cache_dir: str | Path, *,
                   products: Sequence[str] = (PRODUCT_PLASMA, PRODUCT_MAG), workers: int = 8,
                   bases: Sequence[str] = DEFAULT_BASES) -> dict:
    """Fetch every newest daily file in [start, end) into ``cache_dir``; returns counts per product and year."""
    from concurrent.futures import ThreadPoolExecutor

    ing = NCEIDscovrIngester(products, bases=bases, cache_dir=cache_dir)
    start, end = _utc(start), _utc(end)
    todo = [f for p in products for f in ing.files_for(p, start, end)]
    counts: dict[str, dict[int, int]] = {p: {} for p in products}
    failed: list[str] = []

    def one(f: DayFile):
        try:
            ing.download(f)
            return f, None
        except DataSourceUnavailableError as e:
            return f, str(e)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for f, err in pool.map(one, todo):
            if err:
                failed.append(f.url)
            else:
                counts[f.product][f.day.year] = counts[f.product].get(f.day.year, 0) + 1
    return {"files": len(todo), "failed": failed, "days_per_year": counts}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Download NOAA's daily DSCOVR f1m/m1m files into a cache folder.")
    ap.add_argument("--start", required=True, help="YYYY-MM-DD (UTC)")
    ap.add_argument("--end", required=True, help="YYYY-MM-DD, exclusive")
    ap.add_argument("--cache", required=True, type=Path)
    ap.add_argument("--products", nargs="+", default=[PRODUCT_PLASMA, PRODUCT_MAG])
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args(argv)
    day = lambda s: datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)  # noqa: E731
    out = download_range(day(a.start), day(a.end), a.cache, products=a.products, workers=a.workers)
    print(json.dumps(out, indent=1, default=str))
    return 1 if out["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
