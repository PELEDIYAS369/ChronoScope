"""
Pictures -> statements: the words in a screenshot or photo of a page, and the bright objects in a photo of the sky.

Very large pictures are worked through in tiles, so that only the picture itself has to fit in memory (a FITS file not even that).
"""

from __future__ import annotations

import csv
import io
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import ndimage

from src.chronoscope.universal.language import Statement

TILE, EDGE = 1024, 64  # pixels; EDGE is seen by both neighbours, so that an object on the border is found once and whole
MESH = 64  # the background is the median of squares of this size, smoothed
SMOOTH = 2.0  # pixels
LEAST = 5.0  # an object stands out this many times the noise of the smoothed picture; below that, practice showed too many that no catalogue has
LEAST_PIXELS = 5
STEP = 0.25  # of one brightness step, the least noise believed in such a photo
SMALL = 2600  # pixels; a screenshot smaller than this is doubled before its words are read
# Times the noise -> how often a catalogue has the object, on the practice half of the Hubble Ultra Deep Field (EXP-068)
STRENGTH, LISTED = (5, 5.6, 6.5, 9, 20, 40), (0.79, 0.85, 0.93, 0.95, 0.98, 0.99)
# Tesseract's lowest mark in a line -> how often such a line had no mistake at all, on 24 practice screenshots (EXP-068)
MARKS, RIGHT = (15, 45, 70, 84, 90, 93, 95), (0.22, 0.27, 0.48, 0.77, 0.87, 0.95, 0.98)


def fits(path: Path) -> np.ndarray:
    """The first picture of a FITS file, left on disk. The first row is the lowest in the sky, as FITS counts."""
    with path.open("rb") as f:
        at = 0
        while block := f.read(2880):
            at += 2880
            cards = [block[i:i + 80].decode("ascii", "replace") for i in range(0, 2880, 80)]
            if at == 2880:
                head = {}
            head |= {c[:8].strip(): c[10:].split("/")[0].strip() for c in cards if c[8:10] == "= "}
            if any(c.startswith("END ") and not c.strip("END ") for c in cards):
                break
    kind = {"8": ">u1", "16": ">i2", "32": ">i4", "-32": ">f4", "-64": ">f8"}.get(head.get("BITPIX", ""))
    if head.get("SIMPLE") != "T" or head.get("NAXIS") != "2" or kind is None:
        raise ValueError(f"{path.name}: only FITS files whose first part is one flat picture can be read")
    return np.memmap(path, dtype=kind, mode="r", offset=at, shape=(int(head["NAXIS2"]), int(head["NAXIS1"])))


def load(path: Path) -> np.ndarray:
    """Brightness, one number per pixel."""
    if path.suffix.lower() in (".fits", ".fit"):
        return fits(path)
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 1_000_000_000  # sky mosaics are far beyond Pillow's usual limit
    with Image.open(path) as im:
        return np.asarray(im if im.mode in ("L", "I;16", "F") else im.convert("L"))


