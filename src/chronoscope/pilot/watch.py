"""
Live mode: keep a store up to date, write the report when an operator marks an anomaly, show alerts.

The alerts are simple range checks, NOT VALIDATED: our one test of automatic detection failed
(EXP-015). They say "look here", nothing more.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError, utc
from src.chronoscope.pilot.ranking import DAY, DEFAULT_LENGTH, rank
from src.chronoscope.pilot.report import write_report
from src.chronoscope.pilot.sources import ingest, now
from src.chronoscope.pilot.state import append_line, read_json, read_lines, write_json
from src.chronoscope.pilot.store import Store

PREFIX = "UNVALIDATED ALERT"
MIN_PAST = 100  # samples before a range means anything
MARGIN = 0.10  # of the past range


def mark(store: Store, start, end=None) -> None:
    """Ask the watcher for a report. A separate file, so the watcher's own files are left alone."""
    start = utc(start)
    end = utc(end) if end is not None else start + DEFAULT_LENGTH
    if end < start:
        raise PilotError("the end of the anomaly is before its start")
    append_line(store.root / "anomalies.jsonl", json.dumps({"start": str(start), "end": str(end)}))


def marked(store: Store, bad: list[int] | None = None) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """The marked anomalies. Lines that cannot be read are skipped; their numbers go to ``bad``."""
    rows, unreadable = read_lines(store.root / "anomalies.jsonl", lambda r: (utc(r["start"]), utc(r["end"])))
    if bad is not None:
        bad.extend(unreadable)
    return rows


def alerts(store: Store, since: pd.Timestamp | None, baseline_days: float) -> list[str]:
    """
    Samples newer than ``since`` that leave the operator's limits, or everything seen in the baseline.

    Only the new samples are read; the baseline's range and states come from the store's chunk figures,
    so a round costs the same after a year of watching as after a day.
    """
    if since is None:
        return []
    out = []
    for c in store.channels:
        kind, new = store.load(c, start=since + pd.Timedelta(1))
        if new.empty:
            continue
        past = store.summary(c, since - baseline_days * DAY, since)
        if kind == "numeric":
            if c in store.meta["limits"]:
                low, high = (float(x) if x is not None else None for x in store.meta["limits"][c])
                why = "your limits"
            elif past["numbers"] >= MIN_PAST:
                pad = MARGIN * float(past["max"] - past["min"])
                low, high = float(past["min"]) - pad, float(past["max"]) + pad
                why = f"its range over the last {baseline_days:g} days"
            else:
                continue
            outside = pd.Series(False, index=new.index)
            if low is not None:
                outside |= new < low
            if high is not None:
                outside |= new > high
            bad = new[outside]
            what = f"{bad.iloc[0]:.4g} is outside {why} ({low} to {high})" if len(bad) else ""
        else:
            known = past["states"]  # None: over STATE_CAP (the ranking's MAX_STATES) words, so no "new state" alerts
            bad = new[~new.isin(known)] if past["rows"] >= MIN_PAST and known is not None else new[:0]
            what = f"new state {bad.iloc[0]!r}" if len(bad) else ""
        if len(bad):
            out.append(f"{PREFIX} {bad.index[0]:%Y-%m-%d %H:%M:%S} UTC {c}: {what}")
    return out


