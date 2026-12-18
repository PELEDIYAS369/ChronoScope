"""
Probe the public space-weather sources that the sandbox cannot reach (run by .github/workflows/space-weather.yml).

Prints one GitHub annotation per finding, so the results can be read from the check run without signing in:
  1. what CDAWeb HAPI sends back for days with no data yet (the "no data" warning, board task t11),
  2. where NOAA's DSCOVR 1-minute files (f1m plasma, m1m magnetometer) can be downloaded now,
  3. what is inside one f1m and one m1m file (format, variables, units, fill values, quality flags).
"""

from __future__ import annotations

import gzip
import io
import json
import re
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import requests

UA = {"User-Agent": "chronoscope-space-weather-probe"}
HAPI = "https://cdaweb.gsfc.nasa.gov/hapi"
MIRRORS = [
    "https://www.ngdc.noaa.gov/dscovr/data/{y:04d}/{m:02d}/",
    "https://www.ncei.noaa.gov/data/dscovr/{y:04d}/{m:02d}/",
    "https://soho.nascom.nasa.gov/sdb/dscovr/{y:04d}/{m:02d}/",
    "https://umbra.nascom.nasa.gov/sdb/dscovr/{y:04d}/{m:02d}/",
    "https://sohoftp.nascom.nasa.gov/sdb/dscovr/{y:04d}/{m:02d}/",
    "https://lasco6.nascom.nasa.gov/pub/sdb/dscovr/{y:04d}/{m:02d}/",
]
FILE_RE = re.compile(r'href="([^"]*?(oe_(f1m|m1m)_dscovr_s(\d{8})\d{6}_e\d{14}_p(\d{14})_pub\.nc(?:\.gz)?))"')


def note(title: str, payload) -> None:
    text = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::notice title={title}::{text[:3500]}", flush=True)


def hapi_probe() -> None:
    out = {}
    try:
        info = requests.get(f"{HAPI}/info", params={"id": "DSCOVR_H0_MAG"}, headers=UA, timeout=(15, 45))
        meta = info.json()
        out["info"] = {"http": info.status_code, "startDate": meta.get("startDate"), "stopDate": meta.get("stopDate")}
        stop = datetime.fromisoformat(meta["stopDate"].replace("Z", "+00:00"))
    except Exception as e:  # noqa: BLE001
        out["info_error"] = repr(e)
        stop = datetime.now(timezone.utc) - timedelta(days=20)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    cases = {
        "after_stopDate": (stop + timedelta(days=1), stop + timedelta(days=1, hours=1)),
        "last_day": (now - timedelta(days=1), now - timedelta(days=1) + timedelta(minutes=10)),
        "before_start": (datetime(2015, 2, 1, tzinfo=timezone.utc), datetime(2015, 2, 1, 0, 10, tzinfo=timezone.utc)),
    }
    for name, (a, b) in cases.items():
        print(f"HAPI {name}: {a} .. {b}", flush=True)
        try:
            r = requests.get(f"{HAPI}/data", headers=UA, timeout=(15, 90), params={
                "id": "DSCOVR_H0_MAG", "time.min": a.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "time.max": b.strftime("%Y-%m-%dT%H:%M:%SZ"), "format": "csv"})
            out[name] = {"range": [str(a), str(b)], "http": r.status_code, "content_type": r.headers.get("content-type"),
                         "body_start": r.text[:400]}
        except Exception as e:  # noqa: BLE001
            out[name] = {"error": repr(e)}
    note("HAPI no-data responses", out)


def listing(y: int, m: int) -> tuple[str | None, list[tuple[str, str, str, str]]]:
    found = {}
    for tmpl in MIRRORS:
        url = tmpl.format(y=y, m=m)
        print(f"listing {url}", flush=True)
        try:
            r = requests.get(url, headers=UA, timeout=(15, 45), allow_redirects=True)
            files = [(mm.group(1), mm.group(3), mm.group(4), mm.group(5)) for mm in FILE_RE.finditer(r.text)]
            found[url] = {"http": r.status_code, "final_url": r.url, "files": len(files),
                          "f1m": sum(f[1] == "f1m" for f in files), "m1m": sum(f[1] == "m1m" for f in files),
                          "first": files[0][0] if files else r.text[:200]}
        except Exception as e:  # noqa: BLE001
            found[url] = {"error": repr(e)[:200]}
    note(f"DSCOVR file listings {y}-{m:02d}", found)
    for url, v in found.items():
        if v.get("files"):
            r = requests.get(url, headers=UA, timeout=(15, 45))
            files = [(mm.group(1), mm.group(3), mm.group(4), mm.group(5)) for mm in FILE_RE.finditer(r.text)]
            return url, files
    return None, []