def _mesh(x: np.ndarray, ok: np.ndarray, measure) -> np.ndarray:
    """``measure`` of every square of MESH pixels, smoothly joined to one number per pixel."""
    h, w = (-(-n // MESH) for n in x.shape)
    padded = np.full((h * MESH, w * MESH), np.nan, dtype=np.float32)
    padded[:x.shape[0], :x.shape[1]] = np.where(ok, x, np.nan)
    cells = padded.reshape(h, MESH, w, MESH).transpose(0, 2, 1, 3).reshape(h * w, -1)
    known = np.isfinite(cells).mean(-1) > 0.1
    mesh = np.full(h * w, np.nan, dtype=np.float32)
    mesh[known] = measure(cells[known])
    if not np.isfinite(mesh).any():
        return np.full(x.shape, np.nan, dtype=np.float32)
    mesh = mesh.reshape(h, w)
    near = ndimage.distance_transform_edt(~np.isfinite(mesh), return_distances=False, return_indices=True)
    mesh = ndimage.median_filter(mesh[tuple(near)], 3, mode="nearest")
    rows, cols = ((np.arange(n) + 0.5) / MESH - 0.5 for n in x.shape)
    return ndimage.map_coordinates(mesh, np.meshgrid(rows, cols, indexing="ij"), order=1, mode="nearest")


def _sky(cells: np.ndarray) -> np.ndarray:
    """The level between the objects: the median after what is far above it has been left out three times."""
    cells = cells.copy()
    for _ in range(3):
        m = np.nanmedian(cells, axis=1, keepdims=True)
        spread = 1.4826 * np.nanmedian(np.where(cells <= m, m - cells, np.nan), axis=1, keepdims=True)  # from the dark side only: objects are bright
        cells[cells > m + 2.5 * spread] = np.nan
    return np.nanmedian(cells, axis=1)


def _noise(cells: np.ndarray) -> np.ndarray:
    dark = np.where(cells < 0, -cells, np.nan)
    dark[np.isnan(dark).all(axis=1)] = 0.0
    return 1.4826 * np.nanmedian(dark, axis=1)


def _tile(x: np.ndarray, top: int, left: int) -> tuple[list, list]:
    """(objects, the same found in the picture turned dark for bright): (times the noise, left, top, width, height, x, y, brightness above the background) each."""
    a, b = max(0, top - EDGE), max(0, left - EDGE)
    part = np.asarray(x[a:top + TILE + EDGE, b:left + TILE + EDGE], dtype=np.float32)
    ok = np.isfinite(part) & (part != 0)  # exactly 0 is how mosaics mark places nobody looked at
    if ok.mean() < 0.05:
        return [], []
    flat = np.where(ok, part - _mesh(part, ok, _sky), 0.0)
    smooth = ndimage.gaussian_filter(np.nan_to_num(flat), SMOOTH)
    inside = ndimage.binary_erosion(ok, iterations=4)
    noise = _mesh(smooth, inside, _noise)
    inside &= noise > 0 if x.dtype.kind not in "iu" else np.isfinite(noise)
    if not inside.any():
        return [], []
    noise = np.where(inside, noise, 1.0)
    if x.dtype.kind in "iu":  # a photo in whole steps can look free of noise where it is dark
        noise = np.maximum(noise, STEP)
    out = []
    for sign in (1, -1):
        s = np.where(inside, sign * smooth / noise, 0.0)
        labels, n = ndimage.label(s >= LEAST)
        found = []
        if n:
            sizes = np.bincount(labels.ravel(), minlength=n + 1)
            for k, (box, (r, c)) in enumerate(zip(ndimage.find_objects(labels), ndimage.maximum_position(s, labels, range(1, n + 1)), strict=True), 1):
                y, z = a + int(r), b + int(c)
                if sizes[k] >= LEAST_PIXELS and top <= y < top + TILE and left <= z < left + TILE:
                    found.append((float(s[r, c]), b + box[1].start, a + box[0].start, box[1].stop - box[1].start, box[0].stop - box[0].start, z, y, float(smooth[r, c])))
        out.append(found)
    return out[0], out[1]


def real(found: np.ndarray, false: np.ndarray) -> np.ndarray:
    """The chance that each object of strength ``found`` is one. Noise is as often too dark as too bright, so the "objects" of the
    picture turned dark for bright (``false``) say how many of the found ones are noise."""
    edges = LEAST * 1.15 ** np.arange(60)
    n, m = np.histogram(found, edges)[0], np.histogram(false, edges)[0]
    share = np.maximum.accumulate(1 - np.minimum((m + 0.5) / (n + 1), 0.98))
    top = np.flatnonzero(n >= 20)
    share[(top[-1] if len(top) else 0) + 1:] = share[top[-1]] if len(top) else 0.5  # stronger ones are too few to say more
    share = np.minimum(share, 0.999)
    return share[np.clip(np.searchsorted(edges, found, "right") - 1, 0, len(share) - 1)]


def objects(source: str, x: np.ndarray) -> list[Statement]:
    tiles = [(r, c) for r in range(0, x.shape[0], TILE) for c in range(0, x.shape[1], TILE)]
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda t: _tile(x, *t), tiles))
    found = sorted((o for g, _ in got for o in g), reverse=True)
    false = np.array([o[0] for _, g in got for o in g])
    if not found:
        return []
    strength = np.array([o[0] for o in found])
    sure = np.minimum(real(strength, false), np.interp(strength, STRENGTH, LISTED))  # noise is not the only way to be wrong
    return [Statement("object", source, "bright object", {"at": ",".join(map(str, o[1:5])), "peak": f"{o[5]},{o[6]}", "bright": f"{o[7]:.4g}", "strength": f"{o[0]:.1f}", "sure": f"{p:.3f}"})
            for o, p in zip(found, sure, strict=True)]


def line_sure(marks: list[float]) -> float:
    """The chance that a whole line was read without a mistake."""
    return float(np.interp(min(marks), MARKS, RIGHT))


def read_lines(path: Path) -> list[tuple[str, tuple[int, int, int, int], list[float]]]:
    """(text, place, marks) of every line that Tesseract reads."""
    if not shutil.which("tesseract"):
        raise RuntimeError("reading words in pictures needs the program Tesseract (free, Apache-2.0): see docs/ANY_INPUT.md")
    from PIL import Image
    with Image.open(path) as im:
        grey = im.convert("L")
    zoom = 2 if max(grey.size) < SMALL else 1  # Tesseract was made for scanned paper, where letters are larger than on a screen
    sent = io.BytesIO()
    (grey.resize((grey.width * 2, grey.height * 2), Image.Resampling.LANCZOS) if zoom == 2 else grey).save(sent, "PNG", compress_level=1)
    run = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"], input=sent.getvalue(), capture_output=True, check=False, env={**os.environ, "OMP_THREAD_LIMIT": "2"})
    if run.returncode:
        raise RuntimeError(f"Tesseract could not read {path.name}: {run.stderr.decode(errors='replace').strip()[:200]}")
    lines: dict[tuple, list] = {}
    for r in csv.DictReader(io.StringIO(run.stdout.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r["level"] == "5" and r["text"].strip(" |"):  # a lone | is the border of a table
            lines.setdefault((r["block_num"], r["par_num"], r["line_num"]), []).append(r)
    out = []
    for words in lines.values():
        if not re.search(r"[^\W_]{2}|^\W*\d\W*$", " ".join(r["text"] for r in words)):
            continue  # specks and single letters
        x, y, w, h = (np.array([int(r[k]) for r in words]) // zoom for k in ("left", "top", "width", "height"))
        box = int(x.min()), int(y.min()), int((x + w).max() - x.min()), int((y + h).max() - y.min())
        out.append((" ".join(r["text"].strip() for r in words), box, [float(r["conf"]) for r in words]))
    return sorted(out, key=lambda q: (q[1][1], q[1][0]))


def words(source: str, path: Path) -> list[Statement]:
    return [Statement("text", source, t, {"at": ",".join(map(str, box)), "sure": f"{line_sure(marks):.3f}"}) for t, box, marks in read_lines(path)]