def cycle(cfg: PilotConfig, store: Store, out: Path, *, baseline_days: float = 365, session=None, log=print,
          state: dict | None = None) -> None:
    """One round: fetch, alert, report. ``state`` carries what a long watch remembers between rounds."""
    state = {} if state is None else state
    got = ingest(cfg, store, session=session, log=log)
    if got["new"]:
        log(f"{now():%Y-%m-%d %H:%M:%S} UTC: {got['new']:,} new samples")
        try:
            found = alerts(store, got["since"], baseline_days)
        except Exception as e:  # an alert problem must never stop the reports
            log(f"cannot check the alert limits: {e}")
            found = []
        for a in found:
            log(a)
        if found:
            append_line(store.root / "alerts.log", "\n".join(found))
    if cfg.source.get("alarms"):
        from src.chronoscope.pilot.alarms import poll_yamcs

        try:
            poll_yamcs(cfg.source, store, session, log)
        except PilotError as e:  # never holds up the reports
            log(f"cannot read the alarms, will retry: {e}")
    latest = store.last_time()
    written = _written(store, log)
    bad: list[int] = []
    anomalies = marked(store, bad)
    told = state.setdefault("unreadable_marks", set())
    if set(bad) - told:  # said once, not every round
        log(f"anomalies.jsonl: line {', '.join(map(str, sorted(set(bad) - told)))} cannot be read and is skipped; "
            "mark that time again with 'pilot mark'")
        told.update(bad)
    for start, end in anomalies:
        key = str(start)
        page = out / f"anomaly_{start:%Y%m%dT%H%M%S}.html"
        if page.exists():
            # Data that arrive late (a second file, a stored-telemetry downlink) can still land
            # inside the examined window after the report was written: then write it again.
            if not got["new"] or key not in written:
                continue
            a, b = (pd.Timestamp(x) for x in written[key]["window"])
            if got.get("earliest") is not None and got["earliest"] > b:
                continue  # everything read this round is later than the window
            if _window_counts(store, a, b) == written[key]["counts"]:
                continue
            why = "updated with data that arrived late"
        elif latest is None or latest < end:
            log(f"anomaly {start} UTC: waiting for data up to {end} UTC (latest: {latest})")
            continue
        else:
            why = "written"
        try:
            res = rank(store, start, end, baseline_days=baseline_days)
            _, page = write_report(store, res, out)
            a, b = res.window
            written[key] = {"window": [str(a), str(b)], "counts": _window_counts(store, a, b)}
            _save_written(store, written)
            log(f"report {why}: {page}")
            _answered(cfg, store, res, page, why, log)
        except PilotError as e:
            log(f"anomaly {start} UTC: no report, {e}")
    if cfg.notify:
        from src.chronoscope.pilot.notify import deliver

        try:
            deliver(store, cfg.notify, None, log)
        except Exception as e:  # sending must never stop the watching
            log(f"notify: unexpected problem, will retry: {type(e).__name__}: {e}")


def _answered(cfg: PilotConfig, store: Store, res, page: Path, why: str, log=print) -> None:
    """Keep the answer for the API (answers.jsonl) and queue it for the notify targets."""
    from src.chronoscope.pilot.notify import answer, enqueue

    a = answer(store, res, page, why)
    append_line(store.root / "answers.jsonl", json.dumps(a))
    if cfg.notify:
        enqueue(store, cfg.notify, a, log)


def _written(store: Store, log=print) -> dict:
    """Reports written so far: the examined window and how many samples each channel had in it."""
    return read_json(store.root / "reports.json", {}, log)


def _save_written(store: Store, written: dict) -> None:
    write_json(store.root / "reports.json", written)


def _window_counts(store: Store, a: pd.Timestamp, b: pd.Timestamp) -> dict[str, int]:
    return {c: store.summary(c, a, b)["rows"] for c in store.channels}


def watch(cfg: PilotConfig, store: Store, out: str | Path, *, interval: float = 60, baseline_days: float = 365,
          cycles: int | None = None, sleep=time.sleep, log=print) -> None:
    """Run ``cycle`` every ``interval`` seconds; a failed round is reported and retried."""
    done, state = 0, {}
    while True:
        try:
            cycle(cfg, store, Path(out), baseline_days=baseline_days, log=log, state=state)
        except (PilotError, OSError) as e:
            log(f"problem, will retry: {e}")
        except Exception as e:  # one odd answer must not end days of watching
            log(f"unexpected problem, will retry: {type(e).__name__}: {e}")
        done += 1
        if cycles is not None and done >= cycles:
            return
        sleep(interval)
