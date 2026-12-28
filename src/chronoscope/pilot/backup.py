"""
``pilot backup`` and ``pilot restore``: one zip file that holds a whole store, taken while live mode runs.

**No pause needed.** A chunk file never changes once written, and meta.json is replaced in one step
(``store.py``). So the backup copies the chunks that meta.json lists; if the watch replaced some of them
meanwhile, it reads meta.json again and copies the ones it lacks, until it holds every chunk of one
meta.json. The small files beside it (marks, answers, alerts, reports) are copied as they are then.

**A backup counts only once it has been read back.** It is written under a temporary name, checked, flushed to
the disk and then renamed; older backups are deleted only after that. ``backup.json`` in the zip lists every
file with its SHA-256, and a restore checks each one. The hashes show damage, not who made the file.

Not in the backup: the mapping file, the passwords, the tokens of people (people.py says why), the source's own data, and reports written outside the store.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.guard import FILE as GUARD_FILE, QUEUE as GUARD_QUEUE
from src.chronoscope.pilot.health import STATUS_FILE
from src.chronoscope.pilot.people import PEOPLE_FILE
from src.chronoscope.pilot.sources import now
from src.chronoscope.pilot.state import folder_to_disk, when_free
from src.chronoscope.pilot.store import LOCK_FILE, Store

MANIFEST = "backup.json"
FORMAT = 1
MAX_PASSES = 20  # each pass copies only what the watch replaced during the one before
SPARE = 50_000_000  # bytes to leave free on the disk
_SKIP = {"meta.json", LOCK_FILE, STATUS_FILE, PEOPLE_FILE, GUARD_FILE, GUARD_QUEUE}
# meta.json is added last; the lock, the status and the guard's files are about the running watch
_CHUNK = re.compile(r"^c\d{5,}/\d{6,}\.(parquet|tmp)$")


def _listed(meta: dict) -> list[str]:
    """The channel files that meta.json lists, the newest first: a running watch replaces those soonest."""
    if meta.get("format", 1) == 1:
        return list(meta["channels"].values())
    return sorted((c["file"] for cs in meta["chunks"].values() for c in cs), reverse=True,
                  key=lambda f: PurePosixPath(f).name)


def _others(root: Path, chunks: set[str]) -> list[str]:
    out = []
    for p in sorted(root.rglob("*")):
        name = p.relative_to(root).as_posix()
        if p.is_file() and not p.is_symlink() and name not in _SKIP and name not in chunks \
                and not _CHUNK.match(name) and p.suffix != ".tmp":
            out.append(name)
    return out


def _add(z: zipfile.ZipFile, path: Path, name: str, files: dict) -> bool:
    """Copy one file into the zip and note its hash; False if it is gone."""
    try:
        src = path.open("rb")
    except FileNotFoundError:
        return False
    h, size = hashlib.sha256(), 0
    info = zipfile.ZipInfo(name, now().timetuple()[:6])
    info.compress_type = zipfile.ZIP_STORED if name.endswith((".parquet", ".zip", ".npz")) else zipfile.ZIP_DEFLATED
    with src, z.open(info, "w", force_zip64=True) as dst:
        while block := src.read(1 << 20):
            h.update(block)
            size += len(block)
            dst.write(block)
    files[name] = {"sha256": h.hexdigest(), "bytes": size}
    return True


def _fill(z: zipfile.ZipFile, root: Path) -> dict:
    files: dict[str, dict] = {}
    for _ in range(MAX_PASSES):
        raw = when_free((root / "meta.json").read_bytes)
        meta = json.loads(raw)
        chunks = _listed(meta)
        # a list, not all(...): a missing file must not keep the others from being copied in this pass
        if not [f for f in chunks if f not in files and not _add(z, root / f, f, files)]:
            break
    else:
        raise PilotError(f"{root} changes faster than it can be copied; try again, or stop 'pilot watch' first")
    for name in _others(root, set(chunks)):
        _add(z, root / name, name, files)  # one that is gone by now was the watch's to delete
    z.writestr("meta.json", raw)
    files["meta.json"] = {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
    keep = set(chunks)
    files = {n: f for n, f in files.items() if n in keep or not _CHUNK.match(n)}  # chunks of an earlier pass
    newest = max((cs[-1]["last"] for cs in meta.get("chunks", {}).values() if cs), default=None)
    note = {"format": FORMAT, "made": f"{now():%Y-%m-%dT%H:%M:%SZ}", "store": meta.get("name", root.name),
            "folder": str(root), "newest_sample_ns": newest, "files": files}
    z.writestr(MANIFEST, json.dumps(note, indent=1))
    return note


def backup(root: str | Path, out: str | Path, keep: int | None = None) -> dict:
    """Write ``STORE-<time>.zip`` into ``out``; with ``keep``, then delete this store's older ones beyond that many."""
    if keep is not None and keep < 1:
        raise PilotError("--keep must be 1 or more")
    root, out = Path(root).resolve(), Path(out).resolve()
    if not (root / "meta.json").exists():
        raise PilotError(f"no telemetry store at {root}; run 'pilot ingest' first")
    if out == root or root in out.parents:
        raise PilotError("the backup folder is inside the store; choose one elsewhere, best on another disk")
    out.mkdir(parents=True, exist_ok=True)
    need = 0
    for p in root.rglob("*"):
        try:
            need += p.stat().st_size if p.is_file() else 0
        except FileNotFoundError:
            pass  # the watch deleted it
    free = shutil.disk_usage(out).free
    if free < need + SPARE:
        raise PilotError(f"not enough room in {out}: the store is {need / 1e6:,.0f} MB and {free / 1e6:,.0f} MB are "
                         "free. No backup was made and none was deleted")
    path = out / f"{root.name}-{now():%Y%m%dT%H%M%S%f}Z.zip"
    fd, name = tempfile.mkstemp(prefix=f".{root.name}-", suffix=".part", dir=out)  # readable by its owner only
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w+b") as fh:
            with zipfile.ZipFile(fh, "w") as z:
                note = _fill(z, root)
            fh.flush()
            os.fsync(fh.fileno())
        with zipfile.ZipFile(tmp) as z:
            for n in note["files"]:
                _check(z, n, note["files"][n])
        os.replace(tmp, path)
        folder_to_disk(out)
    finally:
        tmp.unlink(missing_ok=True)
    deleted = _prune(root, out, keep) if keep else []
    return {"path": path, "bytes": path.stat().st_size, "files": len(note["files"]), "deleted": deleted}


