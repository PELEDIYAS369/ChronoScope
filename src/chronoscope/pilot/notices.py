# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Messages about more than finished reports, for the ``notify`` targets that ask for them with ``send``:

- ``limits``: a sample outside the team's own limits, or one value for longer than ``channels.unchanged`` allows;
- ``unvalidated``: the other live alerts (outside the past range, a new state, an unusual change);
- ``problems``: ``pilot watch`` has failed to read the data for ten minutes, or no data have arrived for the mapping file's
  ``expect_data``, or a channel sends nothing for that long while others do (``_gone``); and once more when it is over. Also
  samples with a wrong date.

A marked time that cannot be ranked is told to those who get the answers.

Someone may be woken by these, so they are kept few. All alerts of one round go in one message. A channel is told once,
and again only after it was back to normal (at most every 30 minutes) or when it has stayed out for a day. What has been told is
kept in notices.json, so that a restart does not repeat it.

A watch that is not running cannot send anything: ``pilot listen --config`` does that for it (``guard.py``).
"""

from __future__ import annotations

from typing import NamedTuple

import pandas as pd

from src.chronoscope.pilot.config import PilotConfig, PilotError, utc
from src.chronoscope.pilot.health import ago
from src.chronoscope.pilot.notify import ALERT, PROBLEM, SOLVED, deliver, enqueue, wanted
from src.chronoscope.pilot.sources import now
from src.chronoscope.pilot.state import read_json, write_json
from src.chronoscope.pilot.store import Store

FILE = "notices.json"
AGAIN = pd.Timedelta(minutes=30)  # a channel that goes in and out is told at most this often
REMIND = pd.Timedelta(days=1)  # one that stays out is told again after this
FAILING = pd.Timedelta(minutes=10)  # a source may be away for a moment; this long is worth a message
OWN_LIMIT = "This is a limit your team set. It does not say what caused it."
MISSED = 2  # a channel is gone after this many times its longest gap ...
GAPS = pd.Timedelta(days=14)  # ... in this much time before its last sample
KNOWN = 10  # samples it must have in that time
LONG_GONE = pd.Timedelta(days=30)  # a channel that ended this long before the newest sample is no news
UNVALIDATED = "Unvalidated alert: it says \"look here\", nothing more."


class Alert(NamedTuple):
    """One live alert: the line for alerts.log, and what it is made of."""

    line: str
    channel: str
    time: pd.Timestamp
    what: str
    own: bool  # from a limit the team set, not from a rule of ChronoScope's


def _z(t) -> str:
    return f"{pd.Timestamp(t):%Y-%m-%dT%H:%M:%S}Z"


def _message(store: Store, status: str, start, end, summary: str, caveat: str = "", **more) -> dict:
    """The same fields as an answer (``notify.answer``), so that every target and the queue can carry it."""
    return {"satellite": store.meta.get("name", ""), "anomaly_start": _z(start), "anomaly_end": _z(end), "summary": summary,
            "top": [], "report": "", "status": status, "caveat": caveat, "sent_at": _z(now()), **more}


def _state(path, log) -> dict:
    """notices.json, without the parts that are not as this module writes them: telling twice is better than never again."""
    state = read_json(path, {}, log)

    def good(key, value) -> bool:
        if key == "told":
            return all(utc(x["sent"]) is not None and isinstance(x["out"], bool) for x in value.values())
        if key == "failing":
            return utc(value["since"]) is not None and isinstance(value["rounds"], int) and isinstance(value["told"], bool)
        if key == "gone":
            return all(utc(x["last"]) is not None and isinstance(x["told"], bool) and (x["due"] is None or utc(x["due"]) is not None) for x in value.values())
        if key == "no_report":
            return all(isinstance(x, str) for x in value)
        return utc(value) is not None if key in ("arrived", "dates") else key == "silent"

    for key in list(state):
        try:
            ok = good(key, state[key])
        except (PilotError, AttributeError, KeyError, TypeError, ValueError):
            ok = False
        if not ok:
            log(f"{path.name}: {key!r} cannot be read and starts afresh")
            del state[key]
    return state


def _due(told: dict, alerts: list[Alert], checked: set[str], t: pd.Timestamp) -> list[Alert]:
    """The alerts that are news; ``told`` (kind|channel -> when it was sent, and whether it is still out) is brought up to date."""
    due, firing = [], set()
    for a in alerts:
        key = f"{'own' if a.own else 'other'}|{a.channel}"
        firing.add(key)
        last = told.get(key)
        if last is None or t - utc(last["sent"]) >= (REMIND if last["out"] else AGAIN):
            told[key] = {"sent": _z(t), "out": True}
            due.append(a)
    for key, last in list(told.items()):
        if key not in firing and key.partition("|")[2] in checked:
            last["out"] = False
        if not last["out"] and t - utc(last["sent"]) >= AGAIN:
            del told[key]
    return due


def alerts(cfg: PilotConfig, store: Store, found: list[Alert], checked: set[str], log=print) -> None:
    """Queue this round's live alerts for the targets that want them. ``checked``: the channels that brought samples."""
    kinds = [(own, kind) for own, kind in ((True, "limits"), (False, "unvalidated")) if wanted(cfg.notify, kind)]
    if not kinds:
        return
    path = store.root / FILE
    state = _state(path, log)
    due = _due(state.setdefault("told", {}), [a for a in found if (a.own, "limits" if a.own else "unvalidated") in kinds],
               checked, now())
    write_json(path, state)
    for own, kind in kinds:
        if some := [a for a in due if a.own == own]:
            names = f"{len(some)} channel{'' if len(some) == 1 else 's'}"
            enqueue(store, cfg.notify, _message(
                store, ALERT, min(a.time for a in some), max(a.time for a in some),
                f"{names} outside what your team allows." if own else f"{names} behaved in a way not seen before.",
                OWN_LIMIT if own else UNVALIDATED,
                alerts=[{"time": _z(a.time), "channel": a.channel, "message": a.what, "own_limit": a.own} for a in some]), log, kind)


