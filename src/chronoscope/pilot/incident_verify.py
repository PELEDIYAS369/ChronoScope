# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Check a ChronoScope incident package (DEC-036). One file, Python standard library only, so anyone who
receives a package can check it without installing ChronoScope:

    python incident_verify.py incident_20260120T120000.zip --expect-key <the sender's public key>

A package is a zip with the anomaly report, the ranking, the evidence samples, fingerprints of every input
file, and manifest.json listing the SHA-256 of each of those files. When the sender has a signing key,
manifest.sig holds an Ed25519 signature of manifest.json. The check passes only if

  * every file named in the manifest is there, with the same SHA-256 and size,
  * the zip holds nothing else (no added files, no paths that climb out of the folder),
  * the signature matches manifest.json (when the package is signed),
  * and, with --expect-key, the signer is that key. Without --expect-key a valid signature only shows
    that whoever holds the package's key made it; ask the sender for their public key over another
    channel and pass it, or anyone could re-seal an edited package with a key of their own.

Exit code 0 = the package checks out, 1 = it does not, 2 = it could not be read.

Ed25519 here follows the reference code of RFC 8032 (section 6). It is not constant-time, which does not
matter for checking signatures (no secret is involved). The package writer (incident.py) signs with the
`cryptography` library when it is installed and falls back to this code otherwise.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import PurePosixPath

FORMAT = "chronoscope-incident/1"
MANIFEST = "manifest.json"
SIGNATURE = "manifest.sig"
MAX_MANIFEST_BYTES = 10 * 1024 * 1024

# --------------------------------------------------------------------------- #
# Ed25519 (RFC 8032, section 6 reference code)
# --------------------------------------------------------------------------- #

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _sha512_mod_l(data: bytes) -> int:
    return int.from_bytes(_sha512(data), "little") % _L


def _add(p1, p2):
    a = (p1[1] - p1[0]) * (p2[1] - p2[0]) % _P
    b = (p1[1] + p1[0]) * (p2[1] + p2[0]) % _P
    c = 2 * p1[3] * p2[3] * _D % _P
    d = 2 * p1[2] * p2[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _mul(s: int, point):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _add(q, point)
        point = _add(point, point)
        s >>= 1
    return q


def _equal(p1, p2) -> bool:
    return ((p1[0] * p2[2] - p2[0] * p1[2]) % _P == 0
            and (p1[1] * p2[2] - p2[1] * p1[2]) % _P == 0)


def _recover_x(y: int, sign: int):
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P)
    if x2 % _P == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_GY = 4 * pow(5, _P - 2, _P) % _P
_GX = _recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _compress(point) -> bytes:
    zinv = pow(point[2], _P - 2, _P)
    x, y = point[0] * zinv % _P, point[1] * zinv % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(data: bytes):
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _expand(secret: bytes) -> tuple[int, bytes]:
    if len(secret) != 32:
        raise ValueError("an Ed25519 secret key is 32 bytes")
    h = _sha512(secret)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(secret: bytes) -> bytes:
    """The 32-byte public key of a 32-byte secret key."""
    a, _prefix = _expand(secret)
    return _compress(_mul(a, _G))


def sign(secret: bytes, message: bytes) -> bytes:
    """A 64-byte Ed25519 signature (deterministic, as RFC 8032 specifies)."""
    a, prefix = _expand(secret)
    pub = _compress(_mul(a, _G))
    r = _sha512_mod_l(prefix + message)
    big_r = _compress(_mul(r, _G))
    k = _sha512_mod_l(big_r + pub + message)
    return big_r + int.to_bytes((r + k * a) % _L, 32, "little")


def verify(public: bytes, message: bytes, signature: bytes) -> bool:
    """True when ``signature`` is a valid Ed25519 signature of ``message`` by ``public``."""
    if len(public) != 32 or len(signature) != 64:
        return False
    a = _decompress(public)
    r = _decompress(signature[:32])
    if a is None or r is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = _sha512_mod_l(signature[:32] + public + message)
    return _equal(_mul(s, _G), _add(r, _mul(k, a)))


# --------------------------------------------------------------------------- #
# Package check
# --------------------------------------------------------------------------- #

def _safe_name(name: str) -> bool:
    p = PurePosixPath(name)
    return bool(name) and "\\" not in name and not p.is_absolute() and ".." not in p.parts and ":" not in name


def _read_capped(z: zipfile.ZipFile, name: str, cap: int) -> bytes:
    with z.open(name) as fh:
        data = fh.read(cap + 1)
    if len(data) > cap:
        raise ValueError(f"{name} is larger than {cap} bytes")
    return data


