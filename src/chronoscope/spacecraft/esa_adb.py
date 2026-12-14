"""
ESA Anomalies Dataset (ESA-AD) loader and per-event channel diagnosis.

Naming (DEC-033): ESA-AD is the data; ESA-ADB is the benchmark built on it (its split,
metrics and baselines). The module keeps its old file name so imports do not break.

This is ChronoScope's first path onto REAL spacecraft housekeeping telemetry
(DEC-014). The ESA Anomalies Dataset holds telemetry from ESA missions with
anomalies annotated by spacecraft operations engineers:

    Kotowski et al., "European Space Agency Dataset and Benchmark for
    Real-World Anomaly Detection in Spacecraft Time Series", DMLR 2026.
    Data: https://doi.org/10.5281/zenodo.12528696

Expected raw layout (one folder per mission, as downloaded from Zenodo)::

    ESA-Mission1/
        channels/<channel>.zip       pickled pandas DataFrame, DatetimeIndex, one column = <channel>
        telecommands/<tc>.zip        pickled pandas DataFrame, index = execution timestamps
        labels.csv                   ID, Channel, StartTime, EndTime
        anomaly_types.csv            ID, Category (Anomaly | Rare Event | Communication Gap | ...)
        channels.csv                 Channel, ..., Target (YES | NO)       [optional]
        telecommands.csv             Telecommand, Priority                 [optional]

What this module does for one annotated event (DEC-003 "which parameter
deviated first, and how did it propagate"):

1. Cut an aligned window of the event's channels around the event, resampled
   by zero-order hold (the same convention ESA-ADB uses).
2. ``onset_order``: rank channels by when each first left its own pre-event
   baseline (robust z-score), so the earliest-deviating channel is the
   root-cause candidate.
3. List telecommands executed shortly before the first deviation -- the
   operator's first question is "did we cause this?".
4. Optionally run PCMCI (tigramite) on the window for directed, lagged links.

HONEST LIMITS
- ESA anonymised the timelines (paper, Sec. 2), so these timestamps can NOT be
  joined with real space-weather data. Space-weather attribution needs a
  telemetry source with real dates (e.g. a CubeSat pilot or SatNOGS).
- Onset order is evidence, not proof: a channel can deviate first because it is
  sampled faster or is more sensitive, not because it is the cause.
- SECURITY: the dataset ships as pickles. ``pandas.read_pickle`` can execute
  code, so only load files downloaded from the official Zenodo record.

CLI:
    python -m src.chronoscope.spacecraft.esa_adb --root <ESA-Mission1> --list
    python -m src.chronoscope.spacecraft.esa_adb --root <ESA-Mission1> --event id_12 [--pcmci]
    python -m src.chronoscope.spacecraft.esa_adb --root <ESA-Mission1> --all --json out.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

DIAGNOSABLE_CATEGORIES = ("Anomaly", "Rare Event")
PICKLE_EXT = ".zip"


# --------------------------------------------------------------------------- #
# Data objects
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class AnomalyEvent:
    """One annotated event: an ID spanning one or more channels."""

    event_id: str
    category: str
    channels: tuple[str, ...]
    start: pd.Timestamp
    end: pd.Timestamp

    @property
    def duration(self) -> pd.Timedelta:
        return self.end - self.start


@dataclass(frozen=True)
class ChannelOnset:
    """When a channel first left its pre-event baseline."""

    channel: str
    onset: pd.Timestamp | None
    peak_z: float
    lead_seconds: float | None  # onset - event.start; negative = before the label starts
    labelled: bool  # True if engineers labelled this channel as part of the event
    threshold: float = float("nan")  # z threshold used for this channel (per-channel when calibrated)

    @property
    def evidence(self) -> float:
        """Peak |z| relative to the channel's own threshold (>1 = deviated)."""
        if not np.isfinite(self.threshold) or self.threshold <= 0:
            return float("nan")
        return self.peak_z / self.threshold


