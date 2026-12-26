"""Videos -> a statement for every new scene, and the words that can be read in it."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np

from src.chronoscope.universal import picture
from src.chronoscope.universal.language import Statement

EVERY = 1.0  # seconds between the frames that are looked at
CHANGED = 0.04  # share of the picture's points that must look different for a new scene
MOST = 600  # scenes


def length(path: Path) -> float:
    run = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)], capture_output=True, check=False)
    try:
        return float(json.loads(run.stdout)["format"]["duration"])
    except (ValueError, KeyError):
        raise ValueError(f"{path.name}: not a video that ffmpeg can read") from None


def read(source: str, path: Path) -> list[Statement]:
    """A scene is told from the one before by how many points changed; its words are read from its last frame, when everything has appeared."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("reading videos needs the program ffmpeg: see docs/ANY_INPUT.md")
    from PIL import Image
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={1 / EVERY}", "-q:v", "2", f"{folder}/%06d.jpg"], check=True, capture_output=True)
        frames = sorted(Path(folder).glob("*.jpg"))
        begins, small = [], None
        for i, f in enumerate(frames):
            with Image.open(f) as im:
                now = np.asarray(im.convert("L").resize((160, 90)), dtype=np.int16)
            if small is None or (np.abs(now - small) > 25).mean() > CHANGED:
                begins.append(i)
            small = now
        begins = begins[:MOST]
        ends = [*begins[1:], len(frames)]
        with ThreadPoolExecutor(2) as pool:
            read_ = list(pool.map(lambda e: picture.words(source, frames[e - 1]), ends))
    out = []
    for a, b, lines in zip(begins, ends, read_, strict=True):
        out.append(Statement("scene", source, "a new picture", {"second": f"{a * EVERY:g}", "until": f"{b * EVERY:g}"}))
        out += [replace(q, more={**q.more, "second": f"{a * EVERY:g}"}) for q in lines]
    return out
