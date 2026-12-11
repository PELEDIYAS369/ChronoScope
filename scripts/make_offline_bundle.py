"""
Build a folder that installs and runs ChronoScope on a computer with no network (DEC-028).

Run it on a computer WITH network access, with the same operating system, processor type and Python
version (3.11 or newer) as the offline computer:

    python scripts/make_offline_bundle.py --out chronoscope-offline
    python scripts/make_offline_bundle.py --out bundle --extras postgres,kafka,mqtt --zip

Carry the folder (or the zip) across, then on the offline computer:

    sha256sum -c SHA256SUMS             (Windows: see INSTALL.txt)
    ./install.sh                        (Windows: install.ps1)

What goes in: every wheel needed (pip download, binary wheels only), install scripts that never reach a
network (pip --no-index), the pilot example, the quick start, the licence, and the security pack: a CycloneDX
software bill of materials, a pip-audit report and a licence report, made from a test install of this very
bundle. SHA256SUMS covers every file. ``--docker`` also saves the Docker image.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIN = sys.platform == "win32"

INSTALL_SH = """#!/bin/sh
# Installs ChronoScope from this folder only. Nothing is downloaded (pip --no-index).
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
"$PY" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11 or newer is needed"'
"$PY" -m venv chronoscope-env
chronoscope-env/bin/python -m pip install --no-index --find-links wheels "chronoscope[{extras}]"
echo
echo "Installed. Try:  chronoscope-env/bin/chronoscope pilot --help"
echo "Example:         cd example && ../chronoscope-env/bin/chronoscope pilot ingest --store s --config demosat.yaml"
"""

INSTALL_PS1 = """# Installs ChronoScope from this folder only. Nothing is downloaded (pip --no-index).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = if ($env:PYTHON) { $env:PYTHON } else { "python" }
& $py -c "import sys; assert sys.version_info >= (3, 11), 'Python 3.11 or newer is needed'"
& $py -m venv chronoscope-env
& chronoscope-env\\Scripts\\python.exe -m pip install --no-index --find-links wheels "chronoscope[{extras}]"
Write-Host ""
Write-Host "Installed. Try:  chronoscope-env\\Scripts\\chronoscope.exe pilot --help"
"""

README = """ChronoScope offline bundle
==========================

Built:     {built} UTC, from commit {commit}
For:       {system} {machine}, Python {python}
Extras:    {extras_text}

1. Check that nothing changed on the way:
     Linux/macOS:  sha256sum -c SHA256SUMS      (macOS: shasum -a 256 -c SHA256SUMS)
     Windows:      Get-FileHash -Algorithm SHA256 <file>   and compare with SHA256SUMS
   The checksums only show the files match each other; get the SHA256SUMS line for this
   file's own hash from the sender by another channel if you need more than that.

2. Install (no network is used):
     Linux/macOS:  ./install.sh          (set PYTHON=/path/to/python3.12 to choose a Python)
     Windows:      powershell -ExecutionPolicy Bypass -File install.ps1

3. Try it on the invented example satellite:
     cd example
     ../chronoscope-env/bin/chronoscope pilot ingest --store s --config demosat.yaml
     ../chronoscope-env/bin/chronoscope pilot report --store s --time 2026-01-25T14:00:00Z

Security pack (security/): sbom.cdx.json (CycloneDX 1.6, every installed package), pip-audit.txt and
pip-audit.json (known vulnerabilities on the build date), licences.txt, THREAT_MODEL.md.
The audit is a snapshot of the build date; newer advisories are not in it.

