"""
Live mode: keep a store up to date, write the report when an operator marks an anomaly, show alerts.

The alerts are NOT VALIDATED on a team's own telemetry. They say "look here", nothing more:
- range checks against the operator's limits or the channel's past range;
- with ``channels.unchanged``, a channel that keeps the same value for longer than the team allows (``unchanged.py``);
- with ``channels.unusual: true``, unusual-change alerts (``unusual.py``) instead of the past-range check. In their one
  test on new data they raised no false alert but missed most faults (EXP-034).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot import notices, unchanged, unusual
from src.chronoscope.pilot.config import PilotConfig, PilotError, utc
from src.chronoscope.pilot.health import Heartbeat
from src.chronoscope.pilot.notices import Alert
from src.chronoscope.pilot.ranking import DAY, DEFAULT_LENGTH, rank
from src.chronoscope.pilot.report import early_note, write_report
from src.chronoscope.pilot.sources import ingest, now, prune
from src.chronoscope.pilot.state import append_line, read_json, read_lines, write_json
from src.chronoscope.pilot.store import Arrivals, Store, as_series

PREFIX = "UNVALIDATED ALERT"
MIN_PAST = 100  # samples before a range means anything
MARGIN = 0.10  # of the past range
EARLY = tuple(pd.Timedelta(minutes=m) for m in (2, 5, 10))  # EXP-046: when an early answer is tried
FUTURE = pd.Timedelta(days=1)  # samples dated further ahead of this computer's clock are reported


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
        if not new.empty and (line := _check(store, c, kind, new, since - baseline_days * DAY, since, baseline_days)):
            out.append(line)
    return out


def arrival_alerts(store: Store, arrived: Arrivals, before: dict[str, int], baseline_days: float,
                   log=print) -> list[Alert]:
    """
    Like ``alerts``, for the samples that one round added or changed (``Store.arrived``), whatever their time:
    a file that brings some channels later than others, or a stored-telemetry dump older than the samples
    already in, is checked too. Each channel's samples are measured against its baseline before the earliest
    of them. For a channel past the round's cap (``Arrivals``), the samples after its end before the round
    (``before``, in nanoseconds) are checked instead, and older ones it brought are said to be unchecked.
    """
    out, unchecked = [], []

    def add(line: str, own: bool) -> None:
        when, _, what = line[len(PREFIX) + 1:].partition(f" UTC {c}: ")
        out.append(Alert(line, c, pd.Timestamp(when), what, own))

    for c in sorted(arrived.rows.keys() | arrived.over.keys()):
        if c in arrived.over:
            start = pd.Timestamp(before[c]) + pd.Timedelta(1) if c in before else None
            kind, new = store.load(c, start=start)
            if start is not None and arrived.over[c] < start:
                unchecked.append(c)
            first = None
        else:
            kind, parts = store.kind(c), arrived.rows[c]
            rows = parts[0] if len(parts) == 1 else (  # each part is sorted, one row per time
                pd.concat(parts).sort_values("timestamp", kind="stable").drop_duplicates("timestamp", keep="last"))
            new, first = as_series(rows, kind, c), rows["timestamp"].iloc[0]  # words in a number channel: not in new
        if new.empty:
            continue
        start, end = new.index[0] - baseline_days * DAY, new.index[0] - pd.Timedelta(1)
        chunks = None if first is None else _as_before(store, arrived, c, start, end, first)
        if c in (store.meta.get("unchanged") or {}) and (line := unchanged.check(store, c, new, PREFIX)):
            add(line, own=True)
        done = False
        if kind == "numeric" and store.meta.get("unusual"):
            done, line = unusual.check(store, c, new, baseline_days, PREFIX)
            if line:
                add(line, own=False)
        if done and c not in store.meta["limits"]:
            continue  # the stricter rule has looked at every sample; the past-range check would only add false alerts
        if line := _check(store, c, kind, new, start, end, baseline_days, chunks):
            add(line, own=kind == "numeric" and c in store.meta["limits"])
    if unchecked:
        log(f"this round stored more than {arrived.cap:,} samples, too many to check each against the alert limits: "
            f"samples older than the previous newest one were not checked in {len(unchecked)} channel(s) "
            f"({', '.join(unchecked[:5])}{', ...' if len(unchecked) > 5 else ''})")
    return out


def _as_before(store: Store, arrived: Arrivals, c: str, start: pd.Timestamp, end: pd.Timestamp,
               first: pd.Timestamp) -> list[dict] | None:
    """
    The channel's chunks as they were before this round (``Arrivals.prior``), when they can answer for start..end:
    nothing in that span changed (it ends before ``first``, the earliest sample the round added or changed), and
    the chunks that start or end cuts are still in the store to be read. They spare reading the small last chunk
    that the round rewrote.
    """
    prior = arrived.prior.get(c)
    if prior is None or end >= first:
        return None
    lo, hi, now_in = start.value, end.value, {x["file"] for x in store.meta["chunks"].get(c, [])}
    cut = [x for x in prior if x["last"] >= lo and x["first"] <= hi and not (lo <= x["first"] and x["last"] <= hi)]
    return prior if all(x["file"] in now_in for x in cut) else None


def _span(low: float | None, high: float | None) -> str:
    """Limits for people: '6.8 to 8.4', 'at most 0.5', 'at least -2.5' (4 significant digits)."""
    if low is not None and high is not None:
        return f"{low:.4g} to {high:.4g}"
    return f"at most {high:.4g}" if high is not None else f"at least {low:.4g}"


def _check(store: Store, c: str, kind: str, new: pd.Series, start: pd.Timestamp, end: pd.Timestamp,
           baseline_days: float, chunks: list[dict] | None = None) -> str | None:
    """
    The alert for one channel's new samples, measured against its samples from start to end; None if none.
    ``chunks``: the chunks to measure against, if not the channel's chunks now (``_as_before``).
    """
    past = store.summary(c, start, end, chunks)
    if kind == "numeric":
        if c in store.meta["limits"]:
            low, high = (float(x) if x is not None else None for x in store.meta["limits"][c])
            why = "your limits"
        elif past["numbers"] >= MIN_PAST:
            pad = MARGIN * float(past["max"] - past["min"])
            low, high = float(past["min"]) - pad, float(past["max"]) + pad
            why = f"its range over the last {baseline_days:g} days"
        else:
            return None
        outside = pd.Series(False, index=new.index)
        if low is not None:
            outside |= new < low
        if high is not None:
            outside |= new > high
        bad = new[outside]
        what = f"{bad.iloc[0]:.4g} is outside {why} ({_span(low, high)})" if len(bad) else ""
    else:
        known = past["states"]  # None: over STATE_CAP (the ranking's MAX_STATES) words, so no "new state" alerts
        bad = new[~new.isin(known)] if past["rows"] >= MIN_PAST and known is not None else new[:0]
        what = f"new state {bad.iloc[0]!r}" if len(bad) else ""
    return f"{PREFIX} {bad.index[0]:%Y-%m-%d %H:%M:%S} UTC {c}: {what}" if len(bad) else None


def _alert(cfg: PilotConfig, store: Store, arrived: Arrivals | None, before: dict[str, int], baseline_days: float, log) -> None:
    """Check what a round stored against the alert limits; log what is found, add it to alerts.log and queue it for ``notify``."""
    if not arrived:
        return
    try:
        found = arrival_alerts(store, arrived, before, baseline_days, log)
        if note := _ahead(store, before):
            log(note)
    except Exception as e:  # an alert problem must never stop the reports
        log(f"cannot check the alert limits: {e}")
        return
    for a in found:
        log(a.line)
    if found:
        # a channel name with a line break must not add a line of its own
        append_line(store.root / "alerts.log", "\n".join(" ".join(a.line.splitlines()) for a in found))
    try:
        notices.alerts(cfg, store, found, set(arrived.rows) | set(arrived.over), log)
    except Exception as e:  # nor may a message that cannot be made
        log(f"cannot queue the alerts for notify: {type(e).__name__}: {e}")


def _ahead(store: Store, before: dict[str, int]) -> str | None:
    """A note on channels whose newest sample, new this round, is dated well after this computer's clock."""
    limit = now() + FUTURE
    far = {c: pd.Timestamp(cs[-1]["last"]) for c, cs in store.meta["chunks"].items()
           if cs and cs[-1]["last"] != before.get(c) and pd.Timestamp(cs[-1]["last"]) > limit}
    if not far:
        return None
    c = max(far, key=far.get)
    return (f"{len(far)} channel(s) now have samples dated more than {FUTURE.days} day after this computer's clock "
            f"(latest {far[c]:%Y-%m-%d %H:%M:%S} UTC in {c}). A wrong clock or time zone? They are kept; live mode "
            "may then think data for a marked anomaly have arrived when they have not.")