def wrong_dates(cfg: PilotConfig, store: Store, note: str, log=print) -> None:
    """Tell that samples with a wrong date came, at most once a day."""
    if not wanted(cfg.notify, "problems"):
        return
    path, t = store.root / FILE, now()
    state = _state(path, log)
    if "dates" in state and pd.Timedelta(0) <= t - utc(state["dates"]) < REMIND:
        return
    state["dates"] = _z(t)
    write_json(path, state)
    enqueue(store, cfg.notify, _message(store, PROBLEM, t, t, note), log, "problems")


def no_report(cfg: PilotConfig, store: Store, start, end, reason: str, log=print) -> None:
    """Tell once that there will be no report for a marked time, to those who get the reports."""
    if not wanted(cfg.notify, "answers"):
        return
    path = store.root / FILE
    state = _state(path, log)
    told = state.setdefault("no_report", [])
    if _z(start) in told:
        return
    state["no_report"] = [*told, _z(start)][-1000:]
    write_json(path, state)
    enqueue(store, cfg.notify, _message(store, PROBLEM, start, end, f"There is no report for the marked time {_z(start)}: {reason[:500]}"), log)


def _longest_gap(store: Store, c: str, last: pd.Timestamp) -> pd.Timedelta | None:
    """The longest time between two samples of the channel in the GAPS before its last one; None if it has too few."""
    t = store.frame(c, last - GAPS, last, ["timestamp"])["timestamp"]
    return None if len(t) < KNOWN else t.diff().max()


