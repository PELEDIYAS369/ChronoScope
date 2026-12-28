"""
Which channels misbehaved at a given time? The frozen EXP-012 method on a pilot store.

Status channels use EXP-016's rule (one 0/1 series per state, largest score). The reference is
everything stored before the event window, minus known events. Two guards, which never come up
on complete data: a channel (or one of its two errors) without any reference is not scored, and
a channel without samples in the window is not ranked.

Validated on years of dense history only; ``warnings`` says when the data fall short of that.

Events of at most SHORT are put in order by EXP-041's score instead, which looks at every sample from the given start to
the given end (EXP-042: the tampered loop was among the first three more often). The 5-minute score stays in ``score``:
the comparison with past events is calibrated on it. With ``channels.operating`` the part of each number that follows the
machine's load is taken out first, and a slow shift counts too (EXP-047). Without it, the order goes by what the other
channels do not explain (EXP-059), so that a part that only reacts does not come before the one that failed.
A channel that stands still for unusually long counts as well (EXP-063). With enough history three weaker hints are added:
the channel's own score, a move against its three closest channels and values that repeat (EXP-072).

Longer events are put in order by a sum of four scores that look at the whole event, not only its first day (EXP-065).
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.ndimage import maximum_filter1d

from src.chronoscope.pilot.config import PilotError, utc
from src.chronoscope.pilot.steps import late_steps
from src.chronoscope.pilot.store import Store
from src.chronoscope.pilot.usual import HUGE as HUGE_READING
from src.chronoscope.pilot.usual import no_reading
from src.chronoscope.spacecraft import root_channel as rc
from src.chronoscope.spacecraft.esa_adb import AnomalyEvent
from src.chronoscope.spacecraft.calm_before import WEIGHT, unrest
from src.chronoscope.spacecraft.long_troubles import shifted, standard
from src.chronoscope.spacecraft.operating import adjusted_score, left_over
from src.chronoscope.spacecraft.seen_before import direction
from src.chronoscope.spacecraft.short_faults import MAX_PAST as MAX_SAMPLES
from src.chronoscope.spacecraft.short_faults import plant_score
from src.chronoscope.spacecraft.status_channels import indicators
from src.chronoscope.spacecraft.unexplained import FEWEST_STRETCHES, LAGS, STANDS_OUT, levels, off_closest, repeats, scores, stillness, stretches

FLAG = 3.29  # EXP-012's frozen flag threshold
TOO_SHORT = ("No score reaches the 3.29 flag level. The history is short for an event of this length, so only a change far beyond anything seen "
             "before could reach it: this does not mean that nothing happened. The order is then the best hint there is.")
FIRST_DAY = ("This event is longer than a day, and only its first 24 hours were looked at. If the trouble grew slowly, mark the last day instead: "
             "on real wind turbine failures that built up over days or weeks, the first day pointed at the failed part in 1 of 24, the last day in 10.")
WHOLE_EVENT = ("This event is longer than a day. The order looks at all of it (up to two weeks), but what is called unusual, and the plots, go by the first 24 hours. "
               "On real river sensor failures of more than two days the failed sensor was among the first three for 26%, out of about 80 (EXP-066). If the trouble grew slowly, "
               "mark its last day as well and compare.")
GUARD = 24  # bins around a known event kept out of the reference, as in EXP-012
MIN_WINDOWS = 100
MAX_STATES = 50
MAX_PAST = 200  # the latest known events that a report compares with
DAY = pd.Timedelta(days=1)
DEFAULT_LENGTH = pd.Timedelta(minutes=30)
BEFORE = pd.Timedelta(minutes=30)  # a slow shift is measured from this long before the start
MAX_MOVES = 1_000_000  # samples before a short event that its description looks at
SHORT = pd.Timedelta(hours=2)  # events up to this long are ordered by the finer score
MAX_CELLS = 60_000_000  # samples times series that the channels are explained from: about half a gigabyte
MAX_SERIES = 400  # more channels and states than this are not explained by each other
ROWS_PER_TERM = 5  # normal samples for every number that is learned
LONG_STEP = rc.BIN  # an event longer than SHORT is looked at in steps of this, or of the fastest channel if that is slower
LONG_PAST = 120 * DAY  # and compared with this much time before it
LONG_MOST = 14 * DAY  # of a longer event only this much is looked at
LEAD = 1.5  # in a long event a first score of at least this many times the fourth is a clear lead (EXP-070)
LEAD_FLOOR = 0.3  # a fourth score below this counts as this
LEAD_CHANNELS = 15  # tested with at least this many channels
LATE = 3  # times a channel's usual step without a new sample at the end of an event: its data are late
GAP = 10  # samples: nobody sent anything for this long
APART = pd.Timedelta(days=365)  # samples this far from all others, and few, have a wrong date (``dated_right``)
FEW = 0.01  # share of all samples
HUGE = 2.0 ** 50  # numbers further from their middle than this are scaled down before they are kept in single precision


@dataclass
class ChannelResult:
    channel: str
    kind: str
    score: float
    coverage: float  # share of reference bins with a sample
    onset: pd.Timestamp | None = None  # first unusual 5-minute bin; indicative only
    detail: str = ""
    onset_late: pd.Timestamp | None = None  # first bin beyond everything in the reference sample
    up: float = 1.0  # -1 if it went down; status channels always 1
    short: float | None = None  # the finer score; only in events of at most SHORT
    rest: float | None = None  # the finer score of what the other channels do not explain
    steady: float = 0.0  # the score of a steady difference to the channels that measure nearly the same (EXP-062)
    still: float = 0.0  # the score of standing still for unusually long (EXP-063)
    hints: float = 0.0  # what is added for the order in a short event with enough history (EXP-072)
    whole: float | None = None  # the sum of four scores over the whole event; only in events longer than SHORT (EXP-065)

    @property
    def shown(self) -> float:
        """The score that the order goes by."""
        return self.apart + self.hints if self.whole is None else self.whole

    @property
    def apart(self) -> float:
        """How unusual once the other channels are taken out, or against those that measure the same, or as a channel that stands still."""
        return max(self.steady, self.still, next(x for x in (self.rest, self.short, self.score) if x is not None))

    @property
    def reacts(self) -> bool:
        """Unusual against its own history, but much less so once the other channels are taken out. The margin is there because
        very large moves are cut off before that, which alone costs a part of the score."""
        return self.rest is not None and self.short >= FLAG > self.apart and self.short - self.apart >= 1

    @property
    def misfit(self) -> bool:
        """As usual against its own history, but not what the other channels lead one to expect."""
        return self.short is not None and max(self.steady, self.rest or 0.0) >= FLAG > self.short

    @property
    def flagged(self) -> bool:
        """Unusual alone, or once the other channels are taken out. In a longer event the 5-minute score decides: only for that the level is known."""
        if self.whole is not None:
            return self.score >= FLAG
        return self.apart >= FLAG or (self.short is not None and self.short >= FLAG)


@dataclass
class RankResult:
    start: pd.Timestamp
    end: pd.Timestamp
    window: tuple[pd.Timestamp, pd.Timestamp]
    reference: tuple[pd.Timestamp, pd.Timestamp]
    ranked: list[ChannelResult] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    past: list[tuple[pd.Timestamp, pd.Timestamp]] = field(default_factory=list)  # known events that ended before
    operating: list[str] = field(default_factory=list)  # the channels whose effect on the others was allowed for
    steps: list[str] = field(default_factory=list)  # what should have followed and did not (pilot/steps.py), for the hints
    full: pd.Timestamp | None = None  # set in an early answer: the full one looks at the data up to this time
    past_scores: dict[str, np.ndarray] = field(default_factory=dict)  # channel -> its score in each of them (negative: it went down), or NaN

    @property
    def few_stretches(self) -> bool:
        """A short event in a history that holds too few stretches of its length for a rarity of FLAG, whatever the channels did."""
        return self.finer and (self.start - self.reference[0]) < (self.end - self.start) * 10 ** FLAG

    @property
    def finer(self) -> bool:
        """Ordered by the finer score for short events."""
        return bool(self.ranked) and self.ranked[0].short is not None

    @property
    def long(self) -> bool:
        """Ordered by the sum of four scores over the whole event."""
        return bool(self.ranked) and self.ranked[0].whole is not None

    @property
    def clear_lead(self) -> bool | None:
        """Is the first channel far ahead of the fourth? None where that was not tested: short events, few channels, nothing unusual."""
        if not self.long or len(self.ranked) < LEAD_CHANNELS or not any(x.flagged for x in self.ranked):
            return None
        return self.ranked[0].shown >= LEAD * max(self.ranked[3].shown, LEAD_FLOOR)

    @property
    def explained(self) -> bool:
        """Ordered by what the other channels do not explain."""
        return bool(self.ranked) and self.ranked[0].rest is not None


def dated_right(series: Iterable[pd.Series]) -> tuple[pd.Timestamp, pd.Timestamp, int]:
    """
    First and last time of the data without the samples whose date must be wrong, and how many those are.

    A satellite that restarts often counts from 1970 until its clock is set. One such line would make its history 50 years
    long, and nearly all of it empty: every channel then seems unusual, and too little history looks like plenty. Wrong are
    less than FEW of the samples, away from the rest by more than APART and by more than the time that the rest covers.
    """
    spans = []  # stretches of data between gaps of more than APART: [first, last, samples]
    for s in series:
        t = s.index
        cuts = np.flatnonzero(np.diff(t.asi8) > APART // pd.Timedelta(1, t.unit)) + 1 if len(t) and t[-1] - t[0] > APART else []
        for i, j in zip([0, *cuts], [*cuts, len(t)]):
            if j > i:
                spans.append([t[i], t[j - 1], int(j - i)])
    joined = []
    for x in sorted(spans):
        if joined and x[0] - joined[-1][1] <= APART:
            joined[-1][1:] = max(joined[-1][1], x[1]), joined[-1][2] + x[2]
        else:
            joined.append(x)
    few, k = FEW * sum(x[2] for x in joined), max(range(len(joined)), key=lambda i: joined[i][2])
    first, last, wrong = joined[k]
    wrong = 0
    for side in (joined[k - 1::-1] if k else [], joined[k + 1:]):
        for i, (a, b, n) in enumerate(side):
            if max(first - b, a - last) > last - first and sum(x[2] for x in side[i:]) < few:
                wrong += sum(x[2] for x in side[i:])
                break
            first, last = min(first, a), max(last, b)
    return first, last, wrong


def _describe(kind: str, s: pd.Series, a: pd.Timestamp, b: pd.Timestamp) -> str:
    """What the channel did in the window [a, b], next to the 3 days before it."""
    x, past = s.loc[a:b], s.loc[a - 3 * DAY:a - pd.Timedelta(1)]
    if kind == "status":
        now = list(dict.fromkeys(x))
        shown = ", ".join(map(str, now[:6])) + (", ..." if len(now) > 6 else "")
        new = [w for w in now if w not in set(s.loc[:a - pd.Timedelta(1)])]
        text = f"states in the window: {shown}"
        return text + (f"; never seen before: {', '.join(map(str, new[:6]))}" if new else "")
    text = f"ranged {x.min():.4g} to {x.max():.4g} in the window"
    return text + (f"; {past.min():.4g} to {past.max():.4g} in the 3 days before" if len(past) else "")


def _null(err: rc.ChannelErrors, n_dev: int, w: int, starts: np.ndarray) -> np.ndarray:
    """Sorted largest errors of the normal windows of ``w`` bins that begin at ``starts``."""
    roll = maximum_filter1d(err.series[:, :n_dev], w, axis=1, origin=-(w // 2))
    return np.sort(roll[:, starts], axis=1)


def _load_allowed_for(q: pd.Series, i: int, j: int, busy: np.ndarray, condition: dict[str, pd.Series]) -> tuple[float, str] | None:
    """(EXP-047's score B for the samples i to j of ``q``, how far it shifted), or None without enough samples to fit."""
    lo = max(0, i - MAX_SAMPLES)
    at, busy = q.index[lo:j], busy[lo:].copy()
    then = np.empty((len(at), len(condition)))
    for k, c in enumerate(condition.values()):  # the last value known at the time of each sample
        p = c.index.searchsorted(at, "right") - 1
        busy |= p < 0
        then[:, k] = c.to_numpy(float)[np.maximum(p, 0)]
    a, b = i - lo, j - lo
    before = a - int(at.searchsorted(at[a] - BEFORE))
    if before < 1 or b - a < 2 or busy[a:].any() or (~busy[:a]).sum() < MIN_WINDOWS:
        return None
    v = q.to_numpy(float)[lo:j]
    score, _ = adjusted_score(v, then, a, b, before, busy)
    rest = left_over(v, then, a, ~busy)
    return score, (f"; allowing for {', '.join(condition)}, it moved {rest[(a + b) // 2:].mean() - rest[a - before:a].mean():+.4g} "
                   "from the half hour before")


def _short_score(series: list[pd.Series], start: pd.Timestamp, end: pd.Timestamp, known: list, kind: str,
                 condition: dict[str, pd.Series]) -> tuple[float, str]:
    """(EXP-041's score of a channel for the samples from ``start`` to ``end``, what it did then). Without samples: 0.
    With an operating ``condition``, a number gets EXP-047's score instead."""
    best, text = 0.0, "no data between the start and the end"
    for q in series:
        i, j = q.index.searchsorted(start), q.index.searchsorted(end, "right")
        if j > i:
            busy = np.zeros(j, dtype=bool)
            for x, y in known:
                busy[q.index.searchsorted(x):q.index.searchsorted(y, "right")] = True
            v, n = q.to_numpy(float)[:j], j - i
            allowed = _load_allowed_for(q, i, j, busy, condition) if condition and kind != "status" else None
            best = max(best, allowed[0] if allowed else plant_score(v, i, j, busy))
            text = f"went between {v[i:].min():.4g} and {v[i:].max():.4g} during the event"
            blocks = min(i, MAX_MOVES) // n
            past = v[i - blocks * n:i].reshape(blocks, n)[~busy[i - blocks * n:i].reshape(blocks, n).any(axis=1)]
            if n > 1 and len(past) >= MIN_WINDOWS:
                text += (f", a move of {np.ptp(v[i:]):.4g}; in 95% of equally long times before it moved "
                         f"{np.quantile(np.ptp(past, axis=1), 0.95):.4g} or less")
            text += allowed[1] if allowed else ""
    return best, "" if kind == "status" else text  # a status channel's states say more than its 0/1 series


def _side_by_side(series: dict[str, list[pd.Series]], start: pd.Timestamp, end: pd.Timestamp, known: list, least: pd.Timedelta | None = None, most: pd.Timedelta | None = None) -> tuple | None:
    """All channels at the same times, for ``_explained_by``: (values, first sample of the event, samples that are not normal,
    where the data come back after a gap, channels whose data stop before the end of the event, channels with a hole in the event, the step). None where there is too little to learn from.
    ``least``: the smallest step between two times. ``most``: how far back to go."""
    columns = [(c, q) for c, qs in series.items() for q in qs]
    steps = [np.median(np.diff(q.index[-10_000:].asi8)) for _, q in columns if len(q) > max(LAGS)]
    if len(columns) < 2 or len(columns) > MAX_SERIES or not steps or min(steps) <= 0:
        return None
    unit = columns[0][1].index.unit
    step = max(pd.Timedelta(int(min(steps)), unit), least or pd.Timedelta(0))
    # every sample of the fastest channel, counted from the start of the event; the others keep their last value
    before = min(int((start - min(q.index[0] for _, q in columns)) / step), MAX_SAMPLES, MAX_CELLS // len(columns), int(most / step) if most else MAX_SAMPLES)
    at = pd.DatetimeIndex(start + step * np.arange(-before, int((end - start) / step) + 1)).as_unit(unit)
    b = len(at)
    v, last = np.empty((b, len(columns)), dtype=np.float32), np.full(b, np.iinfo(np.int64).min)
    holes = np.zeros(len(columns), dtype=bool)
    for k, (_, q) in enumerate(columns):
        x, p = q.to_numpy(float), q.index.searchsorted(at, "right") - 1
        middle = np.median(x[-10_000:])  # so that a large number keeps its small changes
        far = x[np.maximum(p, 0)] - middle
        if (most_off := np.abs(far).max()) > HUGE:  # packed bits read as a number: as an infinity it would spoil the scores of all channels
            far = np.ldexp(far, -int(np.frexp(most_off)[1]))  # a power of two, so nothing is rounded; the scores do not depend on the unit
        v[:, k] = far
        holes[k] = ((at.asi8 - q.index.asi8[np.maximum(p, 0)])[before:] > LATE * np.median(np.diff(q.index[-10_000:].asi8))).any() if len(q) > 1 else True
        last = np.where(p >= 0, np.maximum(last, q.index.asi8[np.maximum(p, 0)]), last)
    busy = at.asi8 - last > GAP * step.value // pd.Timedelta(1, unit).value
    ends = np.flatnonzero(busy[:-1] & ~busy[1:]) + 1  # where the data come back
    for x, y in known:
        busy[at.searchsorted(x):at.searchsorted(y, "right")] = True
    busy[before:] = False
    if (~busy[:before]).sum() < ROWS_PER_TERM * (len(columns) * (1 + len(LAGS)) + 1):
        return None
    late = np.array([end - q.index[max(q.index.searchsorted(end, "right") - 1, 0)] > max(GAP * step, LATE * pd.Series(q.index[-10_000:]).diff().median())
                     for _, q in columns])
    return v, before, busy, ends[ends < before], late, holes, step


def _rest(v: np.ndarray, a: int, b: int, busy: np.ndarray, starts: np.ndarray, late: np.ndarray, holes: np.ndarray) -> np.ndarray:
    return scores(v, a, b, busy, starts)


def _steady(v: np.ndarray, a: int, b: int, busy: np.ndarray, starts: np.ndarray, late: np.ndarray, holes: np.ndarray) -> np.ndarray:
    """EXP-062's score. Channels whose data are late are left out: their last value stands still, and those that measure the
    same would seem to be wrong."""
    out = np.zeros(v.shape[1])
    if (~late).sum() > 1:
        out[~late] = levels(v[:, ~late] if late.any() else v, a, b, busy, starts)
    return out


def _still(v: np.ndarray, a: int, b: int, busy: np.ndarray, starts: np.ndarray, late: np.ndarray, holes: np.ndarray) -> np.ndarray:
    """EXP-063's score. A channel that sends nothing for a while only seems to stand still."""
    return np.where(late | holes, 0.0, stillness(v, a, b, busy))


def _hints(own: dict[str, float], series: dict[str, list[pd.Series]], start: pd.Timestamp, end: pd.Timestamp, grid: tuple | None) -> dict[str, float]:
    """EXP-072, what is added to a channel's score in a short event: half its ``own`` score, half that of a move against its closest channels, and that of
    repeated values. Empty with fewer than FEWEST_STRETCHES earlier stretches."""
    if grid is None:
        return {}
    v, before, busy, *_ = grid
    begin = stretches(before, len(v), busy)
    if len(begin) < FEWEST_STRETCHES:
        return {}

    def closest(v, a, b, busy, starts, late, holes) -> np.ndarray:
        out = np.zeros(v.shape[1])
        if (~late).sum() > 1:  # as in ``_steady``
            out[~late] = off_closest(v[:, ~late] if late.any() else v, a, b, busy, begin)
        return out

    def again(v, a, b, busy, starts, late, holes) -> np.ndarray:
        return np.where(late | holes, 0.0, repeats(v, a, b, begin))

    near, same = _explained_by(closest, series, start, end, grid), _explained_by(again, series, start, end, grid)
    return {c: (own[c] + near[c]) / 2 + same[c] for c in series}


def _explained_by(score, series: dict[str, list[pd.Series]], start: pd.Timestamp, end: pd.Timestamp, grid: tuple | None) -> dict[str, float]:
    """``score`` per channel; a channel that sent nothing in the event has 0."""
    if grid is None:
        return {}
    v, before, busy, starts, late, holes, _ = grid
    out: dict[str, float] = {}
    for (c, q), s in zip([(c, q) for c, qs in series.items() for q in qs], score(v, before, len(v), busy, starts, late, holes)):
        silent = q.index.searchsorted(start) == q.index.searchsorted(end, "right")
        out[c] = max(out.get(c, 0.0), 0.0 if silent else float(s))
    return out


def _not_explained(series: dict[str, list[pd.Series]], start: pd.Timestamp, end: pd.Timestamp, known: list) -> dict[str, float]:
    """EXP-059's score per channel: its finer score after everything is taken out that the other channels now and all
    channels just before explain. Empty where there is too little to learn that from."""
    return _explained_by(_rest, series, start, end, _side_by_side(series, start, end, known))


def _best(series: dict[str, list[pd.Series]], values: np.ndarray) -> dict[str, float]:
    """The largest value per channel; a status channel has one for every state."""
    out: dict[str, float] = {}
    for c, x in zip([c for c, qs in series.items() for _ in qs], values):
        out[c] = max(out.get(c, 0.0), float(x))
    return out


def _first_hours(series: dict[str, list[pd.Series]], kinds: dict[str, str], start: pd.Timestamp, known: list) -> dict[str, float]:
    """The score that short events are ordered by, for the first two hours of a longer one."""
    end = start + SHORT
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        alone = dict(zip(series, pool.map(lambda c: _short_score(series[c], start, end, known, kinds[c], {})[0], series)))
    grid = _side_by_side(series, start, end, known)
    rest = _explained_by(_rest, series, start, end, grid) if max(alone.values()) >= STANDS_OUT else {}
    steady, still = _explained_by(_steady, series, start, end, grid), _explained_by(_still, series, start, end, grid)
    return {c: max(steady.get(c, 0.0), still.get(c, 0.0), rest.get(c, alone[c])) for c in series}


def _whole_event(series: dict[str, list[pd.Series]], kinds: dict[str, str], start: pd.Timestamp, end: pd.Timestamp, known: list) -> dict[str, float]:
    """EXP-066, what comes on top of the 5-minute score in an event longer than SHORT: the score of the first two hours, how far the channel
    has moved from the others over the whole event (EXP-065), and how much more restless it is than on the day before (counts three times). Empty where there is too little to learn from."""
    grid = _side_by_side(series, start, end, known, LONG_STEP, LONG_PAST)
    if grid is None:
        return {}
    v, before, busy, *_, step = grid
    z = standard(v.astype(float), before)
    hours = _first_hours(series, kinds, start, known)
    over = _best(series, shifted(z, before, busy)), _best(series, WEIGHT * unrest(z, before, step, busy))
    return {c: hours[c] + sum(x[c] for x in over) for c in series}


def rank(store: Store, start, end=None, *, baseline_days: float | None = None, compare: bool = True,
         finer: bool = True, explain: bool = True) -> RankResult:
    """``compare``: also score the known events that ended before ``start``, for pilot/seen.py.
    ``finer``: order events of at most SHORT by the finer score; off where no fault time is given (pilot/fleet.py).
    ``explain``: in those, take out what the other channels explain; off in early answers, which were tested without it."""
    start = utc(start)
    end = utc(end) if end is not None else start + DEFAULT_LENGTH
    if end < start:
        raise PilotError("the end of the anomaly is before its start")
    a, b = rc.event_window(AnomalyEvent("pilot", "Anomaly", (), start, end))
    long = finer and explain and end - start > SHORT
    last = max(b, min(end, start + LONG_MOST)) if long else b
    loaded, firsts = {}, []
    for c in store.channels:
        kind, s = store.load(c, end=last)
        if len(s.loc[:b]):
            firsts.append(s.index[0])
            loaded[c] = (kind, s)
    if not loaded:
        raise PilotError(f"the store has no data before {b} UTC")
    for c, (kind, s) in loaded.items():
        if kind == "numeric" and np.abs(s.to_numpy()).max() >= HUGE_READING:  # next to it the channel would seem to have stood still ever since
            flipped = no_reading(s.to_numpy()) & (np.abs(s.to_numpy()) >= HUGE_READING) & (s.index < start)
            loaded[c] = (kind, s[~flipped])
    first, _, wrong = dated_right([s for _, s in loaded.values()])
    if wrong and first <= start:
        loaded = {c: (kind, s) for c, (kind, full) in loaded.items() if len((s := full.loc[first:]).loc[:b])}
        firsts = [s.index[0] for _, s in loaded.values()]
    t0 = min(firsts).floor("D")
    if baseline_days:
        t0 = max(t0, (a - baseline_days * DAY).floor("D"))
    n_dev, ia, ib = int((a - t0) // rc.BIN), int((a - t0) // rc.BIN), int((b - t0) // rc.BIN)
    w = next(q for q in rc.LENGTHS if q >= ib - ia + 1)
    warmup = rc.WARMUP_BINS if n_dev >= 3 * rc.WARMUP_BINS else rc.ENV_BINS
    nominal = np.ones(max(n_dev, 0), dtype=bool)
    for x, y in store.meta["known_events"]:
        lo, hi = int((utc(x) - t0) // rc.BIN) - GUARD, int((utc(y) - t0) // rc.BIN) + GUARD + 1
        nominal[max(0, lo):max(0, hi)] = False
    bad = np.r_[0, np.cumsum(~nominal)]
    at = np.arange(min(warmup, n_dev), max(n_dev - w, 0))
    usable = int((bad[at + w] - bad[at] == 0).sum()) if len(at) else 0
    if usable < MIN_WINDOWS:
        raise PilotError(f"not enough normal history before {a} UTC: the store starts {min(firsts)} UTC and the method "
                         "needs at least about 4 days (months are better)")
    starts = {w: rc.null_starts(nominal, w, warmup)}

    res = RankResult(start, end, (a, b), (t0, a))
    spans = []  # first and last bin and window end of every past event
    if compare:
        for x, y in sorted({(utc(x), utc(y)) for x, y in store.meta["known_events"]})[-MAX_PAST:]:
            c, d = rc.event_window(AnomalyEvent("past", "Anomaly", (), x, y))
            if y < start and c >= t0 + rc.BIN * warmup:
                ja, jb = int((c - t0) // rc.BIN), int((d - t0) // rc.BIN)
                v = next(q for q in rc.LENGTHS if q >= jb - ja + 1)
                if v not in starts:  # its own windows: a longer one from the same start could run into a known event
                    try:
                        starts[v] = rc.null_starts(nominal, v, warmup)
                    except ValueError:  # no normal stretch that long
                        starts[v] = np.array([], int)
                if len(starts[v]) >= MIN_WINDOWS:
                    res.past.append((x, y))
                    spans.append((ja, jb, v, c, d))
    finer = finer and end - start <= SHORT
    known = [(utc(x), utc(y)) for x, y in store.meta["known_events"]]
    condition = {}
    for c in (store.meta.get("operating") or []) if finer else []:
        kind, s = loaded.get(c, ("", None))
        if kind == "numeric":
            condition[c] = s
        else:
            res.warnings.append(f"channels.operating names {c}, which has no numbers here, so it was not allowed for.")
    res.operating = list(condition)
    found, used, longer = [], {}, {}
    for c, (kind, full) in loaded.items():
        if c in condition:
            res.skipped[c] = "operating condition (channels.operating), not ranked"
            continue
        s = full.loc[t0:b]
        x = s.loc[a:b]
        if x.empty:
            res.skipped[c] = "no data in the window"
            continue
        if kind == "status" and s.nunique() > MAX_STATES:
            res.skipped[c] = f"text with more than {MAX_STATES} different values"
            continue
        series = indicators(s) if kind == "status" else [s]
        best, onset, late, up = None, None, None, 1.0
        before = np.full(len(spans), np.nan)
        for q in series:
            bins = rc.bin_series(q, t0, ib + 1)
            err = rc.ChannelErrors(bins)
            null = _null(err, n_dev, w, starts[w])
            has = [k for k in range(2) if null[k, -1] >= 0]
            if not has:
                continue
            nulls = {w: null}
            for i, (ja, jb, v, c0, c1) in enumerate(spans):
                y = q.loc[c0:c1]
                if len(y):
                    if v not in nulls:
                        nulls[v] = _null(err, n_dev, v, starts[v])
                    e = rc.window_error(err, ja, jb, y.loc[max(c0, t0 + rc.BIN * jb):])
                    was = sum(rc.rarity(e[k], nulls[v][k]) for k in has)
                    before[i] = was * direction(y, err.med[ja]) if kind != "status" else np.fmax(before[i], was)
            e = rc.window_error(err, ia, ib, q.loc[max(a, t0 + rc.BIN * ib):b])
            v = sum(rc.rarity(e[k], null[k]) for k in has)
            if kind != "status":
                up = direction(x, err.med[ia])
            if best is None or v > best:
                best = v
                hit, sure = np.zeros((2, ib + 1 - ia), dtype=bool)
                for k in has:
                    hit |= err.series[k, ia:ib + 1] > max(np.quantile(null[k], 0.95), 0)
                    sure |= err.series[k, ia:ib + 1] > max(null[k, -1], 0)
                onset = t0 + rc.BIN * (ia + int(np.argmax(hit))) if hit.any() else None
                late = t0 + rc.BIN * (ia + int(np.argmax(sure))) if sure.any() else None
        if best is None:
            res.skipped[c] = "no history to compare with"
            continue
        res.past_scores[c] = before
        seen = np.unique(((s.loc[:a - pd.Timedelta(1)].index - t0) // rc.BIN).to_numpy())
        used[c] = series
        if long:
            longer[c] = indicators(full.loc[t0:]) if kind == "status" and full.loc[t0:].nunique() <= MAX_STATES else [full.loc[t0:]] if kind != "status" else series
        found.append(ChannelResult(c, kind, float(best), len(seen) / n_dev, onset, _describe(kind, full, a, b), late, up))
    if not found:
        raise PilotError(f"no channel has both data between {a} and {b} UTC and history before it")
    order = rc.ranking(np.array([f.score for f in found]), np.ones(len(found), dtype=bool), np.random.default_rng(rc.SEED))
    res.ranked = [found[i] for i in order]
    if finer:
        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            for f, (short, detail) in zip(found, pool.map(lambda f: _short_score(used[f.channel], start, end, known, f.kind, condition), found)):
                f.short, f.detail = short, detail or f.detail
    stands_out = finer and max(f.short for f in found) >= STANDS_OUT  # otherwise there is nothing to explain (EXP-060)
    grid = _side_by_side(used, start, end, known) if finer and explain and not condition else None
    rest = _explained_by(_rest, used, start, end, grid) if stands_out else {}
    steady = _explained_by(_steady, used, start, end, grid)
    still = _explained_by(_still, used, start, end, grid)
    hints = _hints({f.channel: f.short for f in found}, used, start, end, grid)
    for f in found:
        f.hints = hints.get(f.channel, 0.0)
        f.rest, f.steady, f.still = rest.get(f.channel), steady.get(f.channel, 0.0), still.get(f.channel, 0.0)
        note = (f"unusual by itself ({f.short:.2f}), but the other channels explain it, perhaps only a reaction" if f.reacts else
                f"not unusual by itself ({f.short:.2f}), but it does not fit the other channels" if f.misfit else "")
        if f.steady >= FLAG:
            note = "; ".join(x for x in (note, "a steady difference to the channels that otherwise show nearly the same") if x)
        if f.still >= FLAG:
            note = "; ".join(x for x in (note, "its value stands still for unusually long") if x)
        f.detail = "; ".join(x for x in (f.detail, note) if x)
    if long and (whole := _whole_event(longer, {f.channel: f.kind for f in found}, start, last, known)):
        for f in found:
            f.whole = f.score + whole[f.channel]
        res.ranked.sort(key=lambda f: -f.shown)
    if end - start > rc.CAP:
        res.warnings.append(WHOLE_EVENT if res.long else FIRST_DAY)
    if finer:
        res.ranked.sort(key=lambda f: -f.shown)  # equal ones stay in the order of the 5-minute score
        res.steps = late_steps({c: s.loc[t0:] for c, (_, s) in loaded.items() if c not in res.skipped}, start, end, known)

    days = n_dev / 288
    if days < 90:
        res.warnings.append(f"Only {days:.0f} days of history; the method was validated with years.")
    sparse = [f for f in found if f.coverage < 1 / 3]
    if sparse:
        res.warnings.append(f"{len(sparse)} of {len(found)} channels are sparse (data in under a third of the 5-minute "
                            "steps), so gaps can look like normal behaviour and scores run high. Not validated on such data.")
    if len(found) <= 3:
        res.warnings.append("Three channels or fewer: a top-3 ranking says nothing.")
    if not any(f.flagged for f in found):
        res.warnings.append(TOO_SHORT if res.few_stretches else "No channel stands out: none reaches the 3.29 flag level.")
    return res


def check(store: Store) -> dict:
    """Data-quality summary of a store."""
    rows, wrong = [], 0
    ends = [t for c in store.channels for x in store.chunks(c)[:1] + store.chunks(c)[-1:] for t in (x["first"], x["last"])]
    if ends and max(ends) - min(ends) > APART.value:  # one channel in memory at a time
        begin, stop, wrong = dated_right(store.load(c)[1] for c in store.channels)
    for c in store.channels:
        kind, s = store.load(c)
        s = s.loc[begin:stop] if wrong else s
        if s.empty:
            rows.append({"channel": c, "kind": kind, "samples": 0, "notes": ["no usable samples"]})
            continue
        step = s.index.to_series().diff().dropna()
        bins = len(np.unique((s.index - s.index[0].floor("D")) // rc.BIN))
        span = max(1, int((s.index[-1] - s.index[0]) // rc.BIN) + 1)
        notes = []
        if s.nunique() == 1:
            notes.append("never changes")
        if kind == "status" and s.nunique() > MAX_STATES:
            notes.append("too many different texts, will not be ranked")
        if bins / span < 1 / 3:
            notes.append("sparse")
        if s.index[-1] > pd.Timestamp.now("UTC").tz_localize(None) + DAY:
            notes.append("has times in the future")
        if s.index[0] < pd.Timestamp("1990-01-01"):
            notes.append("has times before 1990")
        rows.append({"channel": c, "kind": kind, "unit": store.meta["units"].get(c, ""), "samples": len(s),
                     "first": str(s.index[0]), "last": str(s.index[-1]),
                     "typical_step_s": float(step.median().total_seconds()) if len(step) else None,
                     "longest_gap_h": round(step.max().total_seconds() / 3600, 2) if len(step) else None,
                     "coverage": round(bins / span, 3),
                     "range": f"{s.min():.4g} to {s.max():.4g}" if kind == "numeric" else f"{s.nunique()} states",
                     "notes": notes})
    have = [r for r in rows if r["samples"]]
    if not have:
        raise PilotError("the store is empty")
    first, last = min(r["first"] for r in have), max(r["last"] for r in have)
    days = (pd.Timestamp(last) - pd.Timestamp(first)) / DAY
    return {"name": store.meta["name"], "first": first, "last": last, "days": round(days, 1),
            "numeric": sum(r["kind"] == "numeric" for r in have), "status": sum(r["kind"] == "status" for r in have),
            "sparse": sum("sparse" in r["notes"] for r in have), "wrong_dates": wrong, "ready": days >= 5, "channels": rows}