@dataclass
class EventDiagnosis:
    event: AnomalyEvent
    onsets: list[ChannelOnset]
    telecommands_before: list[tuple[str, pd.Timestamp]]
    causal_edges: list[dict] = field(default_factory=list)
    window_start: pd.Timestamp | None = None
    window_end: pd.Timestamp | None = None

    @property
    def first(self) -> ChannelOnset | None:
        for o in self.onsets:
            if o.onset is not None:
                return o
        return None

    def to_dict(self) -> dict:
        ev = asdict(self.event)
        ev["start"], ev["end"] = str(self.event.start), str(self.event.end)
        ev["channels"] = list(self.event.channels)
        return {
            "event": ev,
            "window": [str(self.window_start), str(self.window_end)],
            "onsets": [
                {**asdict(o), "onset": None if o.onset is None else str(o.onset)}
                for o in self.onsets
            ],
            "first_deviation": None if self.first is None else self.first.channel,
            "telecommands_before": [[tc, str(ts)] for tc, ts in self.telecommands_before],
            "causal_edges": self.causal_edges,
        }

    def summary(self) -> str:
        ev = self.event
        lines = [
            f"Event {ev.event_id} ({ev.category}) {ev.start} -> {ev.end} "
            f"on {len(ev.channels)} labelled channel(s)",
        ]
        first = self.first
        if first is None:
            lines.append("  No channel left its baseline in the window (try a lower --k).")
        else:
            lines.append(f"  First deviation: {first.channel} at {first.onset} "
                         f"({_fmt_lead(first.lead_seconds)} the label start)"
                         + ("" if first.labelled else "  [NOT a labelled channel]"))
        lines.append("  Onset order:")
        for o in self.onsets:
            if o.onset is None:
                continue
            tag = "labelled" if o.labelled else "context"
            lines.append(f"    {o.channel:<24} {str(o.onset):<20} {_fmt_lead(o.lead_seconds):>16}"
                         f"  peak |z| {o.peak_z:6.1f}  ({tag})")
        quiet = [o.channel for o in self.onsets if o.onset is None]
        if quiet:
            lines.append(f"  Did not deviate: {', '.join(quiet)}")
        if self.telecommands_before:
            tcs = ", ".join(f"{tc} @ {ts}" for tc, ts in self.telecommands_before[:10])
            lines.append(f"  Telecommands just before the first deviation: {tcs}")
        else:
            lines.append("  No telecommands just before the first deviation.")
        if self.causal_edges:
            lines.append("  PCMCI links (source -> target, lag in samples, strength):")
            for e in self.causal_edges[:15]:
                lines.append(f"    {e['source']} -> {e['target']}  lag {e['lag']}  {e['strength']:+.2f}")
        lines.append("  (Onset order is evidence for a root cause, not proof.)")
        return "\n".join(lines)


def _fmt_lead(lead: float | None) -> str:
    if lead is None:
        return "n/a"
    sign = "before" if lead < 0 else "after"
    secs = abs(lead)
    if secs < 120:
        txt = f"{secs:.0f} s"
    elif secs < 7200:
        txt = f"{secs / 60:.1f} min"
    else:
        txt = f"{secs / 3600:.1f} h"
    return f"{txt} {sign}"


# --------------------------------------------------------------------------- #
# Mission loader
# --------------------------------------------------------------------------- #


