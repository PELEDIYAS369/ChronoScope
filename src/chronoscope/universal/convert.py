"""Any file -> statements in the one language."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from src.chronoscope.universal import greenbyte, language, picture, space, table, video
from src.chronoscope.universal.language import Statement

PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")
SKY = (".fits", ".fit")
VIDEOS = (".mp4", ".mov", ".mkv", ".webm", ".avi")
TABLES = (".csv", ".tsv", ".parquet")
TEXTS = (".txt", ".md", ".log")
MOST_OBJECTS = 20_000  # the strongest ones; how many there were is in the source line


def _hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def convert(path: Path, name: str | None = None, look_for: str | None = None) -> list[Statement]:
    """``look_for``: "objects" for a photo of the sky, "words" for a page. Without it, FITS files are searched for objects and other pictures for words."""
    if path.is_dir():
        if not (path / "labels.csv").exists():
            raise ValueError(f"{path.name}: a folder can be read if it holds labels.csv and anomaly_types.csv of ESA's Anomalies Dataset")
        return [Statement("source", path.name, path.name, {"type": "problem record", "sha256": _hash(path / "labels.csv")}), *space.esa(path)]
    kind = path.suffix.lower()
    name = name or re.sub(r"\W+", "_", path.stem)
    about = {"sha256": _hash(path), "bytes": str(path.stat().st_size)}
    if kind == ".rec":
        return language.loads(path.read_text(encoding="utf-8"))
    if kind in PICTURES + SKY:
        look_for = look_for or ("objects" if kind in SKY else "words")
        x = picture.load(path)
        about = {"type": "image", "width": str(x.shape[1]), "height": str(x.shape[0]), "looked_for": look_for, **about}
        if look_for == "objects":
            got = picture.objects(name, x)
            about["found"] = str(len(got))
            got = got[:MOST_OBJECTS]
        else:
            got = picture.words(name, path)
    elif kind in VIDEOS:
        about = {"type": "video", "seconds": f"{video.length(path):.1f}", **about}
        got = video.read(name, path)
    elif kind in TABLES:
        with path.open(encoding="utf-8-sig", errors="replace") as f:
            log = kind == ".csv" and f.readline().startswith("# This file was exported by Greenbyte")
        got = greenbyte.read([path]) if log else table.read(name, path)
        about = {"type": "log" if log else "table", **about}
    elif kind in (".yaml", ".yml"):
        got, about = space.spacecraft(path), {"type": "spacecraft", **about}
    elif kind == ".json":
        got, about = space.weather(name, path), {"type": "space weather", **about}
    elif kind in TEXTS:
        about = {"type": "text", **about}
        got = [Statement("text", name, t.strip(), {"line": str(n)}) for n, t in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if t.strip()]
    else:
        raise ValueError(f"{path.name}: this kind of file cannot be read yet; pictures, FITS, videos, CSV, Parquet, plain text, the pilot kit's mapping files and NOAA's Kp and flare files can")
    return [Statement("source", name, path.name, about), *got]
