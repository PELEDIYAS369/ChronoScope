"""
Fail if a GPL or AGPL package, or one whose licence cannot be read, is installed.

Run it in a fresh environment after ``pip install .`` (DEC-023). LGPL, MPL and GPL with the GCC runtime
exception are allowed. This reads package metadata; it is not legal advice.
"""

from __future__ import annotations

import re
import sys
from importlib.metadata import distributions

OURS = {"chronoscope"}
KNOWN: dict[str, str] = {}  # package -> licence, checked by hand, for packages whose metadata says nothing


def licence(meta) -> str:
    """Everything short that the metadata says about the licence."""
    parts = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    parts = [p for p in parts if p != "OSI Approved"]
    parts.append(meta.get("License-Expression") or "")
    text = (meta.get("License") or "").strip()
    parts.append(text.splitlines()[0][:200] if text else "")
    return "; ".join(p for p in parts if p and p.upper() != "UNKNOWN")


def copyleft(text: str) -> bool:
    t = re.sub(r"A?GPL[\w.+-]*\s+WITH\s+GCC-exception[\w.-]*", "", text, flags=re.I)
    t = re.sub(r"LGPL[\w.+-]*|(GNU )?(Lesser|Library) General Public License[^;]*", "", t, flags=re.I)
    return bool(re.search(r"\bA?GPL|Affero|General Public License", t, flags=re.I))


def problems(dists) -> list[str]:
    out = []
    for d in dists:
        name = (d.metadata["Name"] or "").lower()
        if name in OURS:
            continue
        text = KNOWN.get(name) or licence(d.metadata)
        if not text:
            out.append(f"{name}: licence unknown")
        elif copyleft(text):
            out.append(f"{name}: {text}")
    return sorted(out)


def main() -> int:
    dists = list(distributions())
    bad = problems(dists)
    for d in sorted(dists, key=lambda d: d.metadata["Name"].lower()):
        print(f"{d.metadata['Name']:<28} {licence(d.metadata)[:90]}")
    print("\n".join(["", "NOT ALLOWED in the default install:", *bad]) if bad else f"\nOK: {len(dists)} packages")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
