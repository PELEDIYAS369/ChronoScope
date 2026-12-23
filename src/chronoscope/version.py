"""
Which ChronoScope is this? ``describe()`` says it in one line: ``0.2.0, commit d3fc122a1f9e, code 5b0c9a41e7d2``.

- the version, from pyproject.toml;
- the commit, when it was installed from a GitHub address that names one (pip keeps that address);
- a short hash of the program's own files, however it was installed: two computers with the same ``code`` run the
  same program, and a changed file changes it. Line endings do not count, since Windows may change them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from functools import lru_cache
from importlib import metadata
from pathlib import Path


def _number() -> str:
    try:
        return metadata.version("chronoscope")
    except metadata.PackageNotFoundError:  # run from a copy of the repository
        return "not installed (run from its source)"


def _commit() -> str | None:
    try:
        got = json.loads(metadata.distribution("chronoscope").read_text("direct_url.json") or "{}")
    except (metadata.PackageNotFoundError, ValueError):
        return None
    commit = (got.get("vcs_info") or {}).get("commit_id")
    if commit is None and (m := re.search(r"/archive/([0-9a-f]{40})\.(?:zip|tar\.gz)$", got.get("url") or "")):
        commit = m[1]
    return commit


def code(root: Path) -> str:
    h = hashlib.sha256()
    for name, p in sorted((p.relative_to(root).as_posix(), p) for p in root.rglob("*.py")):
        h.update(f"{name}\0".encode() + hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).digest())
    return h.hexdigest()[:12]


@lru_cache(maxsize=1)  # a running program keeps saying what it was started as, also after its files are replaced
def describe() -> str:
    commit = _commit()
    return f"{_number()}{f', commit {commit[:12]}' if commit else ''}, code {code(Path(__file__).parent)}"


class Version(argparse.Action):
    """``--version``. argparse's own needs the text before it is asked for, and hashing the files takes a moment."""

    def __init__(self, option_strings, dest, **kw):
        super().__init__(option_strings, argparse.SUPPRESS, nargs=0, help="Say exactly which ChronoScope this is.")

    def __call__(self, parser, *_):
        print(f"ChronoScope {describe()}")
        parser.exit()
