import importlib.util
import subprocess
import sys
import tomllib
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).parents[2]
spec = importlib.util.spec_from_file_location("check_licences", ROOT / "scripts" / "check_licences.py")
cl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cl)


def _dist(name, **fields):
    m = Message()
    m["Name"] = name
    for k, v in fields.items():
        m[k.replace("_", "-")] = v
    return SimpleNamespace(metadata=m)


@pytest.mark.parametrize("field,text,bad", [
    ("Classifier", "License :: OSI Approved :: GNU General Public License v3 (GPLv3)", True),
    ("License_Expression", "AGPL-3.0-or-later", True),
    ("License", "GNU Affero General Public License v3", True),
    ("License", "GPLv3", True),
    ("License_Expression", "BSD-3-Clause AND GPL-3.0-or-later WITH GCC-exception-3.1", False),
    ("Classifier", "License :: OSI Approved :: GNU Lesser General Public License v3 (LGPLv3)", False),
    ("License_Expression", "LGPL-2.1-or-later", False),
    ("License", "MIT", False),
    ("License", "Copyright X\n...mentions the GPL in bundled text...", False),
    ("License", "UNKNOWN", True),
])
def test_licence_rules(field, text, bad):
    assert bool(cl.problems([_dist("x", **{field: text})])) is bad


def test_default_install_has_no_copyleft_dependency():
    p = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    default = " ".join(p["dependencies"])
    assert "tigramite" not in default and "satnogs" not in default
    assert set(p["optional-dependencies"]) == {"causal", "satnogs", "postgres", "kafka", "mqtt", "ncei", "pictures"}


def test_everything_the_pilot_needs_loads_without_the_extras():
    code = ("import sys; sys.modules['tigramite'] = sys.modules['satnogsdecoders'] = None\n"
            "sys.modules['pg8000'] = sys.modules['kafka'] = sys.modules['paho'] = None\n"
            "import src.chronoscope.cli, src.chronoscope.pilot.cli, src.chronoscope.pilot.sources, "
            "src.chronoscope.pilot.watch, src.chronoscope.pilot.storm, src.chronoscope.causal.discovery, "
            "src.chronoscope.pilot.streams, src.chronoscope.pilot.ccsds, "
            "src.chronoscope.api.app\n"
            "import numpy as np\n"
            "try: src.chronoscope.causal.discovery.run_pcmci(np.zeros((9, 2)), ['a', 'b'])\n"
            "except ImportError as e: assert 'chronoscope[causal]' in str(e), e\n"
            "else: raise SystemExit('no error')\n")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