def _gone(cfg: PilotConfig, store: Store, state: dict, t: pd.Timestamp) -> list[dict]:
    """
    Messages about channels that send nothing any more while others do, and about those that are back.

    By the times of the samples: a channel is gone when the newest sample of all is later than its last one by more than
    ``expect_data`` and by more than MISSED times its own longest gap. So one that speaks once an hour, or only when something changes,
    is given its time. ``gone`` in notices.json: channel -> its last sample, when it is due at the latest, whether it was told.
    """
    first, seen = "gone" not in state, state.setdefault("gone", {})
    newest, latest, expect = store.newest(t), store.latest(t), pd.Timedelta(cfg.expect_data)
    lost, back = [], []
    for c, last in latest.items():
        old = seen.get(c)
        if old and _z(last) != old["last"]:
            if old["told"]:
                back.append((c, utc(old["last"])))
            del seen[c]
            old = None
        if newest - last <= expect:
            continue
        if old is None:
            gap = _longest_gap(store, c, last)
            over = first and newest - last > LONG_GONE
            due = None if gap is None or over else last + max(expect, MISSED * gap)
            old = seen[c] = {"last": _z(last), "due": None if due is None else _z(due), "told": False}
        if old["due"] is not None and not old["told"] and newest > utc(old["due"]):
            old["told"] = True
            lost.append((c, last))
    for c in seen.keys() - latest.keys():
        del seen[c]
    out = []
    for some, status, what in ((lost, PROBLEM, "sends nothing any more while others do"), (back, SOLVED, "sends again")):
        if some:
            some.sort(key=lambda x: (x[1], x[0]))
            names = ", ".join(f"{c} (last {_z(x)})" if status == PROBLEM else c for c, x in some[:10]) + (f" and {len(some) - 10} more" if len(some) > 10 else "")
            out.append(_message(store, status, some[0][1], t, f"1 channel {what}: {names}." if len(some) == 1 else
                                f"{len(some)} channels {what.replace('sends', 'send')}: {names}."))
    return out


def round_ended(cfg: PilotConfig, store: Store, new: int | None, problem: str | None, session=None, log=print) -> None:
    """After each round: tell a lasting failure or silence, and its end. ``problem``: why the round failed, if it did."""
    if not cfg.notify:
        return
    t, path, messages = now(), store.root / FILE, []
    if wanted(cfg.notify, "problems"):
        state = _state(path, log)
        for x, key in ((state, "arrived"), (state.get("failing") or {}, "since")):
            if key in x and utc(x[key]) > t:  # the computer's clock was ahead for a while: do not wait until then
                x[key] = _z(t)
        failing = state.get("failing")
        if problem is not None:
            failing = state.setdefault("failing", {"since": _z(t), "rounds": 0, "told": False})
            failing["rounds"] += 1
            since = utc(failing["since"])
            if not failing["told"] and failing["rounds"] > 1 and t - since >= FAILING:
                failing["told"] = True
                messages.append(_message(store, PROBLEM, since, t, f"'pilot watch' has failed for {ago(t - since)}, so some or all new data are not "
                                         f"checked. It keeps trying. The last reason: {problem[:500]}"))
        elif failing:
            if failing["told"]:
                messages.append(_message(store, SOLVED, utc(failing["since"]), t, "'pilot watch' reads the data again."))
            del state["failing"]
        if new or "arrived" not in state:
            if state.pop("silent", False):
                messages.append(_message(store, SOLVED, utc(state["arrived"]), t, "Data arrive again."))
            state["arrived"] = _z(t)
        elif cfg.expect_data and problem is None and not state.get("silent"):
            quiet = t - utc(state["arrived"])
            if quiet > pd.Timedelta(cfg.expect_data):
                state["silent"] = True
                newest = store.newest(t)
                messages.append(_message(store, PROBLEM, utc(state["arrived"]), t, f"No new data have arrived for {ago(quiet)}; you expect "
                                         f"some every {cfg.expect_data}. " + (f"The newest sample is from {_z(newest)}." if newest is not None
                                                                              else "The store is still empty.")))
        if cfg.expect_data and new:
            try:
                messages += _gone(cfg, store, state, t)
            except Exception as e:  # noqa: BLE001 - the other messages still go out
                log(f"cannot check which channels are gone: {type(e).__name__}: {e}")
        write_json(path, state)
        for m in messages:
            enqueue(store, cfg.notify, m, log, "problems")
    if messages or problem is not None:  # a round that failed did not get as far as sending what waits
        deliver(store, cfg.notify, session, log)
