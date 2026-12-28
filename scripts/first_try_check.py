"""
The first command a satellite team would type, on real files as their teams published them (DEC-070).

Downloads the files of EIRSAT-1 (Zenodo 15256385, CC BY 4.0) and Quetzal-1 (github.com/Quetzal-1-CubeSat-Team, CC BY-SA 4.0),
about 70 MB, and fails when one of them cannot be read at the first try or gives another number of samples than before:

    python scripts/first_try_check.py [FOLDER] [--only-download]

With FOLDER the downloaded files are kept there and used again.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import requests

EIRSAT = "https://zenodo.org/api/records/15256385/files/EIRSAT-1%20Dataset.zip/content"
QUETZAL = "https://raw.githubusercontent.com/Quetzal-1-CubeSat-Team/quetzal1-telemetry/HEAD/telemetry/"
CLOCK = ["--time-column", "OBT", "--time-format", "unix_s"]  # what a person at the keyboard is asked
# the clock's reading at the start and the end of seven faults of the ground test
FAULTS = [(2016048, 2016361), (2126671, 2187012), (2263495, 2288321), (2337571, 2345254), (2608540, 2616890), (2683959, 2710416), (2791267, 2810501)]


def fetch(url: str, to: Path) -> Path:
    if to.exists():
        return to
    part = to.with_name(to.name + ".part")
    to.parent.mkdir(parents=True, exist_ok=True)
    for wait in (10, 30, 60, None):  # a server that is busy for a moment says nothing about reading the files
        try:
            with requests.get(url, stream=True, timeout=120) as r, open(part, "wb") as f:
                r.raise_for_status()
                for block in r.iter_content(1 << 20):
                    f.write(block)
            return part.replace(to)
        except requests.RequestException as e:
            if wait is None:
                raise
            print(f"{e}; trying again in {wait} s", flush=True)
            time.sleep(wait)


def download(files: Path) -> None:
    fetch(EIRSAT, files / "eirsat.zip")
    for name in ("telemetry.xlsx", "variable_description.xlsx"):
        fetch(QUETZAL + name, files / "Quetzal-1" / name)


def check(files: Path, work: Path) -> list[str]:
    with zipfile.ZipFile(files / "eirsat.zip") as z:
        z.extractall(work)
    faults = work / "faults.csv"
    faults.write_text("start,end\n" + "".join(f"{a},{b}\n" for a, b in FAULTS), encoding="utf-8")
    root = work / "EIRSAT-1 Dataset"
    wrong = []
    for i, (says, args) in enumerate([
        ("read tvac_dataset.csv: 4,865,600 samples in 254 channels", [root / "TVAC Test Data" / "tvac_dataset.csv", "--problems", faults, *CLOCK]),
        ("left out 12 files with other columns", [root / "Flight Data", *CLOCK]),
        ("read flighttest_dataset.csv: 5,574,720 samples in 257 channels", [root / "Flight Test Data", *CLOCK]),
        ("read telemetry.xlsx: 7,219,430 samples in 95 channels", [files / "Quetzal-1"]),
    ]):
        began = time.monotonic()
        got = subprocess.run([sys.executable, "-m", "src.chronoscope.cli", "pilot", "start", *map(str, args), "--out", str(work / f"out{i}")],
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        fine = got.returncode == 0 and says in got.stdout
        print(f"{'fine ' if fine else 'WRONG'} {time.monotonic() - began:4.0f} s  {args[0].name}", flush=True)
        if not fine:
            print(got.stdout, got.stderr, sep="\n")
            wrong.append(args[0].name)
    return wrong


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        names = [a for a in sys.argv[1:] if a != "--only-download"]
        files = Path(names[0] if names else folder)
        download(files)
        sys.exit(1 if "--only-download" not in sys.argv and check(files, Path(folder)) else 0)