def describe(raw: bytes, name: str) -> dict:
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    out = {"file": name, "bytes": len(raw), "magic": raw[:4].hex()}
    if raw[:3] == b"CDF":
        from scipy.io import netcdf_file
        nc = netcdf_file(io.BytesIO(raw), mmap=False)
        out["format"] = f"netCDF3 (version byte {raw[3]})"
        out["global_attrs"] = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in list(nc._attributes.items())[:12]}
        out["vars"] = {}
        for k, v in nc.variables.items():
            arr = np.array(v.data)
            attrs = {a: (b.decode() if isinstance(b, bytes) else (b.tolist() if hasattr(b, "tolist") else b))
                     for a, b in v._attributes.items() if a in ("units", "_FillValue", "missing_value", "valid_min",
                                                                "valid_max", "description", "long_name")}
            vals = arr.ravel()[:3].tolist() if arr.size else []
            uniq = np.unique(arr).tolist()[:8] if arr.size and arr.dtype.kind in "iub" else None
            out["vars"][k] = {"dims": v.dimensions, "dtype": str(arr.dtype), "first": vals, "attrs": attrs,
                              **({"uniq": uniq} if uniq is not None else {})}
    elif raw[:4] == b"\x89HDF":
        import h5py
        out["format"] = "netCDF4/HDF5"
        with h5py.File(io.BytesIO(raw), "r") as f:
            out["global_attrs"] = {k: str(v)[:80] for k, v in list(f.attrs.items())[:12]}
            out["vars"] = {}
            for k, d in f.items():
                if not hasattr(d, "dtype"):
                    continue
                arr = d[()]
                attrs = {a: str(d.attrs[a])[:60] for a in d.attrs if a in ("units", "_FillValue", "missing_value",
                                                                         "valid_min", "valid_max", "description",
                                                                         "long_name")}
                uniq = np.unique(arr).tolist()[:8] if arr.size and arr.dtype.kind in "iub" else None
                out["vars"][k] = {"shape": list(arr.shape), "dtype": str(arr.dtype),
                                  "first": arr.ravel()[:3].tolist() if arr.size else [], "attrs": attrs,
                                  **({"uniq": uniq} if uniq is not None else {})}
    return out


def files_probe() -> None:
    for y, m in ((2022, 2), (2018, 3), (2026, 11)):
        base, files = listing(y, m)
        if not files:
            continue
        for product in ("f1m", "m1m"):
            pick = sorted(f for f in files if f[1] == product)
            if not pick:
                continue
            href = pick[0][0]
            url = href if href.startswith("http") else base + href.split("/")[-1]
            try:
                r = requests.get(url, headers=UA, timeout=(15, 90))
                r.raise_for_status()
                d = describe(r.content, url)
                vars_ = d.pop("vars", {})
                note(f"{product} {y}-{m:02d} file", d)
                items = list(vars_.items())
                for i in range(0, len(items), 8):
                    note(f"{product} {y}-{m:02d} variables {i // 8 + 1}", dict(items[i:i + 8]))
            except Exception as e:  # noqa: BLE001
                note(f"{product} {y}-{m:02d} download failed", {"url": url, "error": repr(e)[:300]})
        break


def gfz_probe() -> None:
    try:
        r = requests.get("https://kp.gfz.de/app/json/", headers=UA, timeout=(15, 45), params={
            "start": "2022-02-03T00:00:00Z", "end": "2022-02-04T23:59:59Z", "index": "Kp", "status": "def"})
        note("GFZ Kp reachable", {"http": r.status_code, "body_start": r.text[:200]})
    except Exception as e:  # noqa: BLE001
        note("GFZ Kp failed", repr(e))


if __name__ == "__main__":
    which = sys.argv[1:] or ["hapi", "files", "gfz"]
    if "hapi" in which:
        hapi_probe()
    if "files" in which:
        files_probe()
    if "gfz" in which:
        gfz_probe()