Network use after install: none, unless the mapping file names a server to read from. The optional
space-weather step reads a Kp file you provide.
"""


def run(cmd, **kw):
    print("+", " ".join(map(str, cmd)), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def env_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if WIN else "bin/python")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, required=True, help="New folder for the bundle.")
    ap.add_argument("--extras", default="postgres,kafka,mqtt",
                    help="Optional readers to include (default: postgres,kafka,mqtt; '' for none). "
                         "causal and satnogs are GPL/AGPL and are refused.")
    ap.add_argument("--zip", action="store_true", help="Also write OUT.zip.")
    ap.add_argument("--docker", action="store_true", help="Also build and save the Docker image (needs Docker).")
    ap.add_argument("--no-audit", action="store_true", help="Skip pip-audit (it needs network to fetch advisories).")
    a = ap.parse_args(argv)
    extras = [e for e in a.extras.replace(" ", "").split(",") if e]
    if {"causal", "satnogs"} & set(extras):
        raise SystemExit("causal and satnogs pull in GPL/AGPL packages (DEC-023); leave them out of the bundle")
    if a.out.exists():
        raise SystemExit(f"{a.out} exists; give a new folder")
    out = a.out
    wheels, sec = out / "wheels", out / "security"
    wheels.mkdir(parents=True)
    sec.mkdir()
    pip = [sys.executable, "-m", "pip"]

    # 1. ChronoScope's own wheel, then everything it needs, as binary wheels for this computer
    run(pip + ["wheel", "--no-deps", "-w", str(wheels), str(ROOT)])
    want = f"chronoscope[{','.join(extras)}]" if extras else "chronoscope"
    run(pip + ["download", "-d", str(wheels), "--only-binary=:all:", "--find-links", str(wheels), want])
    for f in wheels.iterdir():
        if not f.name.endswith(".whl"):
            raise SystemExit(f"not a wheel: {f.name}; the offline computer could not install it without a compiler")

    # 2. install scripts that never use the network
    joined = ",".join(extras)
    (out / "install.sh").write_text(INSTALL_SH.replace("[{extras}]", f"[{joined}]" if joined else ""),
                                    encoding="utf-8", newline="\n")
    (out / "install.sh").chmod(0o755)
    (out / "install.ps1").write_text(INSTALL_PS1.replace("[{extras}]", f"[{joined}]" if joined else ""),
                                     encoding="utf-8")
    shutil.copytree(ROOT / "examples" / "pilot", out / "example",
                    ignore=shutil.ignore_patterns("__pycache__", "s", "*.pyc"))
    shutil.copytree(ROOT / "integrations", out / "integrations")  # Grafana and Open MCT files (no plugin binaries)
    for doc in ("docs/PILOT_QUICKSTART.md", "LICENSE", "docs/security/THREAT_MODEL.md"):
        shutil.copy(ROOT / doc, (sec if "security" in doc else out) / Path(doc).name)

    # 3. a test install from the bundle alone, which the security pack describes
    with tempfile.TemporaryDirectory() as tmp:
        venv = Path(tmp) / "env"
        run([sys.executable, "-m", "venv", str(venv)])
        py = env_python(venv)
        run([str(py), "-m", "pip", "install", "-q", "--no-index", "--find-links", str(wheels), want])
        run([str(py), "-m", "pip", "check"])
        tools = Path(tmp) / "tools"  # kept apart, so the tools are not in the bill of materials
        run([sys.executable, "-m", "venv", str(tools)])
        tpy = env_python(tools)
        run([str(tpy), "-m", "pip", "install", "-q", "cyclonedx-bom>=7", "pip-audit>=2.7"])
        run([str(tpy), "-m", "cyclonedx_py", "environment", "--of", "JSON", "--sv", "1.6",
             "-o", str(sec / "sbom.cdx.json"), str(py)])
        lic = subprocess.run([str(py), str(ROOT / "scripts" / "check_licences.py")], capture_output=True, text=True)
        (sec / "licences.txt").write_text(lic.stdout + lic.stderr, encoding="utf-8")
        if lic.returncode:
            raise SystemExit("a GPL/AGPL or unknown licence is in the bundle:\n" + lic.stdout[-2000:])
        if not a.no_audit:
            frozen = subprocess.run([str(py), "-m", "pip", "freeze", "--exclude", "chronoscope"],
                                    capture_output=True, text=True, check=True).stdout
            req = Path(tmp) / "req.txt"
            req.write_text(frozen, encoding="utf-8")
            for fmt, name in (("columns", "pip-audit.txt"), ("json", "pip-audit.json")):
                r = subprocess.run([str(tpy), "-m", "pip_audit", "-r", str(req), "--no-deps", "--disable-pip",
                                    "-f", fmt, "-o", str(sec / name)], capture_output=True, text=True)
                if r.returncode not in (0, 1):
                    raise SystemExit(f"pip-audit failed: {r.stderr[-1000:]}")
                if not (sec / name).exists():  # some versions write nothing when nothing is found
                    (sec / name).write_text("[]\n" if fmt == "json" else "", encoding="utf-8")
            found = (sec / "pip-audit.txt").read_text(encoding="utf-8").strip()
            n = len(frozen.splitlines())
            head = (f"pip-audit report, {dt.datetime.now(dt.timezone.utc):%Y-%m-%d} UTC, {n} packages "
                    "(every package in the bundle except ChronoScope itself)\n"
                    "Advisories: PyPI/OSV as of that date. Newer advisories are not in this report.\n\n")
            (sec / "pip-audit.txt").write_text(head + (found + "\n" if found else "No known vulnerabilities found.\n"),
                                              encoding="utf-8")
            print((sec / "pip-audit.txt").read_text(encoding="utf-8"))

    # 4. optional Docker image
    if a.docker:
        run(["docker", "build", "-t", "chronoscope", str(ROOT)])
        with open(out / "chronoscope-docker.tar", "wb") as fh:
            run(["docker", "save", "chronoscope"], stdout=fh)

    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True,
                            text=True).stdout.strip() or "unknown"
    (out / "README.txt").write_text(README.format(
        built=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), commit=commit, system=platform.system(),
        machine=platform.machine(), python=platform.python_version(), extras_text=", ".join(extras) or "none"),
        encoding="utf-8")

    # 5. checksums of everything
    files = sorted(p for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    (out / "SHA256SUMS").write_text("".join(f"{sha256(p)}  {p.relative_to(out).as_posix()}\n" for p in files),
                                    encoding="utf-8", newline="\n")
    summary = {"files": len(files), "wheels": len(list(wheels.glob("*.whl"))),
               "bytes": sum(p.stat().st_size for p in files)}
    if a.zip:
        z = out.with_suffix(".zip")
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(out.rglob("*")):
                if p.is_file():
                    info = zipfile.ZipInfo.from_file(p, p.relative_to(out.parent).as_posix())
                    with open(p, "rb") as fh:
                        zf.writestr(info, fh.read(), zipfile.ZIP_DEFLATED)
        summary["zip"] = str(z)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