class ESAMission:
    """Read-only view of one ESA-AD mission folder."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        for required in ("channels", "labels.csv", "anomaly_types.csv"):
            if not (self.root / required).exists():
                raise FileNotFoundError(
                    f"{self.root} is not an ESA-AD mission folder: missing {required}")
        self._labels = pd.read_csv(self.root / "labels.csv")
        self._labels["ID"] = self._labels["ID"].astype(str)
        self._labels["Channel"] = self._labels["Channel"].astype(str)
        self._labels["StartTime"] = _to_naive_utc(self._labels["StartTime"])
        self._labels["EndTime"] = _to_naive_utc(self._labels["EndTime"])
        types = pd.read_csv(self.root / "anomaly_types.csv")
        types["ID"] = types["ID"].astype(str)
        self._category = dict(zip(types["ID"], types["Category"].astype(str)))

    # -- inventory ---------------------------------------------------------- #

    @property
    def channels(self) -> list[str]:
        return sorted(p.name[: -len(PICKLE_EXT)] for p in (self.root / "channels").glob(f"*{PICKLE_EXT}"))

    @property
    def telecommands(self) -> list[str]:
        folder = self.root / "telecommands"
        if not folder.exists():
            return []
        return sorted(p.name[: -len(PICKLE_EXT)] for p in folder.glob(f"*{PICKLE_EXT}"))

    def target_channels(self) -> list[str]:
        """Channels ESA marks as targets (all channels if channels.csv is absent)."""
        path = self.root / "channels.csv"
        if not path.exists():
            return self.channels
        meta = pd.read_csv(path)
        if "Target" not in meta.columns:
            return self.channels
        return sorted(meta.loc[meta["Target"].astype(str).str.upper() == "YES", "Channel"].astype(str))

    def telecommand_priorities(self) -> dict[str, int]:
        path = self.root / "telecommands.csv"
        if not path.exists():
            return {}
        meta = pd.read_csv(path)
        return dict(zip(meta["Telecommand"].astype(str), meta["Priority"].astype(int)))

    def events(self, categories: tuple[str, ...] | None = DIAGNOSABLE_CATEGORIES) -> list[AnomalyEvent]:
        out = []
        for event_id, rows in self._labels.groupby("ID", sort=False):
            category = self._category.get(event_id, "Unknown")
            if categories is not None and category not in categories:
                continue
            out.append(AnomalyEvent(
                event_id=event_id,
                category=category,
                channels=tuple(sorted(rows["Channel"].unique())),
                start=rows["StartTime"].min(),
                end=rows["EndTime"].max(),
            ))
        out.sort(key=lambda e: e.start)
        return out

    def event(self, event_id: str) -> AnomalyEvent:
        for ev in self.events(categories=None):
            if ev.event_id == str(event_id):
                return ev
        raise KeyError(f"no event with ID {event_id!r}")

    # -- raw series --------------------------------------------------------- #

    def read_channel(self, name: str, start=None, end=None) -> pd.Series:
        """One channel as a float Series on a naive-UTC DatetimeIndex."""
        return _read_series(self.root / "channels" / f"{name}{PICKLE_EXT}", name, start, end)

    def read_telecommand(self, name: str, start=None, end=None) -> pd.DatetimeIndex:
        """Execution timestamps of one telecommand."""
        s = _read_series(self.root / "telecommands" / f"{name}{PICKLE_EXT}", name, start, end)
        return s.index

    def window(self, event: AnomalyEvent, *, channels: list[str] | None = None,
               before: pd.Timedelta = pd.Timedelta(hours=6),
               after: pd.Timedelta = pd.Timedelta(hours=1),
               freq: str = "30s") -> pd.DataFrame:
        """Aligned (zero-order-hold) window of channels around an event."""
        channels = list(channels) if channels else list(event.channels)
        w_start = (event.start - before).floor(freq)
        w_end = (event.end + after).ceil(freq)
        grid = pd.date_range(w_start, w_end, freq=freq)
        cols = {}
        for ch in channels:
            # read a little extra history so the first grid point has a held value
            s = self.read_channel(ch, w_start - pd.Timedelta(freq) * 20, w_end)
            if s.empty:
                continue
            s = s[~s.index.duplicated(keep="last")].sort_index()
            cols[ch] = s.reindex(s.index.union(grid)).ffill().reindex(grid)
        return pd.DataFrame(cols, index=grid)


def _to_naive_utc(values: pd.Series) -> pd.Series:
    ts = pd.to_datetime(values, utc=True, format="mixed")
    return ts.dt.tz_localize(None)


def _read_series(path: Path, name: str, start, end) -> pd.Series:
    obj = pd.read_pickle(path)  # official ESA-AD format; see SECURITY note above
    if isinstance(obj, pd.DataFrame):
        col = name if name in obj.columns else obj.columns[0]
        s = obj[col]
    else:
        s = pd.Series(obj)
    idx = pd.to_datetime(s.index, utc=True).tz_localize(None)
    s = pd.Series(pd.to_numeric(s.to_numpy(), errors="coerce"), index=idx, name=name).sort_index()
    if start is not None or end is not None:
        s = s.loc[start:end]
    return s


# --------------------------------------------------------------------------- #
# Diagnosis
# --------------------------------------------------------------------------- #


def onset_order(window: pd.DataFrame, event_start: pd.Timestamp, *,
                labelled: tuple[str, ...] = (), baseline_end_margin: pd.Timedelta = pd.Timedelta(minutes=30),
                k: float = 4.0, min_run: int = 2, calibrate: bool = False,
                calib_frac: float = 0.3, calib_margin: float = 1.25,
                rank: str = "time") -> list[ChannelOnset]:
    """
    Rank channels by when (or how strongly) they left their own baseline.

    Baseline = samples before ``event_start - baseline_end_margin``. A channel's
    onset is the first time at or after the baseline end where its robust
    z-score (median / 1.4826*MAD) exceeds its threshold for ``min_run``
    consecutive samples. Channels flat over the baseline count any change as a
    deviation. Channels that never deviate get onset None and sort last.

    calibrate=True (DEC-016): the baseline is split; the median/MAD come from the
    first (1 - calib_frac) and the last ``calib_frac`` is a quiet hold-out. Each
    channel's threshold becomes max(k, calib_margin * the highest z it sustained
    for ``min_run`` samples in the hold-out), so a channel that is routinely
    noisy must exceed its own normal noise before it counts. This stops noisy
    channels from "deviating first" at the edge of the search window (EXP-008).

    rank="time" orders deviating channels by onset; rank="evidence" by peak z
    relative to the channel's threshold (strongest departure first).
    """
    if rank not in ("time", "evidence"):
        raise ValueError("rank must be 'time' or 'evidence'")
    baseline_end = event_start - baseline_end_margin
    results = []
    for ch in window.columns:
        x = window[ch].astype(float)
        base = x[x.index < baseline_end].dropna()
        after = x[x.index >= baseline_end]
        if base.empty or after.dropna().empty:
            results.append(ChannelOnset(ch, None, float("nan"), None, ch in labelled))
            continue
        fit, hold = base, None
        if calibrate and len(base) >= 10:
            cut = int(len(base) * (1 - calib_frac))
            fit, hold = base.iloc[:cut], base.iloc[cut:]
        med, scale = _robust_center_scale(fit)
        thr = k
        if hold is not None and len(hold) >= min_run:
            zc = ((hold - med) / scale).abs()
            sustained = float(zc.rolling(min_run).min().max())
            if np.isfinite(sustained):
                thr = max(k, calib_margin * sustained)
        z = ((after - med) / scale).abs()
        hot = (z > thr).astype(int)
        run = hot.groupby((hot != hot.shift()).cumsum()).cumsum() * hot
        hit = run[run >= min_run]
        peak = float(np.nanmax(z.to_numpy())) if z.notna().any() else float("nan")
        peak = min(peak, 1e6)
        if hit.empty:
            results.append(ChannelOnset(ch, None, peak, None, ch in labelled, thr))
            continue
        # onset = start of the first qualifying run
        pos = after.index.get_loc(hit.index[0]) - (min_run - 1)
        onset = after.index[max(pos, 0)]
        lead = (onset - event_start).total_seconds()
        results.append(ChannelOnset(ch, onset, peak, lead, ch in labelled, thr))
    if rank == "time":
        results.sort(key=lambda o: (o.onset is None, o.onset or pd.Timestamp.max, -o.peak_z))
    else:
        results.sort(key=lambda o: (o.onset is None, -(o.evidence if np.isfinite(o.evidence) else 0.0),
                                    o.onset or pd.Timestamp.max))
    return results


def _robust_center_scale(base: pd.Series) -> tuple[float, float]:
    med = float(base.median())
    scale = 1.4826 * float((base - med).abs().median())
    if not np.isfinite(scale) or scale == 0:
        scale = float(base.std(ddof=0))
    if not np.isfinite(scale) or scale == 0:
        scale = max(abs(med), 1.0) * 1e-9  # flat baseline: any change is a deviation
    return med, scale


def diagnose_event(mission: ESAMission, event: AnomalyEvent | str, *,
                   context_channels: list[str] | None = None,
                   before: pd.Timedelta = pd.Timedelta(hours=6),
                   after: pd.Timedelta = pd.Timedelta(hours=1),
                   freq: str = "30s", k: float = 4.0,
                   tc_lookback: pd.Timedelta = pd.Timedelta(minutes=30),
                   tc_min_priority: int | None = None,
                   pcmci: bool = False, tau_max: int = 5,
                   search_lead: pd.Timedelta = pd.Timedelta(minutes=30),
                   calibrate: bool = False, rank: str = "time") -> EventDiagnosis:
    """Full diagnosis of one event (see module docstring)."""
    if isinstance(event, str):
        event = mission.event(event)
    channels = list(event.channels) + [c for c in (context_channels or []) if c not in event.channels]
    win = mission.window(event, channels=channels, before=before, after=after, freq=freq)
    onsets = onset_order(win, event.start, labelled=event.channels, k=k,
                         baseline_end_margin=search_lead, calibrate=calibrate, rank=rank)

    first = next((o for o in onsets if o.onset is not None), None)
    anchor = first.onset if first is not None else event.start
    prios = mission.telecommand_priorities()
    tcs = []
    for tc in mission.telecommands:
        if tc_min_priority is not None and prios.get(tc, 0) < tc_min_priority:
            continue
        for ts in mission.read_telecommand(tc, anchor - tc_lookback, anchor):
            tcs.append((tc, ts))
    tcs.sort(key=lambda p: p[1], reverse=True)  # most recent first

    edges: list[dict] = []
    if pcmci and win.shape[1] >= 2:
        edges = _window_pcmci(win, tau_max=tau_max)

    return EventDiagnosis(event=event, onsets=onsets, telecommands_before=tcs,
                          causal_edges=edges, window_start=win.index.min(), window_end=win.index.max())


def _window_pcmci(win: pd.DataFrame, *, tau_max: int) -> list[dict]:
    from src.chronoscope.causal.discovery import run_pcmci

    usable = [c for c in win.columns if win[c].std(skipna=True) > 0]
    if len(usable) < 2:
        return []
    z = (win[usable] - win[usable].mean()) / win[usable].std()
    graph = run_pcmci(z.to_numpy(), usable, tau_max=tau_max, pc_alpha=0.01, min_strength=0.1)
    edges = [{"source": e.source, "target": e.target, "lag": e.lag,
              "strength": e.strength, "p": e.p_value} for e in graph.edges()
             if e.source != e.target]  # self-persistence is not a root-cause link
    edges.sort(key=lambda e: -abs(e["strength"]))
    return edges


def summarize_diagnoses(diags: list[EventDiagnosis]) -> dict:
    """Aggregate numbers for an EXP-008-style write-up."""
    n = len(diags)
    with_onset = [d for d in diags if d.first is not None]
    first_labelled = [d for d in with_onset if d.first.labelled]
    lead_before = [d for d in with_onset if (d.first.lead_seconds or 0) < 0]
    with_tc = [d for d in with_onset if d.telecommands_before]
    multi = [d for d in diags if len(d.event.channels) >= 2]
    multi_onset = [d for d in multi if sum(o.onset is not None for o in d.onsets) >= 2]
    leads = [d.first.lead_seconds for d in with_onset if d.first.lead_seconds is not None]
    # chance level: a random pick among each event's deviating channels
    chance = 0.0
    ranks = []
    n_dev = []
    for d in diags:
        dev = [o for o in d.onsets if o.onset is not None]
        n_dev.append(len(dev))
        if dev:
            chance += sum(o.labelled for o in dev) / len(dev)
            r = next((i + 1 for i, o in enumerate(dev) if o.labelled), None)
            if r is not None:
                ranks.append(r)
    return {
        "events": n,
        "events_with_a_deviation": len(with_onset),
        "first_deviation_is_labelled_channel": len(first_labelled),
        "first_deviation_before_label_start": len(lead_before),
        "telecommand_before_first_deviation": len(with_tc),
        "multi_channel_events": len(multi),
        "multi_channel_events_with_ordering": len(multi_onset),
        "median_first_lead_seconds": float(np.median(leads)) if leads else None,
        "chance_expected_first_labelled": round(chance, 1),
        "median_channels_deviating": float(np.median(n_dev)) if n_dev else None,
        "labelled_rank_median": float(np.median(ranks)) if ranks else None,
        "labelled_in_top3": sum(r <= 3 for r in ranks),
        "labelled_in_top5": sum(r <= 5 for r in ranks),
    }


def null_events(mission: ESAMission, n: int, *, length: pd.Timedelta = pd.Timedelta(minutes=30),
                guard: pd.Timedelta = pd.Timedelta(hours=12), seed: int = 0,
                max_tries: int = 100_000) -> list[AnomalyEvent]:
    """
    Random quiet pseudo-events: windows with no label of any kind within
    ``guard``. Running the same diagnosis on them measures how often the rule
    "finds" deviations where engineers saw nothing (the false-alarm baseline).
    """
    labels = mission._labels
    lo, hi = labels["StartTime"].min(), labels["EndTime"].max()
    if pd.isna(lo) or pd.isna(hi) or hi <= lo:
        return []
    rng = np.random.default_rng(seed)
    span = (hi - lo).total_seconds()
    starts, ends = labels["StartTime"].to_numpy(), labels["EndTime"].to_numpy()
    out = []
    tries = 0
    while len(out) < n and tries < max_tries:
        tries += 1
        s = (lo + pd.Timedelta(seconds=float(rng.uniform(0, span)))).floor("30s")
        a, b = (s - guard).to_datetime64(), (s + length + guard).to_datetime64()
        if ((starts <= b) & (ends >= a)).any():
            continue
        out.append(AnomalyEvent(f"null_{len(out) + 1}", "Null", (), s, s + length))
    return out


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Diagnose annotated events in the ESA Anomalies Dataset.")
    p.add_argument("--root", required=True, help="Mission folder, e.g. E:\\ESA-AD\\ESA-Mission1")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--list", action="store_true", help="List diagnosable events.")
    g.add_argument("--event", help="Diagnose one event ID.")
    g.add_argument("--all", action="store_true", help="Diagnose every Anomaly / Rare Event.")
    p.add_argument("--limit", type=int, default=None, help="With --all: only the first N events.")
    p.add_argument("--before", default="6h", help="History before the event (default 6h).")
    p.add_argument("--after", default="1h", help="Time after the event (default 1h).")
    p.add_argument("--freq", default="30s", help="Resampling step (default 30s, ESA-ADB's Mission1 rate).")
    p.add_argument("--k", type=float, default=4.0, help="Robust z threshold for a deviation (default 4).")
    p.add_argument("--tc-lookback", default="30min", help="Telecommand look-back before the first deviation.")
    p.add_argument("--tc-min-priority", type=int, default=None)
    p.add_argument("--pcmci", action="store_true", help="Also run PCMCI on the event window (needs tigramite).")
    p.add_argument("--all-channels", action="store_true",
                   help="Scan every mission channel, not only the labelled ones, so unlabelled "
                        "channels compete for the first deviation (slower).")
    p.add_argument("--calibrate", action="store_true",
                   help="Per-channel thresholds from a quiet hold-out of the baseline (DEC-016).")
    p.add_argument("--search-lead", default="30min",
                   help="Start looking for onsets this long before the label start (default 30min).")
    p.add_argument("--rank", choices=["time", "evidence"], default="time",
                   help="Order deviating channels by onset time or by strength vs own threshold.")
    p.add_argument("--null", type=int, default=0,
                   help="With --all: also diagnose N random quiet windows (false-alarm baseline).")
    p.add_argument("--null-guard", default="12h",
                   help="A quiet window must be this far from any label (default 12h).")
    p.add_argument("--json", default=None, help="Write results to this JSON file.")
    args = p.parse_args(argv)

    mission = ESAMission(args.root)
    if args.list:
        evs = mission.events()
        print(f"{len(evs)} diagnosable events in {mission.root.name} "
              f"({len(mission.channels)} channels, {len(mission.telecommands)} telecommands)")
        for ev in evs:
            print(f"  {ev.event_id:<10} {ev.category:<11} {ev.start}  {str(ev.duration):>18}  "
                  f"{len(ev.channels)} ch: {', '.join(ev.channels[:5])}{' ...' if len(ev.channels) > 5 else ''}")
        return

    kw = dict(before=pd.Timedelta(args.before), after=pd.Timedelta(args.after), freq=args.freq,
              k=args.k, tc_lookback=pd.Timedelta(args.tc_lookback),
              tc_min_priority=args.tc_min_priority, pcmci=args.pcmci,
              search_lead=pd.Timedelta(args.search_lead), calibrate=args.calibrate, rank=args.rank)
    if args.all_channels:
        kw["context_channels"] = list(mission.channels)
    events = [mission.event(args.event)] if args.event else mission.events()[: args.limit]
    diags = []
    for i, ev in enumerate(events, 1):
        try:
            d = diagnose_event(mission, ev, **kw)
        except Exception as exc:  # keep a long batch going; report the failure
            print(f"[{i}/{len(events)}] {ev.event_id}: FAILED ({exc})")
            continue
        diags.append(d)
        print(d.summary() if args.event else
              f"[{i}/{len(events)}] {ev.event_id}: first = {d.first.channel if d.first else 'none'}")
    if len(diags) > 1:
        print("-" * 64)
        for key, val in summarize_diagnoses(diags).items():
            print(f"{key:<40} {val}")
    null_summary = None
    if args.null and not args.event:
        nkw = dict(kw)
        nkw["context_channels"] = nkw.get("context_channels") or list(mission.channels)
        nulls = []
        for ev in null_events(mission, args.null, guard=pd.Timedelta(args.null_guard)):
            try:
                nulls.append(diagnose_event(mission, ev, **nkw))
            except Exception as exc:
                print(f"null {ev.event_id}: FAILED ({exc})")
        n_dev = [sum(o.onset is not None for o in d.onsets) for d in nulls]
        null_summary = {
            "null_windows": len(nulls),
            "null_with_a_deviation": sum(x > 0 for x in n_dev),
            "null_median_channels_deviating": float(np.median(n_dev)) if n_dev else None,
        }
        print("-" * 64)
        for key, val in null_summary.items():
            print(f"{key:<40} {val}")
    if args.json:
        payload = {"mission": mission.root.name,
                   "settings": {k: (f"{len(v)} channels" if isinstance(v, list) else str(v)) for k, v in kw.items()},
                   "summary": summarize_diagnoses(diags), "null": null_summary,
                   "events": [d.to_dict() for d in diags]}
        Path(args.json).write_text(json.dumps(payload, indent=2))
        print(f"saved: {args.json}")


if __name__ == "__main__":
    main()
