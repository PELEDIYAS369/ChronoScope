# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Sealed incident package (DEC-036, board task p09).

    python -m src.chronoscope.cli pilot key --out chronoscope_signing.key        (once; prints the public key)
    python -m src.chronoscope.cli pilot package --store sat_store --time 2026-01-20T12:00:00Z \\
        --key chronoscope_signing.key
    python -m src.chronoscope.cli pilot verify sat_store/packages/incident_20260120T120000.zip --expect-key <hex>

One zip per anomaly, for a customer, an insurer or an investigation board:

    report.html, report.md     the same report as 'pilot report'
    ranking.json               every channel's score, the window, the reference period, warnings, hints
    evidence/NN_<channel>.csv  the samples of the top channels, 3 days before the window to 1 day after
    inputs.json                rows, time span and SHA-256 of every channel's files in the store, so the
                               exact data behind the answer can be shown later without shipping all of it
    manifest.json              SHA-256 and size of each file above, what made the package, the signer
    manifest.sig               Ed25519 signature of manifest.json (when a signing key is given)

The checker is incident_verify.py: one file, Python standard library only, so a recipient can check a
package without installing ChronoScope.

The signing key is 32 random bytes kept as 64 hex characters in a file (or CHRONOSCOPE_PACKAGE_KEY).
Keep it off shared drives; give recipients the public key through another channel. Without a key the
package is unsigned: its hashes still show nothing changed after it was written, but not who wrote it.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot import incident_verify as iv
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.ranking import RankResult
from src.chronoscope.pilot.store import Store

KEY_ENV = "CHRONOSCOPE_PACKAGE_KEY"
EVIDENCE_CHANNELS = 10
EVIDENCE_BEFORE = pd.Timedelta(days=3)
EVIDENCE_AFTER = pd.Timedelta(days=1)
EVIDENCE_MAX_ROWS = 200_000


# --------------------------------------------------------------------------- #
# Keys
# --------------------------------------------------------------------------- #

