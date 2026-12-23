"""The version number, the list of changes and the install lines name the same release (docs/RELEASING.md)."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_number_changes_and_install_lines_agree():
    newest = re.search(r"^## (\d+\.\d+\.\d+) \(\d{4}-\d\d-\d\d\)$", _read("CHANGELOG.md"), re.M)[1]
    assert tomllib.loads(_read("pyproject.toml"))["project"]["version"] == newest
    for name in ("README.md", "docs/PILOT_QUICKSTART.md", "docs/OPERATIONS.md"):
        text = _read(name)
        tags = re.findall(r"(?:refs/tags/|ChronoScope@)v([\d.]+\d)", text)
        assert tags and set(tags) == {newest}, name
        assert "refs/heads/main" not in text, name  # main moves: nobody could say what they have
