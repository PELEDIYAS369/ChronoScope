"""
Is ``pilot watch`` still doing its job? Each round leaves a note in the store (``watch.json``), which
``pilot status`` and the listener's ``GET /health`` read.

The watch counts as late when no round has started for two intervals plus two minutes, or when one round has
been running for over an hour (and over three intervals); as failing when its last round failed; as stopped
once it has ended (Ctrl-C, a stop from systemd or Docker, or ``--cycles``). A crash or a power cut leaves no
word, so the watch then shows as late.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.sources import now
from src.chronoscope.pilot.state import when_free, write_json
from src.chronoscope.version import describe as software

STATUS_FILE = "watch.json"
SLACK = pd.Timedelta(minutes=2)  # how much later than its interval a round may start
LONG_ROUND = pd.Timedelta(hours=1)  # a round running longer than this (and than three intervals) looks stuck
MAX_MESSAGE = 500  # characters of a failed round's message that are kept


def _t(ts) -> str | None:
    return None if ts is None else f"{pd.Timestamp(ts):%Y-%m-%dT%H:%M:%S}Z"


def _ts(text: str) -> pd.Timestamp:
    return pd.Timestamp(text.rstrip("Z"))


def ago(td: pd.Timedelta) -> str:
    """A span for people: 40 s, 12 min, 4 h 12 min, 3 d 2 h."""
    s = max(int(td.total_seconds()), 0)
    if s < 120:
        return f"{s} s"
    m = s // 60
    if m < 120:
        return f"{m} min"
    h = m // 60
    return f"{h} h {m % 60} min" if h < 48 else f"{h // 24} d {h % 24} h"


def data_age(text: str | None) -> pd.Timedelta | None:
    """``--max-data-age`` / ``?max_data_age=``: a span such as 3h, 90min or 2d."""
    if text in (None, ""):
        return None
    try:
        td = pd.Timedelta(text)
    except ValueError:
        td = None
    if td is None or pd.isna(td) or td <= pd.Timedelta(0):
        raise PilotError(f"max data age {text!r}: give a span such as 3h, 90min or 2d")
    return td


class Heartbeat:
    """What ``watch`` writes to STATUS_FILE when each round starts and ends, and when it stops. Never raises."""

    def __init__(self, store, interval: float, log=print):
        self.store, self.log, self.path, self.cannot_write = store, log, store.root / STATUS_FILE, False
        self.note = {"started": _t(now()), "software": software(), "interval_seconds": interval, "rounds": 0, "in_round": False,
                     "round_started": None, "round_ended": None, "round_seconds": None, "new_samples": None,
                     "newest_sample": None, "problems_in_a_row": 0, "last_problem": None, "last_good_round": None,
                     "stopped": None, "data_arrived": self._arrived()}

    def _arrived(self) -> str:
        """When the watch before this one last stored new samples; now if that is not known."""
        try:
            return _t(min(_ts(json.loads(self.path.read_text(encoding="utf-8"))["data_arrived"]), now()))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return _t(now())

    def start(self) -> None:
        self.note.update(in_round=True, round_started=_t(now()))
        self._write()

    def end(self, new: int | None = None, problem: str | None = None) -> None:
        n, t = self.note, now()
        try:
            newest = _t(self.store.newest(t))
        except Exception:  # a store left odd by the failed round: keep the last known time
            newest = n["newest_sample"]
        n.update(in_round=False, round_ended=_t(t), rounds=n["rounds"] + 1, new_samples=new, newest_sample=newest,
                 round_seconds=round((t - _ts(n["round_started"])).total_seconds(), 3) if n["round_started"] else None)
        if new:
            n["data_arrived"] = _t(t)
        if problem is None:
            n.update(problems_in_a_row=0, last_good_round=n["round_ended"])
        else:
            n.update(problems_in_a_row=n["problems_in_a_row"] + 1,
                     last_problem={"time": n["round_ended"], "message": problem[:MAX_MESSAGE]})
        self._write()

    def stop(self) -> None:
        self.note.update(in_round=False, stopped=_t(now()))
        self._write()

    def _write(self) -> None:
        try:
            write_json(self.path, self.note)
            self.cannot_write = False
        except OSError as e:  # a full disk must not stop the watching
            if not self.cannot_write:  # said once, until a write works again
                self.log(f"cannot write {self.path.name}, which 'pilot status' and GET /health read: {e}")
            self.cannot_write = True


def status(root: str | Path, max_data_age: pd.Timedelta | None = None, clock=None) -> dict:
    """
    The watch's last note, with a verdict: ``state`` (running, late, failing, stopped, never or unknown),
    ``reasons`` (why it is not fine) and ``ok`` (running, and with ``max_data_age``, a sample that recent).
    """
    path = Path(root) / STATUS_FILE
    try:
        note = json.loads(when_free(lambda: path.read_text(encoding="utf-8")))
        if not isinstance(note, dict):
            raise ValueError(f"a {type(note).__name__}, not an object")
        every = pd.Timedelta(seconds=float(note["interval_seconds"]))
        started, ended = note["round_started"], note["round_ended"]
        last = _ts(ended or started or note["started"])
    except FileNotFoundError:
        return {"ok": False, "state": "never", "reasons": ["no 'pilot watch' has run on this store yet"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return {"ok": False, "state": "unknown", "reasons": [f"{STATUS_FILE} cannot be read: {e}"]}
    t, reasons, state = clock() if clock else now(), [], None
    if note.get("stopped"):
        state = "stopped"
        reasons.append(f"'pilot watch' stopped at {note['stopped']}")
    elif note.get("in_round") and started:
        running = t - _ts(started)
        if running > max(LONG_ROUND, 3 * every):
            state = "late"
            reasons.append(f"one round has been running for {ago(running)}, since {started}; is it stuck?")
    elif t - last > 2 * every + SLACK:
        state = "late"
        reasons.append(f"no round for {ago(t - last)}, though one should start every {ago(every)}; "
                       "is 'pilot watch' still running?")
    if state is None:
        failed = int(note.get("problems_in_a_row") or 0)
        state = "failing" if failed else "running"
        if failed:
            reasons.append(f"the last {failed} round(s) failed: {(note.get('last_problem') or {}).get('message')}")
    if max_data_age is not None:
        newest = note.get("newest_sample")
        if not newest:
            reasons.append("no samples yet")
        elif t - _ts(newest) > max_data_age:
            reasons.append(f"no new samples for {ago(t - _ts(newest))}: the newest is from {newest}")
        elif note.get("data_arrived") and t - _ts(note["data_arrived"]) > max_data_age:  # whatever their dates say
            reasons.append(f"no new samples have arrived for {ago(t - _ts(note['data_arrived']))}, though the newest is dated {newest}")
    return {"ok": state == "running" and not reasons, "state": state, "reasons": reasons, "checked": _t(t), **note}


def describe(st: dict) -> str:
    """``status`` in a few lines for people."""
    if st["state"] in ("never", "unknown"):
        return f"pilot watch: {st['state']}. " + " ".join(st["reasons"])
    t = _ts(st["checked"])
    lines = [f"pilot watch: {st['state']}" + ("" if st["ok"] else " (not OK)") + "."]
    if st.get("round_ended"):
        took = f" and took {st['round_seconds']:g} s" if st.get("round_seconds") is not None else ""
        lines.append(f"Last round ended {st['round_ended']} ({ago(t - _ts(st['round_ended']))} ago){took}; "
                     f"{st['rounds']} round(s) since {st['started']}, "
                     f"one every {ago(pd.Timedelta(seconds=st['interval_seconds']))}.")
    if st.get("in_round") and not st.get("stopped"):
        lines.append(f"A round is running, since {st['round_started']}.")
    if st.get("newest_sample"):
        lines.append(f"Newest sample: {st['newest_sample']} ({ago(t - _ts(st['newest_sample']))} old); "
                     f"the last round stored {st['new_samples'] or 0:,} new sample(s).")
    if st.get("software"):
        lines.append(f"It runs ChronoScope {st['software']}.")
    p = st.get("last_problem")
    lines.append(f"Last problem: {p['time']}: {p['message']}" if p else "Last problem: none.")
    lines += [f"- {r}" for r in st["reasons"]]
    return "\n".join(lines)