def _hash_capped(z: zipfile.ZipFile, name: str, cap: int) -> tuple[str, int]:
    h, n = hashlib.sha256(), 0
    with z.open(name) as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            n += len(chunk)
            if n > cap:
                return "", n  # longer than the manifest says: stop reading
            h.update(chunk)
    return h.hexdigest(), n


def verify_package(path: str, expect_key: str | None = None) -> dict:
    """
    Check a package. Returns {"ok", "problems", "notes", "signer", "files", "incident"}.

    Raises OSError / zipfile.BadZipFile / ValueError when the file cannot be read as a package at all.
    """
    problems: list[str] = []
    notes: list[str] = []
    expect = expect_key.strip().lower() if expect_key else None
    with zipfile.ZipFile(path) as z:
        names = [i.filename for i in z.infolist()]
        bad = [n for n in names if not _safe_name(n)]
        if bad:
            problems.append(f"unsafe paths in the zip: {bad[:5]}")
        if len(set(names)) != len(names):
            problems.append("the zip names the same file twice")
        if MANIFEST not in names:
            raise ValueError("no manifest.json: this is not a ChronoScope incident package")
        manifest_bytes = _read_capped(z, MANIFEST, MAX_MANIFEST_BYTES)
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        if manifest.get("format") != FORMAT:
            raise ValueError(f"unknown package format {manifest.get('format')!r} (this checker reads {FORMAT})")
        files = manifest.get("files") or {}
        for name, info in sorted(files.items()):
            if name not in names:
                problems.append(f"missing: {name}")
                continue
            digest, size = _hash_capped(z, name, int(info.get("bytes", 0)))
            if size != info.get("bytes") or digest != info.get("sha256"):
                problems.append(f"changed: {name}")
        extra = sorted(set(names) - set(files) - {MANIFEST, SIGNATURE})
        if extra:
            problems.append(f"not in the manifest: {extra[:10]}")

        signer = manifest.get("signer")
        pub_hex = None
        if signer:
            pub_hex = str(signer.get("public_key", "")).lower()
            if signer.get("algorithm") != "Ed25519":
                problems.append(f"unknown signature algorithm {signer.get('algorithm')!r}")
            elif SIGNATURE not in names:
                problems.append("the manifest names a signer but manifest.sig is missing")
            else:
                try:
                    sig = bytes.fromhex(_read_capped(z, SIGNATURE, 1024).decode("ascii").strip())
                    pub = bytes.fromhex(pub_hex)
                except ValueError:
                    problems.append("manifest.sig or the public key is not hexadecimal")
                else:
                    if not verify(pub, manifest_bytes, sig):
                        problems.append("the signature does not match manifest.json")
            if expect and expect != pub_hex:
                problems.append(f"signed by {pub_hex}, not by the expected key {expect}")
            if not expect:
                notes.append("signature checked, but the signer's key was not pinned: pass --expect-key with "
                             "the sender's public key, got from them directly")
        else:
            notes.append("unsigned package: the hashes show the files match the manifest, but anyone could "
                         "have written both")
            if expect:
                problems.append(f"expected a signature by {expect}, but the package is unsigned")
            if SIGNATURE in names:
                problems.append("manifest.sig is present but the manifest names no signer")
    return {"ok": not problems, "problems": problems, "notes": notes, "signer": pub_hex,
            "files": len(files), "incident": manifest.get("incident", {})}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check a ChronoScope incident package (zip).")
    ap.add_argument("package", help="The incident_*.zip file.")
    ap.add_argument("--expect-key", help="The sender's Ed25519 public key (64 hex characters).")
    ap.add_argument("--json", action="store_true", help="Print the result as JSON.")
    a = ap.parse_args(argv)
    try:
        result = verify_package(a.package, a.expect_key)
    except (OSError, zipfile.BadZipFile, ValueError, KeyError, UnicodeDecodeError) as e:
        print(f"CANNOT READ: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(result, indent=1, default=str))
    else:
        inc = result["incident"]
        print(f"{'VALID' if result['ok'] else 'NOT VALID'}: {a.package}")
        if inc:
            print(f"  incident: {inc.get('store')} {inc.get('start')} to {inc.get('end')}")
        print(f"  files in the manifest: {result['files']}")
        print(f"  signer: {result['signer'] or 'none (unsigned)'}")
        for p in result["problems"]:
            print(f"  PROBLEM: {p}")
        for n in result["notes"]:
            print(f"  note: {n}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
