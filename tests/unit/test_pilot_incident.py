"""Sealed incident package and its one-file checker (DEC-036, board task p09)."""

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.chronoscope.pilot import incident_verify as iv
from src.chronoscope.pilot.cli import main as pilot
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.incident import load_key, write_key, write_package
from src.chronoscope.pilot.ranking import rank
from src.chronoscope.pilot.store import Store

T0, AT = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-20 12:00")
ROOT = Path(__file__).parents[2]

# RFC 8032, section 7.1, tests 1-3: (secret, public, message, signature)
RFC8032 = [
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
     "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
]
SECRET = bytes.fromhex(RFC8032[0][0])
OTHER = bytes.fromhex(RFC8032[1][0])


@pytest.mark.parametrize("secret,public,message,signature", RFC8032)
def test_ed25519_matches_rfc_8032(secret, public, message, signature):
    secret, public, message, signature = map(bytes.fromhex, (secret, public, message, signature))
    assert iv.public_key(secret) == public
    assert iv.sign(secret, message) == signature
    assert iv.verify(public, message, signature)
    assert not iv.verify(public, message + b"!", signature)
    assert not iv.verify(public, message, signature[:63] + bytes([signature[63] ^ 1]))
    assert not iv.verify(public[:31], message, signature)


def test_ed25519_agrees_with_the_cryptography_library():
    ed = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    key = ed.Ed25519PrivateKey.from_private_bytes(OTHER)
    message = b"incident manifest" * 50
    assert key.sign(message) == iv.sign(OTHER, message)


def _store(tmp_path):
    idx = pd.date_range(T0, periods=288 * 20, freq="5min")
    rng = np.random.default_rng(1)
    data = {f"c{k}": pd.Series(rng.normal(size=len(idx)), index=idx) for k in range(4)}
    data["c1"].loc[AT:AT + pd.Timedelta(minutes=30)] += 25.0
    data["mode"] = pd.Series("SAFE", index=idx, dtype=object)
    s = Store(tmp_path / "sat", create=True)
    s.append(data)
    return s


@pytest.fixture
def package(tmp_path):
    st = _store(tmp_path)
    got = write_package(st, rank(st, AT), tmp_path / "out", secret=SECRET, audit_log=tmp_path / "audit.jsonl")
    return st, got


def _rewrite(src: Path, dst: Path, change):
    """Copy a zip, letting change(name, data) return new bytes, or None to drop the file."""
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dst, "w") as b:
        for info in a.infolist():
            data = change(info.filename, a.read(info.filename))
            if data is not None:
                b.writestr(info.filename, data)
    return dst


def test_package_contents_and_a_clean_check(package, tmp_path):
    st, got = package
    path = got["path"]
    assert path.name == "incident_20260120T120000.zip" and got["signer"] == RFC8032[0][1]
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        ranking = json.loads(z.read("ranking.json"))
        inputs = json.loads(z.read("inputs.json"))
        manifest = json.loads(z.read("manifest.json"))
    assert {"manifest.json", "manifest.sig", "report.html", "report.md", "ranking.json", "inputs.json"} <= names
    assert ranking["ranked"][0]["channel"] == "c1" and ranking["ranked"][0]["unusual"] is True
    evidence = [n for n in names if n.startswith("evidence/")]
    assert len(evidence) == len(ranking["evidence_files"]) and "evidence/01_c1.csv" in evidence
    assert set(inputs["channels"]) == set(st.channels) and len(inputs["channels"]["c0"]["sha256"]) == 64
    assert manifest["incident"]["top"][0] == "c1" and set(manifest["files"]) == names - {"manifest.json",
                                                                                        "manifest.sig"}
    result = iv.verify_package(str(path), RFC8032[0][1])
    assert result["ok"] and result["problems"] == [] and result["files"] == len(names) - 2


def test_any_edit_is_caught(package, tmp_path):
    _st, got = package
    changed = _rewrite(got["path"], tmp_path / "edited.zip",
                       lambda n, d: d.replace(b'"unusual": true', b'"unusual": false') if n == "ranking.json" else d)
    assert iv.verify_package(str(changed))["problems"] == ["changed: ranking.json"]
    dropped = _rewrite(got["path"], tmp_path / "dropped.zip", lambda n, d: None if n == "evidence/01_c1.csv" else d)
    assert "missing: evidence/01_c1.csv" in iv.verify_package(str(dropped))["problems"]
    added = _rewrite(got["path"], tmp_path / "added.zip", lambda n, d: d)
    with zipfile.ZipFile(added, "a") as z:
        z.writestr("evidence/99_extra.csv", "timestamp_utc,value\n")
    assert iv.verify_package(str(added))["problems"] == ["not in the manifest: ['evidence/99_extra.csv']"]


