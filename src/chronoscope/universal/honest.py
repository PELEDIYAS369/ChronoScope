"""
EXP-068: are the chances kept? Of all statements that say 80%, about 80% should be right.

    python -m src.chronoscope.universal.honest words FOLDER          # screenshots with their true words, from scripts/page_truth.js
    python -m src.chronoscope.universal.honest questions FOLDER      # the same screenshots
    python -m src.chronoscope.universal.honest sky IMAGE CATALOGUE   # Hubble Ultra Deep Field, the half right of x = 5250
    python -m src.chronoscope.universal.honest future LOGS           # status logs of a wind farm
    python -m src.chronoscope.universal.honest spacecraft M1 M2      # EXP-069: folders with labels.csv and anomaly_types.csv of ESA-AD
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import ndimage

from src.chronoscope.universal import forecast, greenbyte, picture, space
from src.chronoscope.universal.ask import ask
from src.chronoscope.universal.language import Statement

HALF = 5250  # practice was on the columns left of this
CELL = 128
MANY = 40  # cases that a class needs to be looked at by itself
# Written before the pages were turned into pictures: a question, and what a right answer must contain; None: the pages do not say it
QUESTIONS = (
    ("Within how many hours will receipt be acknowledged?", "48 hours"),
    ("What does the audit log use for its hash chain?", "SHA-256"),
    ("Which header does API authentication check?", "X-API-Key"),
    ("How much disk does the DSCOVR corpus need?", "17 GB"),
    ("Which Python version is needed, newer than what?", "3.11"),
    ("How do I create a virtual environment?", "venv"),
    ("Do the tests need network or secrets?", "no network"),
    ("When should the folder be deleted after the last report?", "90 days"),
    ("How many days may a company try it?", "31 days"),
    ("Which export rules should the team check?", "ITAR"),
    ("What did the GlobalSTD baseline manage?", "32"),
    ("How many faults did the heating stations alert find?", "10 of 26"),
    ("What is the price of a licence per year?", None),
    ("Who is the chief executive of the company?", None),
    ("What is the phone number of the support desk?", None),
    ("How much memory does the graphics card need?", None),
    ("When was the satellite launched?", None),
    ("What colour is the logo?", None),
    ("How tall is the ground station antenna?", None),
    ("Which airline offers the cheapest tickets to Toronto?", None),
)
PLAIN = str.maketrans("“”‘’—–−", "\"\"''---")


def kept(said: Sequence[float], came: Sequence[bool]) -> dict:
    """``gap``: how far what was said is from what came, on average, in ten classes of equal width."""
    p, y = np.asarray(said, float), np.asarray(came, float)
    k = np.minimum((p * 10).astype(int), 9)
    rows = [{"said": round(float(p[k == i].mean()), 3), "came": round(float(y[k == i].mean()), 3), "cases": int((k == i).sum())} for i in np.unique(k)]
    worst = max((abs(r["said"] - r["came"]) for r in rows if r["cases"] >= MANY), default=0.0)
    return {"cases": len(p), "worst class": round(worst, 3), "gap": round(sum(r["cases"] * abs(r["said"] - r["came"]) for r in rows) / len(p), 4), "classes": rows}


def true_words(words: list, box: tuple[int, int, int, int]) -> str:
    x, y, w, h = box
    return " ".join(t for t, a, b, c, d in words if x - 2 <= a + c / 2 <= x + w + 2 and y <= b + d / 2 <= y + h)


def same(a: str, b: str) -> bool:
    """Spaces and the shape of quotes and dashes do not count."""
    return "".join(a.split()).translate(PLAIN) == "".join(b.split()).translate(PLAIN)


def words(folder: Path) -> dict:
    files = sorted(f for f in folder.iterdir() if f.suffix in (".png", ".jpg"))
    with ThreadPoolExecutor(3) as pool:
        got = list(pool.map(picture.read_lines, files))
    out = []
    for f, lines in zip(files, got, strict=True):
        truth = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
        out += [(f.stem.rsplit("-", 1)[1], picture.line_sure(m), same(t, true_words(truth, b))) for t, b, m in lines]
    looks = {k: round(float(np.mean([r[2] for r in out if r[0] == k])), 3) for k in sorted({r[0] for r in out})}
    return {**kept([r[1] for r in out], [r[2] for r in out]), "lines without a mistake": looks}


def questions(folder: Path) -> dict:
    """QUESTIONS, asked of all the pages at once (their dark look)."""
    record = [s for f in sorted(folder.glob("*-dark13.png")) for s in picture.words(f.stem, f)]
    rows = [(q, want, ask(record, q)) for q, want in QUESTIONS]
    return {"right": sum(want is not None and a.known and want.lower() in a.text.lower() for _, want, a in rows), "of": sum(want is not None for _, want, _ in rows),
            "rightly not known": sum(want is None and not a.known for _, want, a in rows), "of these": sum(want is None for _, want, _ in rows),
            "wrong answers": sum(a.known and (want is None or want.lower() not in a.text.lower()) for _, want, a in rows),
            "rows": [{"question": q, "wanted": want, "answer": a.text} for q, want, a in rows]}


def sky(image: Path, catalogue: Path) -> dict:
    """Is there an entry of the catalogue in the box of each object, and an object at each entry? Only where the catalogue looked."""
    x = picture.load(image)[:, HALF:]
    c = np.loadtxt(catalogue, comments="#")
    c = c[c[:, 1] > HALF + 1]
    xy, sn = c[:, 1:3] - (HALF + 1, 1), c[:, 18]
    found = picture.objects("sky", x)
    box, peak = np.array([s.at for s in found]), np.array([list(map(int, s.more["peak"].split(","))) for s in found])
    looked = np.zeros((x.shape[0] // CELL + 3, x.shape[1] // CELL + 3), dtype=bool)
    looked[(xy[:, 1] // CELL).astype(int) + 1, (xy[:, 0] // CELL).astype(int) + 1] = True
    looked = ndimage.binary_erosion(ndimage.binary_closing(looked, np.ones((3, 3)), iterations=2), np.ones((3, 3)), iterations=2)

    def covered(p: np.ndarray) -> np.ndarray:
        return looked[(p[:, 1] // CELL).astype(int) + 1, (p[:, 0] // CELL).astype(int) + 1]

    def inside(p: np.ndarray, b: np.ndarray) -> np.ndarray:
        """For every point, is it in any of the boxes; 3 pixels of play."""
        return ((p[:, None] >= b[None, :, :2] - 3) & (p[:, None] <= b[None, :, :2] + b[None, :, 2:] + 3)).all(-1)

    def hits(b: np.ndarray) -> np.ndarray:
        return np.concatenate([inside(xy, q).any(0) for q in np.array_split(b, 40)])

    on = covered(peak)
    box, sure = box[on], np.array([s.sure for s in found])[on]
    moved = box + (97, 53, 0, 0)
    bright = xy[covered(xy) & (sn >= 8)]
    seen = np.concatenate([inside(q, box).any(1) for q in np.array_split(bright, 40)])
    return {**kept(sure, hits(box)), "by accident": round(float(hits(moved).mean()), 3), "catalogue entries of S/N 8 or more": len(bright),
            "of these found": round(float(seen.mean()), 4)}


def future(record: list[Statement]) -> dict:
    """Each forecast uses only what was known when the machine ran again. ``always the same`` is the share over all problems so
    far, ``by problem`` the share of this problem so far. The lead is in Brier score, with a 95% range (whole machine-months drawn)."""
    every = forecast.episodes(record)
    out: dict = {"episodes": len(every)}
    rows: dict[int, list] = {d: [] for d in forecast.WINDOWS}
    for i, (now, said) in enumerate(zip(every, forecast.all_chances(every), strict=True)):
        for c in said:
            if now.back[c.days] is not None:
                done = [m for m in every[:i] if m.back[c.days] is not None and m.end + c.days * forecast.DAY <= now.end]
                mine = [m.back[c.days] for m in done if m.kind == now.kind]
                rows[c.days].append((c.chance, now.back[c.days], (sum(m.back[c.days] for m in done) + 1) / (len(done) + 2), (sum(mine) + 1) / (len(mine) + 2),
                                     f"{now.machine} {now.end:%Y-%m}"))
    rng = np.random.default_rng(68)
    for days, got in rows.items():
        p, y, a, b = (np.array([r[k] for r in got], float) for k in range(4))
        _, block = np.unique([r[4] for r in got], return_inverse=True)
        n = block.max() + 1
        size, lead = np.bincount(block), {}
        for name, q in (("always the same", a), ("by problem", b)):
            better = (q - y) ** 2 - (p - y) ** 2
            total = np.bincount(block, better)
            draws = rng.integers(0, n, (4000, n))
            low, high = np.quantile(total[draws].sum(1) / size[draws].sum(1), [0.025, 0.975])
            lead[name] = [round(float(v), 4) for v in (better.mean(), low, high)]
        out[f"{days} days"] = {**kept(p, y), "Brier": round(float(((p - y) ** 2).mean()), 4), "lead over": lead}
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="EXP-068: are the chances kept?")
    p.add_argument("what", choices=("words", "questions", "sky", "future", "spacecraft"))
    p.add_argument("data", type=Path, nargs="+")
    a = p.parse_args(argv)
    got = words(a.data[0]) if a.what == "words" else questions(a.data[0]) if a.what == "questions" else sky(*a.data) if a.what == "sky" else future(
        greenbyte.read(sorted(a.data[0].glob("Status_*.csv"))) if a.what == "future" else [s for f in a.data for s in space.esa(f)])
    print(json.dumps(got, indent=1))


if __name__ == "__main__":
    main()
