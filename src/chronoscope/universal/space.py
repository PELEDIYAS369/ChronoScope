"""Space data -> statements: a spacecraft's hardware data with its known problems, ESA's problem records, solar flares and geomagnetic storms."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pandas as pd

from src.chronoscope.universal.language import Statement, iso

STORM = 5.0  # Kp from which NOAA speaks of a storm: 5 is G1, 9 is G5
THREE_HOURS = pd.Timedelta(hours=3)


def _event(source: str, text: str, start, end, more: dict[str, str] | None = None) -> Statement:
    return Statement("event", source, text, {"role": "problem", "from": iso(start), "to": iso(end), **(more or {})})


def _watched(source: str, start, end) -> Statement:
    return Statement("watched", source, "", {"from": iso(start), "to": iso(end)})


def esa(folder: Path) -> list[Statement]:
    """The problems of a mission of ESA's Anomalies Dataset (doi 10.5281/zenodo.12528696). Their names are ESA's classes, since the dataset hides the real ones.
    Gaps in the data and invalid stretches are no problems of the spacecraft."""
    labels, kinds = pd.read_csv(folder / "labels.csv"), pd.read_csv(folder / "anomaly_types.csv").set_index("ID")
    for c in ("StartTime", "EndTime"):
        labels[c] = pd.to_datetime(labels[c], format="ISO8601", utc=True).dt.tz_localize(None).dt.as_unit("ns")
    out = [_watched(folder.name, labels.StartTime.min(), labels.EndTime.max())]
    for name, g in sorted(labels.groupby("ID"), key=lambda q: q[1].StartTime.min()):
        k = kinds.loc[name]
        s = _event(folder.name, str(k["Class"]), g.StartTime.min(), g.EndTime.max(), {"id": str(name), "category": str(k["Category"]), "channels": str(g.Channel.nunique())})
        out.append(s if k["Category"] in ("Anomaly", "Rare Event") else Statement("event", s.source, s.text, {**s.more, "role": "stop"}))
    return out


def weather(source: str, path: Path) -> list[Statement]:
    """Two files of NOAA's Space Weather Prediction Center: noaa-planetary-k-index.json and xray-flares-7-day.json."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise ValueError(f"{path.name}: this JSON is not one that can be read yet; NOAA's Kp and X-ray flare files can")
    d = pd.DataFrame(rows)

    def times(c: str) -> pd.Series:
        return pd.to_datetime(d[c], format="ISO8601", utc=True).dt.tz_localize(None).dt.as_unit("ns")
    if {"time_tag", "Kp"} <= set(d):
        t, kp = times("time_tag"), d.Kp.astype(float)
        top = kp.idxmax()
        out = [_watched(source, t.min(), t.max() + THREE_HOURS),
               Statement("column", source, "Kp index", {"kind": "number", "count": str(kp.count()), "empty": str(kp.isna().sum()), "min": f"{kp.min():g}", "min_at": iso(t[kp.idxmin()]),
                                                        "max": f"{kp[top]:g}", "max_at": iso(t[top]), "mean": f"{kp.mean():.3g}", "last": f"{kp.iloc[-1]:g}"})]
        stormy = kp >= STORM
        for _, k in kp[stormy].groupby((stormy != stormy.shift()).cumsum()[stormy]):
            out.append(_event(source, f"geomagnetic storm G{min(int(k.max()) - 4, 5)}", t[k.index[0]], t[k.index[-1]] + THREE_HOURS, {"kp": f"{k.max():g}"}))
        return out
    if {"begin_time", "end_time", "max_time", "max_class"} <= set(d):
        d = d[d.max_class.notna() & d.begin_time.notna() & d.max_time.notna()].reset_index(drop=True)
        if d.empty:
            return []
        a, b = times("begin_time"), times("end_time").fillna(times("max_time"))
        return [_watched(source, a.min(), b.max())] + [
            _event(source, f"solar flare class {c[0]}", x, max(x, y), {"peak_class": c, "peak_at": iso(p)}) for x, y, c, p in zip(a, b, d.max_class, times("max_time"), strict=True)]
    raise ValueError(f"{path.name}: this JSON is not one that can be read yet; NOAA's Kp and X-ray flare files can")


def spacecraft(path: Path) -> list[Statement]:
    """A mapping file of the pilot kit (docs/PILOT_QUICKSTART.md): every channel, every known problem, and the channels that ``pilot rank`` puts first for it."""
    from src.chronoscope.pilot import ranking
    from src.chronoscope.pilot.config import load_config, utc
    from src.chronoscope.pilot.sources import fetch
    from src.chronoscope.pilot.store import Store
    cfg = load_config(path)
    name = "".join(c if c.isalnum() else "_" for c in cfg.name).strip("_")
    with tempfile.TemporaryDirectory() as folder:
        store = Store(folder, create=True)
        store.configure(cfg)
        for batch in fetch(cfg):
            store.append(batch)
        out, first, last = [], [], []
        for c in store.channels:
            kind, s = store.load(c)
            if s.empty:
                continue
            first.append(s.index[0])
            last.append(s.index[-1])
            more = {"kind": "number" if kind == "numeric" else "words", "count": str(len(s)), "empty": "0"}
            if unit := store.meta["units"].get(c):
                more["unit"] = unit
            if kind == "numeric":
                more |= {"min": f"{s.min():.6g}", "min_at": iso(s.idxmin()), "max": f"{s.max():.6g}", "max_at": iso(s.idxmax()), "mean": f"{s.mean():.6g}", "last": f"{s.iloc[-1]:.6g}"}
            else:
                more |= {"different": str(s.nunique()), "most_common": str(s.mode().iloc[0]), "times": str(s.value_counts().iloc[0])}
            out.append(Statement("column", name, c, more))
        if not out:
            raise ValueError(f"{path.name}: no telemetry was found")
        out.append(_watched(name, min(first), max(last)))
        for e in cfg.known_events:
            a, b = utc(e["start"]), utc(e["end"])
            out.append(_event(name, str(e.get("name") or "unnamed problem"), a, b, {"fix": str(e["fix"])} if e.get("fix") else None))
            if e.get("cause"):
                out.append(Statement("cause", name, str(e["cause"]), {"from": iso(a), "by": "the team"}))
            try:
                ranked = ranking.rank(store, a, b).ranked
            except ValueError as why:
                out.append(Statement("text", name, f"channels not ranked: {why}", {"from": iso(a)}))
                continue
            out += [Statement("affected", name, r.channel, {"from": iso(a), "place": str(i), "score": f"{r.shown:.2f}", "unusual": "yes" if r.flagged else "no", "what": r.detail})
                    for i, r in enumerate(ranked[:3], 1)]
    return out