def test_a_reseal_with_another_key_fails_only_when_the_key_is_pinned(package, tmp_path):
    _st, got = package

    def reseal(name, data):
        if name == "manifest.json":
            m = json.loads(data)
            m["signer"]["public_key"] = iv.public_key(OTHER).hex()
            return json.dumps(m, indent=1).encode()
        return data

    first = _rewrite(got["path"], tmp_path / "step.zip", reseal)
    with zipfile.ZipFile(first) as z:
        manifest = z.read("manifest.json")
    forged = _rewrite(first, tmp_path / "forged.zip",
                      lambda n, d: (iv.sign(OTHER, manifest).hex() + "\n").encode() if n == "manifest.sig" else d)
    assert iv.verify_package(str(forged))["ok"]  # valid, but by a different signer
    pinned = iv.verify_package(str(forged), RFC8032[0][1])
    assert not pinned["ok"] and "not by the expected key" in pinned["problems"][0]
    wrong_sig = _rewrite(got["path"], tmp_path / "badsig.zip",
                         lambda n, d: (iv.sign(OTHER, b"x").hex() + "\n").encode() if n == "manifest.sig" else d)
    assert iv.verify_package(str(wrong_sig))["problems"] == ["the signature does not match manifest.json"]


def test_unsafe_paths_are_refused(package, tmp_path):
    _st, got = package
    bad = _rewrite(got["path"], tmp_path / "bad.zip", lambda n, d: d)
    with zipfile.ZipFile(bad, "a") as z:
        z.writestr("../escape.txt", "x")
    assert any(p.startswith("unsafe paths") for p in iv.verify_package(str(bad))["problems"])


def test_unsigned_package_is_intact_but_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv("CHRONOSCOPE_PACKAGE_KEY", raising=False)
    st = _store(tmp_path)
    got = write_package(st, rank(st, AT), tmp_path / "out", secret=load_key())
    assert got["signer"] is None
    result = iv.verify_package(str(got["path"]))
    assert result["ok"] and "unsigned" in result["notes"][0]
    assert not iv.verify_package(str(got["path"]), RFC8032[0][1])["ok"]


def test_the_package_is_in_the_audit_log(package, tmp_path):
    from src.chronoscope.audit.log import AuditEventType, AuditLog

    _st, got = package
    entries = AuditLog(path=tmp_path / "audit.jsonl").entries
    assert len(entries) == 1 and entries[0].event_type == AuditEventType.REPORT_EXPORTED
    assert entries[0].details["manifest_sha256"] == got["manifest_sha256"]


def test_the_checker_runs_alone_with_only_the_standard_library(package, tmp_path):
    _st, got = package
    lone = tmp_path / "elsewhere"
    lone.mkdir()
    shutil.copy(ROOT / "src" / "chronoscope" / "pilot" / "incident_verify.py", lone / "incident_verify.py")
    run = subprocess.run([sys.executable, "-I", "-S", str(lone / "incident_verify.py"), str(got["path"]),
                          "--expect-key", RFC8032[0][1]], capture_output=True, text=True, cwd=lone)
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout.startswith("VALID")
    broken = tmp_path / "not_a_zip.zip"
    broken.write_bytes(b"hello")
    run = subprocess.run([sys.executable, "-I", "-S", str(lone / "incident_verify.py"), str(broken)],
                         capture_output=True, text=True, cwd=lone)
    assert run.returncode == 2 and "CANNOT READ" in run.stderr


def test_cli_key_package_verify(tmp_path, capsys):
    st = _store(tmp_path)
    key = tmp_path / "signing.key"
    assert pilot(["key", "--out", str(key)]) == 0
    pub = capsys.readouterr().out.split("public key: ")[1].split()[0]
    assert len(pub) == 64
    if os.name == "posix":
        assert oct(key.stat().st_mode & 0o777) == "0o600"
    with pytest.raises(PilotError):
        write_key(key)  # never overwritten
    assert pilot(["package", "--store", str(st.root), "--time", "2026-01-20T12:00:00Z", "--key", str(key)]) == 0
    out = capsys.readouterr().out
    assert f"signed by {pub}" in out
    zips = list((st.root / "packages").glob("incident_*.zip"))
    assert len(zips) == 1
    assert pilot(["verify", str(zips[0]), "--expect-key", pub]) == 0
    assert "VALID" in capsys.readouterr().out
    assert pilot(["verify", str(zips[0]), "--expect-key", "00" * 32]) == 1
