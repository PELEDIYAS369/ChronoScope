"""'chronoscope --version', status and packages say exactly which program ran."""

import json

import pytest

from src.chronoscope import version as v
from src.chronoscope.cli import main

SHA = "d3fc122a1f9e44094af26518d0588724282b934c"


class _Dist:
    def __init__(self, url):
        self.url = url

    def read_text(self, name):
        return self.url and json.dumps(self.url)


@pytest.mark.parametrize("url, commit", [
    ({"url": f"https://github.com/x/y/archive/{SHA}.zip", "archive_info": {}}, SHA),
    ({"url": "https://github.com/x/y", "vcs_info": {"vcs": "git", "commit_id": SHA}}, SHA),
    ({"url": "https://github.com/x/y/archive/refs/heads/main.zip", "archive_info": {}}, None),  # main moves
    ({"url": "file:///app", "dir_info": {}}, None),
    (None, None),
])
def test_the_commit_comes_from_the_address_pip_kept(monkeypatch, url, commit):
    monkeypatch.setattr(v.metadata, "distribution", lambda name: _Dist(url))
    assert v._commit() == commit


def test_the_code_hash_sees_a_change_but_not_line_endings(tmp_path):
    (tmp_path / "a.py").write_bytes(b"x = 1\ny = 2\n")
    first = v.code(tmp_path)
    (tmp_path / "a.py").write_bytes(b"x = 1\r\ny = 2\r\n")
    assert v.code(tmp_path) == first
    (tmp_path / "a.py").write_bytes(b"x = 1\ny = 3\n")
    assert v.code(tmp_path) != first


@pytest.mark.parametrize("args", [["--version"], ["pilot", "--version"]])
def test_version_option(args, capsys):
    with pytest.raises(SystemExit) as e:
        main(args)
    assert e.value.code == 0 and v.describe() in capsys.readouterr().out