def cycle(cfg: PilotConfig, store: Store, out: Path, *, baseline_days: float = 365, session=None, log=print,
          state: dict | None = None) -> dict:
    """
    One round: fetch, alert, report; returns what ``ingest`` did. ``state`` carries what a long watch
    remembers between rounds.
    """
    state = {} if state is None else state
    before = {c: cs[-1]["last"] for c, cs in store.meta["chunks"].items() if cs}
    store.arrived = Arrivals() if before else None  # the first import is history: nothing to alert on
    try:
        got = ingest(cfg, store, session=session, log=log)
    except Exception:
        _alert(cfg, store, store.arrived, before, baseline_days, log)  # files read before the failure are not read again
        raise
    finally:
        arrived, store.arrived = store.arrived, None
    if got["new"]:
        log(f"{now():%Y-%m-%d %H:%M:%S} UTC: {got['new']:,} new samples")
    _alert(cfg, store, arrived, before, baseline_days, log)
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
            if (cut := store.cut()) is not None and a < cut:
                continue  # part of the window may be deleted by now: the report made with all of it stays
            if got.get("earliest") is not None and got["earliest"] > b:
                continue  # everything read this round is later than the window
            if _window_counts(store, a, b) == written[key]["counts"]:
                continue
            why = "updated with data that arrived late"
        elif latest is None or latest < end:
            if latest is not None:
                _early(cfg, store, out, start, end, latest, baseline_days, state.setdefault("early", {}), log)
            log(f"anomaly {start} UTC: waiting for data up to {end} UTC (latest: {latest})")
            continue
        else:
            why = "written"
        try:
            res = rank(store, start, end, baseline_days=baseline_days)
            _, page = write_report(store, res, out)
            a, b = res.window
            # late data send a new message only when they change the first channel or which of the three stand out
            look = [x.channel for x in res.ranked[:1]] + sorted(x.channel for x in res.ranked[:3] if x.flagged)
            same = why != "written" and written[key].get("look") == look
            written[key] = {"window": [str(a), str(b)], "counts": _window_counts(store, a, b), "look": look}
            _save_written(store, written)
            log(f"report {why}: {page}" + (" (the channels to look at first are the same, so no message is sent)" if same else ""))
            _answered(cfg, store, res, page, why, log, send=not same)
        except PilotError as e:
            log(f"anomaly {start} UTC: no report, {e}")
    prune(store, log)  # last: the alerts and reports above may still have needed the oldest samples
    if cfg.notify:
        from src.chronoscope.pilot.notify import deliver

        try:
            deliver(store, cfg.notify, None, log)
        except Exception as e:  # sending must never stop the watching
            log(f"notify: unexpected problem, will retry: {type(e).__name__}: {e}")
    return got