def _prune(root: Path, out: Path, keep: int) -> list[Path]:
    """Delete the oldest backups of this store (same folder, as each backup says itself), never other files."""
    own = []
    for p in sorted(out.glob("*.zip"), reverse=True):
        if re.fullmatch(re.escape(root.name) + r"-\d{8}T\d{12}Z\.zip", p.name):
            try:
                with zipfile.ZipFile(p) as z:
                    if _note(z)["folder"] == str(root):
                        own.append(p)
            except (PilotError, OSError, zipfile.BadZipFile):
                pass  # not one of ours, or damaged: for a person to look at
    for p in own[keep:]:
        p.unlink()
    return own[keep:]


def _note(z: zipfile.ZipFile) -> dict:
    try:
        note = json.loads(z.read(MANIFEST))
        if note["format"] > FORMAT:
            raise PilotError("this backup was made by a newer ChronoScope; update ChronoScope to restore it")
        note["files"]["meta.json"], note["folder"]
    except (KeyError, TypeError, ValueError) as e:
        raise PilotError(f"not a ChronoScope backup: {MANIFEST} is missing or cannot be read") from e
    return note


def _check(z: zipfile.ZipFile, name: str, want: dict, to: Path | None = None) -> None:
    """Read one file out of the zip, into ``to`` if given, and compare its hash."""
    h = hashlib.sha256()
    try:
        with z.open(name) as src, open(to or os.devnull, "wb") as dst:
            while block := src.read(1 << 20):
                h.update(block)
                dst.write(block)
    except (KeyError, zipfile.BadZipFile) as e:
        raise PilotError(f"the backup is damaged: {name} is missing or cannot be read") from e
    if h.hexdigest() != want["sha256"]:
        raise PilotError(f"the backup is damaged: {name} is not what was backed up")


def _safe(name: str) -> bool:
    """A plain path below the store: a backup from elsewhere must not write outside it (Windows paths included)."""
    return bool(name) and not re.search(r'[\\:\x00]', name) and not name.startswith("/") \
        and all(part not in ("", ".", "..") for part in name.split("/"))


def restore(path: str | Path, root: str | Path) -> dict:
    """Unpack a backup into ``root``, a folder that must not exist yet or be empty. All of it, or nothing."""
    path, root = Path(path), Path(root).resolve()
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise PilotError(f"{root} is not empty; restore into a new folder, so that nothing is overwritten")
    try:
        z = zipfile.ZipFile(path)
    except FileNotFoundError as e:
        raise PilotError(f"no backup at {path}") from e
    except zipfile.BadZipFile as e:
        raise PilotError(f"{path} is damaged or not a backup") from e
    root.parent.mkdir(parents=True, exist_ok=True)
    with z:
        note = _note(z)
        for name in note["files"]:
            if not _safe(name):
                raise PilotError(f"refused: the backup names a file outside the store ({name!r})")
        # a plain folder: on Windows, Python makes temporary ones that only their maker may open, and they stay so
        # after the rename, so a service under another account could not use the restored store
        new = root.parent / f".{root.name}-{secrets.token_hex(4)}"
        new.mkdir()
        try:
            for name, want in note["files"].items():
                to = new / name
                to.parent.mkdir(parents=True, exist_ok=True)
                _check(z, name, want, to)
            missing = [f for f in _listed(json.loads((new / "meta.json").read_bytes())) if not (new / f).is_file()]
            if missing:
                raise PilotError(f"the backup is incomplete: {len(missing)} channel file(s) are missing, "
                                 f"e.g. {missing[0]}")
            store = Store(new)  # this ChronoScope can read it
            last, channels = store.last_time(), len(store.channels)
            if root.exists():
                root.rmdir()  # it is empty (checked above); Windows cannot rename onto a folder
            os.replace(new, root)
        finally:
            shutil.rmtree(new, ignore_errors=True)  # gone already if all went well
    return {"store": root, "made": note["made"], "channels": channels, "newest_sample": last}
