"""
The small files that live mode keeps in a store folder: anomalies.jsonl, answers.jsonl, reports.json,
notify_queue.json, alarms_polled.txt, alerts.log.

``pilot watch`` runs for weeks. A crash, a full disk, a power cut or a person editing a file can leave a
half-written line or file behind, and one bad line must not stop every later report. So:

- lines are appended whole, after a line break if an earlier write was cut off mid-line;
- JSON files are replaced in one step (written beside, then renamed), so no reader sees half of one;
- both are on the disk, not only in the computer's memory, before the write counts as done (``to_disk``), so that a power
  cut a moment later cannot leave them empty;
- readers skip lines they cannot read and say which; a JSON file that cannot be read is moved aside
  (``NAME.bad-<time>``) so that it is looked at once instead of tripped over every round.
"""

from __future__ import annotations

import errno
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path


PATIENCE = 3.0  # seconds; readers hold a file open for milliseconds


def when_free(do):
    """
    ``do()``, tried again for a moment while Windows refuses it. There, a file that one process has open cannot be replaced,
    and one that is being replaced cannot be opened, so a dashboard that reads the store could make a live round fail.
    """
    end, wait = time.monotonic() + PATIENCE, 0.005
    while True:
        try:
            return do()
        except PermissionError:
            if time.monotonic() + wait > end:
                raise
        time.sleep(wait)
        wait = min(2 * wait, 0.1)


def replace(tmp: Path, path: Path) -> None:
    """Put the finished file ``tmp`` in the place of ``path`` in one step."""
    when_free(lambda: os.replace(tmp, path))


def to_disk(fh) -> None:
    """Return only when what was written to the open file is on the disk. A disk that cannot take it raises OSError."""
    fh.flush()
    try:
        os.fsync(fh.fileno())
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.ENOTSUP):  # some network folders do not know the call
            raise


def folder_to_disk(folder: Path) -> None:
    """The same for the names in a folder, after a file in it was replaced. Windows has no such call, and NTFS keeps a journal."""
    if os.name == "nt":
        return
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:  # a folder that may be written to but not listed
        return
    try:
        os.fsync(fd)
    except OSError:  # not every file system can; the file itself is on the disk
        pass
    finally:
        os.close(fd)


def append_line(path: Path, line: str) -> None:
    """Append one line (no line breaks inside); first end a line that an interrupted write left open."""
    with open(path, "ab+") as fh:  # appends always go to the end; '+' lets us look at the last byte
        fh.seek(0, os.SEEK_END)
        lead = b""
        if fh.tell():
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) != b"\n":
                lead = b"\n"
        fh.write(lead + line.encode("utf-8") + b"\n")
        to_disk(fh)


def read_lines(path: Path, parse=None) -> tuple[list, list[int]]:
    """
    The JSON objects of a JSON-lines file, and the numbers (from 1) of the lines that are not one.

    With ``parse``, each object is passed through it, and a line whose object it cannot convert counts as
    unreadable too.
    """
    if not path.exists():
        return [], []
    rows, bad = [], []
    for n, text in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not text.strip():
            continue
        try:
            row = json.loads(text)
            if not isinstance(row, dict):
                raise ValueError("not an object")
            rows.append(parse(row) if parse is not None else row)
        except Exception:  # noqa: BLE001 - whatever is wrong with one line, the others still count
            bad.append(n)
    return rows, bad


def write_text(path: Path, text: str) -> None:
    """Replace the file in one step, so that neither a reader nor a power cut ever leaves half of it."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        to_disk(fh)
    replace(tmp, path)
    folder_to_disk(path.parent)


def write_json(path: Path, data) -> None:
    write_text(path, json.dumps(data, indent=1))


def read_json(path: Path, default, log=None):
    """
    The file's JSON if it is of the same kind as ``default`` (a dict or a list), else ``default``.

    A file that cannot be read, or holds the wrong kind, is moved aside so that the next write starts afresh
    and the old content stays for a person to look at.
    """
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:  # includes a bad encoding
        why = f"not JSON ({str(e)[:80]})"
    else:
        if isinstance(data, type(default)):
            return data
        why = f"a {type(data).__name__}, not a {type(default).__name__}"
    aside = path.with_name(f"{path.name}.bad-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}")
    os.replace(path, aside)
    if log is not None:
        log(f"{path.name} could not be read: {why}. Moved to {aside.name}; starting afresh.")
    return default
