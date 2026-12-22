"""
EXP-031: live one-channel alerts on NASA's labelled SMAP and MSL telemetry (Hundman et al., KDD 2018).

Settings are tuned on MSL and frozen; SMAP is run once.

Method M, per channel, at every step of the test array, from past values of column 0 only:
  jump      distance of the value from the mean of the JUMP steps before it
  envelope  how far the value lies outside the min..max of the ENVELOPE steps before it (0 inside)
  shape     EXP-018's eleven shape features of the last S steps, normal-scored, mean distance to the 5 nearest
            train windows (EXP-025's shape score)
Each error becomes a rarity against the same error over the channel's train array; the channel's rarity is the
largest of the three; an alert is raised where it reaches T.

Baseline B: alert where the value is more than k train SDs (at least SD_FLOOR) from the train mean.

Both: no alerts in the first WARM steps of a test array; alerts at most MERGE steps apart are one alert. Scoring is
ESA-ADB's corrected event-wise F0.5 (as in EXP-015), pooled over a spacecraft's channels.

HONEST LIMITS
- One channel at a time: no cause-finding, and not ChronoScope's rule that needs several channels to agree.
- The train arrays are taken as normal, as the data's authors intend.

CLI:
    python -m src.chronoscope.spacecraft.nasa_smap fetch --out <dir>
    python -m src.chronoscope.spacecraft.nasa_smap tune --data <dir> --json tune.json
    python -m src.chronoscope.spacecraft.nasa_smap test --data <dir> --frozen tune.json --json test.json
The test refuses to run if its output file exists (run once).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from src.chronoscope.spacecraft.detect import corrected_f, intervals, rarities
from src.chronoscope.spacecraft.headsup import K, _Normal, knn_distance, tail_rarity, window_features

LABELS_URL = "https://raw.githubusercontent.com/khundman/telemanom/master/labeled_anomalies.csv"
# NASA's own data.zip (s3 telemanom) answers 403; this public copy holds the same arrays.
ARRAYS_URL = "https://raw.githubusercontent.com/imperial-qore/TranAD/main/data/SMAP_MSL/{part}/{chan}.npy"

JUMP = 10
ENVELOPE = 250
WARM = 250
MERGE = 10
SD_FLOOR = 0.01
SEED = 31
SHAPES = (25, 50, 100)
TS = tuple(np.round(np.arange(1.5, 8.0001, 0.25), 2))
KS = tuple(np.round(np.arange(1.0, 30.0001, 0.5), 1))
N_BOOT = 10_000


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #


@dataclass
class Channel:
    name: str
    spacecraft: str
    train: np.ndarray  # column 0
    test: np.ndarray
    anomalies: list[tuple[int, int]]  # inclusive step ranges
    classes: list[str]


def join_ranges(ranges: list[tuple[int, int]], classes: list[str]) -> tuple[list[tuple[int, int]], list[str]]:
    """Overlapping ranges become one; it keeps the class of the first."""
    out: list[list] = []
    for (a, b), c in sorted(zip(ranges, classes)):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b, c])
    return [(a, b) for a, b, _ in out], [c for _, _, c in out]


def read_labels(text: str) -> dict[str, dict]:
    """One entry per channel; a channel listed twice (P-2) has its labels joined."""
    out: dict[str, dict] = {}
    for row in csv.DictReader(io.StringIO(text)):
        seqs = [tuple(s) for s in json.loads(row["anomaly_sequences"])]
        classes = [c.strip() for c in row["class"].strip("[]").split(",")]
        e = out.setdefault(row["chan_id"], {"spacecraft": row["spacecraft"], "ranges": [], "classes": [],
                                            "num_values": int(row["num_values"])})
        e["ranges"] += seqs
        e["classes"] += classes
    for e in out.values():
        e["ranges"], e["classes"] = join_ranges(e["ranges"], e["classes"])
    return out


def _get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def fetch(out: str) -> dict:
    """Download the label file and every train/test array; check lengths; write manifest.json with SHA-256s."""
    root = Path(out)
    (root / "train").mkdir(parents=True, exist_ok=True)
    (root / "test").mkdir(parents=True, exist_ok=True)
    raw = _get(LABELS_URL)
    (root / "labeled_anomalies.csv").write_bytes(raw)
    labels = read_labels(raw.decode())
    sha = {"labeled_anomalies.csv": hashlib.sha256(raw).hexdigest()}
    for chan, e in sorted(labels.items()):
        for part in ("train", "test"):
            path = root / part / f"{chan}.npy"
            if not path.exists():
                path.write_bytes(_get(ARRAYS_URL.format(part=part, chan=chan)))
            data = path.read_bytes()
            sha[f"{part}/{chan}.npy"] = hashlib.sha256(data).hexdigest()
        n = len(np.load(root / "test" / f"{chan}.npy"))
        if n != e["num_values"]:
            raise ValueError(f"{chan}: test array has {n} values, the label file says {e['num_values']}")
    digest = hashlib.sha256("".join(f"{k} {sha[k]}\n" for k in sorted(sha) if k.endswith(".npy")).encode()).hexdigest()
    manifest = {"labels": LABELS_URL, "arrays": ARRAYS_URL, "arrays_digest": digest, "sha256": sha}
    (root / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def load(root: str, spacecraft: str) -> list[Channel]:
    labels = read_labels((Path(root) / "labeled_anomalies.csv").read_text())
    out = []
    for chan, e in sorted(labels.items()):
        if e["spacecraft"] != spacecraft:
            continue
        tr = np.load(Path(root) / "train" / f"{chan}.npy")[:, 0].astype(float)
        te = np.load(Path(root) / "test" / f"{chan}.npy")[:, 0].astype(float)
        out.append(Channel(chan, spacecraft, tr, te, e["ranges"], e["classes"]))
    return out


# --------------------------------------------------------------------------- #
# Errors and rarities (past values only)
# --------------------------------------------------------------------------- #


def jump_error(x: np.ndarray, w: int = JUMP) -> np.ndarray:
    """|x_t - mean(x_{t-w} .. x_{t-1})|; -1 where fewer than w values came before."""
    c = np.r_[0.0, np.cumsum(x)]
    out = np.full(len(x), -1.0)
    t = np.arange(w, len(x))
    out[t] = np.abs(x[t] - (c[t] - c[t - w]) / w)
    return out


def envelope_error(x: np.ndarray, w: int = ENVELOPE) -> np.ndarray:
    """How far x_t lies outside min..max of the w values before it (0 inside); -1 where fewer than w came before."""
    from scipy.ndimage import maximum_filter1d, minimum_filter1d

    out = np.full(len(x), -1.0)
    if len(x) <= w:
        return out
    # at i: the lowest and highest of x[i .. i+w-1], the w values before x[i+w]
    lo, hi = (f(x, w, origin=-(w // 2))[:len(x) - w] for f in (minimum_filter1d, maximum_filter1d))
    v = x[w:]
    out[w:] = np.maximum(v - hi, 0) + np.maximum(lo - v, 0)
    return out


def shape_rarity(train: np.ndarray, test: np.ndarray, s: int, seed: int = SEED) -> np.ndarray:
    """Rarity of the shape of the last s test values against train windows (0 where the window is not filled)."""
    ft, fx = window_features(train, s).astype(float), window_features(test, s).astype(float)
    ft = ft[s - 1:][np.isfinite(ft[s - 1:]).all(1)]
    out = np.zeros(len(test))
    if len(ft) < 2 * K + 2:
        return out
    pick = np.random.default_rng(seed).permutation(len(ft))
    half = len(ft) // 2
    normal = _Normal(ft[pick[:half]])
    basis = normal(ft[pick[:half]])
    null = np.sort(knn_distance(normal(ft[pick[half:]]), basis))
    ok = np.isfinite(fx).all(1)
    ok[:s - 1] = False
    if ok.any():
        out[ok] = tail_rarity(knn_distance(normal(fx[ok]), basis), null)
    return out


def _rarity(err_test: np.ndarray, err_train: np.ndarray) -> np.ndarray:
    ref = np.sort(err_train[err_train >= 0])
    if not len(ref):
        return np.zeros(len(err_test))
    return rarities(err_test, ref)


def channel_rarity(ch: Channel, s: int) -> np.ndarray:
    """Largest of the jump, envelope and shape rarities at every test step."""
    r = np.maximum(_rarity(jump_error(ch.test), jump_error(ch.train)),
                   _rarity(envelope_error(ch.test), envelope_error(ch.train)))
    return np.maximum(r, shape_rarity(ch.train, ch.test, s))


def baseline_z(ch: Channel) -> np.ndarray:
    return np.abs(ch.test - ch.train.mean()) / max(ch.train.std(), SD_FLOOR)


def trigger(score: np.ndarray, level: float, warm: int = WARM) -> np.ndarray:
    t = score >= level
    t[:warm] = False
    return t


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #


def score_channel(ch: Channel, trig: np.ndarray, merge: int = MERGE, warm: int = WARM) -> dict:
    """Counts for one channel: anomalies found, false alerts, unlabelled steps and how many of them alerted."""
    n = len(ch.test)
    iv = intervals(trig, merge)
    alarm = np.zeros(n, bool)
    for a, b in iv:
        alarm[a:b + 1] = True
    labelled = np.zeros(n, bool)
    for a, b in ch.anomalies:
        labelled[a:b + 1] = True
    found, lead = [], []
    for a, b in ch.anomalies:
        hit = [int(x) for x, y in iv if x <= b and y >= a]
        found.append(bool(hit))
        if hit:
            lead.append(min(hit) - a)
    false = sum(1 for a, b in iv if not labelled[a:b + 1].any())
    free = ~labelled
    free[:warm] = False
    return {"tp": sum(found), "n": len(ch.anomalies), "fp": false, "free": int(free.sum()),
            "quiet": int((free & ~alarm).sum()), "found": found, "lead": lead}


def pooled(rows: list[dict]) -> dict:
    tp, n, fp = (sum(r[k] for r in rows) for k in ("tp", "n", "fp"))
    free, quiet = sum(r["free"] for r in rows), sum(r["quiet"] for r in rows)
    tnr = quiet / free if free else 1.0
    p = tp / (tp + fp) * tnr if tp + fp else 0.0
    return {"found": tp, "anomalies": n, "false_alerts": fp, "tnr": tnr, "precision": p,
            "recall": tp / n if n else 0.0, "f": float(corrected_f(tp, n, fp, tnr))}


def boot_diff(m: list[dict], b: list[dict], n: int = N_BOOT, seed: int = SEED) -> list[float]:
    """95% CI of F(M) - F(B), resampling channels with replacement."""
    keys = ("tp", "n", "fp", "free", "quiet")
    am = np.array([[r[k] for k in keys] for r in m], float)
    ab = np.array([[r[k] for k in keys] for r in b], float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(m), size=(n, len(m)))

    def f(a):
        s = a[idx].sum(1)
        tnr = np.divide(s[:, 4], s[:, 3], out=np.ones(n), where=s[:, 3] > 0)
        return corrected_f(s[:, 0], s[:, 1], s[:, 2], tnr)

    d = f(am) - f(ab)
    return [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))]


# --------------------------------------------------------------------------- #
# Tune and test
# --------------------------------------------------------------------------- #


def tune(chans: list[Channel]) -> dict:
    """Best M setting (S, T) and best B setting (k) by pooled corrected F0.5; ties go to the first in grid order."""
    grid_m = []
    for s in SHAPES:
        rar = [channel_rarity(c, s) for c in chans]
        for t in TS:
            res = pooled([score_channel(c, trigger(r, t)) for c, r in zip(chans, rar)])
            grid_m.append({"S": s, "T": float(t), **res})
    zs = [baseline_z(c) for c in chans]
    grid_b = []
    for k in KS:
        res = pooled([score_channel(c, trigger(z, k)) for c, z in zip(chans, zs)])
        grid_b.append({"k": float(k), **res})
    best_m = max(grid_m, key=lambda r: r["f"])  # max keeps the first of equal values
    best_b = max(grid_b, key=lambda r: r["f"])
    return {"spacecraft": chans[0].spacecraft, "channels": len(chans), "settings_tried": len(grid_m) + len(grid_b),
            "M": best_m, "B": best_b, "grid_M": grid_m, "grid_B": grid_b}


def evaluate(chans: list[Channel], s: int, t: float, k: float) -> dict:
    rm = [score_channel(c, trigger(channel_rarity(c, s), t)) for c in chans]
    rb = [score_channel(c, trigger(baseline_z(c), k)) for c in chans]
    out = {"spacecraft": chans[0].spacecraft, "channels": len(chans), "settings": {"S": s, "T": t, "k": k},
           "M": pooled(rm), "B": pooled(rb), "f_diff_ci": boot_diff(rm, rb)}
    only_m, only_b, by_class = [], [], {}
    for c, a, b in zip(chans, rm, rb):
        for i, (rng_, cls) in enumerate(zip(c.anomalies, c.classes)):
            name = f"{c.name}:{rng_[0]}-{rng_[1]}"
            if a["found"][i] and not b["found"][i]:
                only_m.append(name)
            if b["found"][i] and not a["found"][i]:
                only_b.append(name)
            e = by_class.setdefault(cls, {"anomalies": 0, "M": 0, "B": 0})
            e["anomalies"] += 1
            e["M"] += int(a["found"][i])
            e["B"] += int(b["found"][i])
    out.update(only_M=only_m, only_B=only_b, by_class=by_class,
               lead_M=sorted(x for r in rm for x in r["lead"]), lead_B=sorted(x for r in rb for x in r["lead"]))
    m = out["M"]
    out["pass"] = {"rule1_f_ci_above_0": out["f_diff_ci"][0] > 0, "rule2_half_found": m["found"] * 2 >= m["anomalies"]}
    out["pass"]["all"] = all(out["pass"].values())
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--out", required=True)
    t = sub.add_parser("tune")
    t.add_argument("--data", required=True)
    t.add_argument("--spacecraft", default="MSL")
    t.add_argument("--json", required=True)
    x = sub.add_parser("test")
    x.add_argument("--data", required=True)
    x.add_argument("--spacecraft", default="SMAP")
    x.add_argument("--frozen", required=True)
    x.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        m = fetch(a.out)
        print(f"{len(m['sha256'])} files checked; arrays digest {m['arrays_digest']}")
        return
    if a.cmd == "tune":
        res = tune(load(a.data, a.spacecraft))
        Path(a.json).write_text(json.dumps(res, indent=1))
        print(json.dumps({k: res[k] for k in ("spacecraft", "channels", "settings_tried", "M", "B")}, indent=1))
        return
    out = Path(a.json)
    if out.exists():
        raise SystemExit(f"{out} exists: the test is run once")
    fr = json.loads(Path(a.frozen).read_text())
    res = evaluate(load(a.data, a.spacecraft), int(fr["M"]["S"]), float(fr["M"]["T"]), float(fr["B"]["k"]))
    res["frozen_from"] = fr["spacecraft"]
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("spacecraft", "M", "B", "f_diff_ci", "by_class", "pass")}, indent=1))


if __name__ == "__main__":
    main()