def write_key(path: str | Path) -> str:
    """Make a new signing key in a new file readable only by its owner; returns the public key (hex)."""
    path = Path(path)
    secret = os.urandom(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as e:
        raise PilotError(f"{path} exists; a key file is never overwritten") from e
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(secret.hex() + "\n")
    return iv.public_key(secret).hex()


def load_key(path: str | Path | None = None) -> bytes | None:
    """The secret key from a file, else from CHRONOSCOPE_PACKAGE_KEY, else None (unsigned)."""
    if path is not None:
        p = Path(path)
        if not p.exists():
            raise PilotError(f"key file not found: {p}")
        text = p.read_text(encoding="ascii").strip()
    else:
        text = os.environ.get(KEY_ENV, "").strip()
    if not text:
        return None
    try:
        secret = bytes.fromhex(text)
    except ValueError as e:
        raise PilotError("a signing key is 64 hexadecimal characters") from e
    if len(secret) != 32:
        raise PilotError("a signing key is 64 hexadecimal characters")
    return secret


def _sign(secret: bytes, message: bytes) -> bytes:
    try:  # constant-time signing when the cryptography package is installed
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError:
        return iv.sign(secret, message)
    return Ed25519PrivateKey.from_private_bytes(secret).sign(message)


# --------------------------------------------------------------------------- #
# Contents
# --------------------------------------------------------------------------- #

def _iso(t) -> str | None:
    if t is None or (not isinstance(t, str) and pd.isna(t)):
        return None
    return pd.Timestamp(t).isoformat()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe(name: str) -> str:
    return (re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "channel")[:60]


def ranking_record(r: RankResult, hints: list[str], evidence: dict[str, str]) -> dict:
    return {
        "start": _iso(r.start), "end": _iso(r.end),
        "window": [_iso(r.window[0]), _iso(r.window[1])],
        "reference": [_iso(r.reference[0]), _iso(r.reference[1])],
        "ranked": [{"rank": i, "channel": x.channel, "kind": x.kind, "score": round(float(x.shown), 4), "score_5min": round(float(x.score), 4),
                    "unusual": bool(x.flagged), "coverage": round(float(x.coverage), 4), "onset": _iso(x.onset),
                    "onset_late": _iso(x.onset_late), "detail": x.detail}
                   for i, x in enumerate(r.ranked, 1)],
        "operating_condition": list(r.operating),
        "skipped": dict(r.skipped), "warnings": list(r.warnings), "hints": list(hints),
        "evidence_files": evidence,
    }


def evidence_csvs(store: Store, r: RankResult) -> dict[str, tuple[str, bytes]]:
    """{zip name: (channel, CSV bytes)} for the top channels, around the window."""
    a, b = r.window[0] - EVIDENCE_BEFORE, r.window[1] + EVIDENCE_AFTER
    out = {}
    for i, x in enumerate(r.ranked[:EVIDENCE_CHANNELS], 1):
        _kind, part = store.load(x.channel, a, b)
        if len(part) > EVIDENCE_MAX_ROWS:
            part = part.iloc[:EVIDENCE_MAX_ROWS]
        frame = pd.DataFrame({"timestamp_utc": [t.isoformat() for t in part.index], "value": part.to_numpy()})
        out[f"evidence/{i:02d}_{_safe(x.channel)}.csv"] = (x.channel, frame.to_csv(index=False).encode("utf-8"))
    return out


def input_fingerprints(store: Store) -> dict:
    """
    Per channel: rows, first and last time, the SHA-256 of each chunk file, and one SHA-256 for the channel
    (of its chunk digests in time order, each followed by a line break), so that the exact store can be
    recognised later.
    """
    channels = {}
    for name in store.channels:
        chunks = [{"file": c["file"], "sha256": _file_sha256(store.root / c["file"]), "rows": c["rows"]}
                  for c in store.chunks(name)]
        cs = store.meta["chunks"][name]
        channels[name] = {"sha256": _sha256("".join(c["sha256"] + "\n" for c in chunks).encode()),
                          "rows": sum(c["rows"] for c in chunks),
                          "first": _iso(pd.Timestamp(cs[0]["first"])) if cs else None,
                          "last": _iso(pd.Timestamp(cs[-1]["last"])) if cs else None, "chunks": chunks}
    meta = store.root / "meta.json"
    return {"store": store.meta.get("name", store.root.name),
            "meta_sha256": _file_sha256(meta) if meta.exists() else None, "channels": channels}


def _version() -> str:
    from importlib import metadata

    try:
        return metadata.version("chronoscope")
    except metadata.PackageNotFoundError:
        return "source checkout"


# --------------------------------------------------------------------------- #
# Package
# --------------------------------------------------------------------------- #

def write_package(store: Store, r: RankResult, folder: str | Path, *, secret: bytes | None = None,
                  baseline_days: float | None = None, audit_log: str | Path | None = None) -> dict:
    """Write incident_<start>.zip in ``folder``; returns {"path", "manifest_sha256", "signer", "files"}."""
    from src.chronoscope.pilot import report as rp
    from src.chronoscope.pilot.hints import hints as make_hints

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    hints = list(make_hints(store, r))
    evidence = evidence_csvs(store, r)
    contents: dict[str, bytes] = {
        "report.md": rp.markdown(store, r).encode("utf-8"),
        "report.html": rp.html(store, r).encode("utf-8"),
        "ranking.json": json.dumps(ranking_record(r, hints, {k: v[0] for k, v in evidence.items()}),
                                   indent=1, ensure_ascii=False).encode("utf-8"),
        "inputs.json": json.dumps(input_fingerprints(store), indent=1, ensure_ascii=False).encode("utf-8"),
    }
    contents.update({k: v[1] for k, v in evidence.items()})

    pub = iv.public_key(secret).hex() if secret is not None else None
    manifest = {
        "format": iv.FORMAT,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "software": {"chronoscope": _version(), "python": platform.python_version()},
        "incident": {"store": store.meta.get("name", store.root.name), "start": _iso(r.start),
                     "end": _iso(r.end), "baseline_days": baseline_days,
                     "unusual_channels": sum(x.flagged for x in r.ranked),
                     "top": [x.channel for x in r.ranked[:3]]},
        "files": {name: {"sha256": _sha256(data), "bytes": len(data)} for name, data in sorted(contents.items())},
        "signer": {"algorithm": "Ed25519", "public_key": pub} if pub else None,
        "check": "python incident_verify.py <this zip> --expect-key <the sender's public key>",
    }
    manifest_bytes = json.dumps(manifest, indent=1, ensure_ascii=False).encode("utf-8")

    stem = f"incident_{pd.Timestamp(r.start):%Y%m%dT%H%M%S}"
    path, n = folder / f"{stem}.zip", 2
    while path.exists():
        path, n = folder / f"{stem}_{n}.zip", n + 1
    tmp = path.with_suffix(".zip.part")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(iv.MANIFEST, manifest_bytes)
        if secret is not None:
            z.writestr(iv.SIGNATURE, _sign(secret, manifest_bytes).hex() + "\n")
        for name, data in sorted(contents.items()):
            z.writestr(name, data)
    os.replace(tmp, path)

    out = {"path": path, "manifest_sha256": _sha256(manifest_bytes), "signer": pub, "files": len(contents)}
    if audit_log is not None:
        from src.chronoscope.audit.log import AuditEventType, AuditLog

        entry = AuditLog(path=audit_log).record(AuditEventType.REPORT_EXPORTED, "pilot.package", {
            "kind": "incident_package", "package": path.name, "manifest_sha256": out["manifest_sha256"],
            "signer": pub, "files": len(contents), "incident": manifest["incident"]})
        out["audit_entry"] = entry.entry_id
    return out