def _early(cfg: PilotConfig, store: Store, out: Path, start: pd.Timestamp, end: pd.Timestamp, latest: pd.Timestamp,
           baseline_days: float, tried: dict, log=print) -> None:
    """
    The first answer to a marked time while its full report still waits for data (EXP-046): from the data up to 2, 5 or
    10 minutes after the start, the first of them at which a channel stands out. ``tried``: how many were looked at.
    """
    if (out / f"anomaly_{start:%Y%m%dT%H%M%S}_early.html").exists():
        return
    for n, step in enumerate(EARLY):
        if n < tried.get(str(start), 0):
            continue
        if start + step > latest or start + step >= end:
            return
        tried[str(start)] = n + 1
        try:
            res = rank(store, start, start + step, baseline_days=baseline_days, compare=False, explain=False)
            if not any(x.flagged for x in res.ranked):
                continue
            res.full = end
            res.warnings.insert(0, f"{early_note(res)} In its one test on new data, attacks on a test plant, 31 of 32 early answers had the "
                                   "tampered control loop among their first three channels (EXP-046). It was not tested on your satellite.")
            _, page = write_report(store, res, out)
        except PilotError as e:
            log(f"anomaly {start} UTC: no early answer from its first {step / pd.Timedelta(minutes=1):.0f} minutes, {e}")
            continue
        log(f"early report written, the full one follows: {page}")
        _answered(cfg, store, res, page, "early", log)
        return


def _answered(cfg: PilotConfig, store: Store, res, page: Path, why: str, log=print, send: bool = True) -> None:
    """Keep the answer for the API (answers.jsonl) and, with ``send``, queue it for the notify targets."""
    from src.chronoscope.pilot.notify import answer, enqueue

    a = answer(store, res, page, why)
    append_line(store.root / "answers.jsonl", json.dumps(a))
    if cfg.notify and send:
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
    """
    Run ``cycle`` every ``interval`` seconds; a failed round is reported and retried. Each round is noted in
    the store's watch.json, for ``pilot status`` and GET /health (``health.Heartbeat``).
    """
    done, state, beat = 0, {}, Heartbeat(store, interval, log)
    try:
        while True:
            beat.start()
            new = problem = None
            try:
                got = cycle(cfg, store, Path(out), baseline_days=baseline_days, log=log, state=state)
            except (PilotError, OSError) as e:
                log(f"problem, will retry: {e}")
                problem = str(e)
            except Exception as e:  # one odd answer must not end days of watching
                log(f"unexpected problem, will retry: {type(e).__name__}: {e}")
                problem = f"{type(e).__name__}: {e}"
            else:
                new = got["new"]
            beat.end(new=new, problem=problem)
            try:
                notices.round_ended(cfg, store, new, problem, log=log)
            except Exception as e:  # noqa: BLE001 - sending must never stop the watching
                log(f"notify: unexpected problem, will retry: {type(e).__name__}: {e}")
            done += 1
            if cycles is not None and done >= cycles:
                return
            sleep(interval)
    finally:
        beat.stop()
