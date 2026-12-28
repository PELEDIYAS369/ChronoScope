"""Anomaly report: Markdown and one self-contained HTML file (inline SVG plots, no scripts, no network)."""

from __future__ import annotations

from dataclasses import replace
from html import escape
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot.hints import NOTE, hints
from src.chronoscope.pilot.ranking import FLAG, TOO_SHORT, RankResult
from src.chronoscope.pilot.seen import NOTE as SEEN_NOTE
from src.chronoscope.pilot.seen import lines as seen_before
from src.chronoscope.pilot.state import write_text
from src.chronoscope.pilot.store import Store

TOP = 5
BEFORE, AFTER = pd.Timedelta(hours=24), pd.Timedelta(hours=6)
MAX_LANES = 6

LIMITS = [
    "This finds the channels an anomaly affected. It does not find the cause.",
    "It needs the time of the anomaly from you.",
    "Validated on two ESA missions with numeric telemetry: an affected channel was in the top 3 for 51 of 55 and 5 of 6 "
    "anomalies it was never tuned on. On a third mission with status channels it got 4 of 4, but so did a much simpler method.",
    "Events of at most 2 hours are ordered by a finer score. On a real test plant the tampered control loop was among its first 3 for 54 of 58 "
    "staged attacks, but first for only 30 of 50 in an earlier test. On ESA's spacecraft it was checked only on data used before.",
    ("What the other channels explain is taken out of that score. On 198 real drone troubles the system that failed was then among the first 3 for 64%, "
     "and for 52% without it. The gain was in mechanical and electrical troubles only (EXP-059). On 60 sensor failures of a simulated drone it was 80% and 25% (EXP-060)."),
    ("Allowing for the load (channels.operating) was tested on one ship engine with slow faults: the faulty part was among the first 3 in 13 of 13 "
     "runs, and in 6 of 13 without it (EXP-047)."),
    "Not validated on your satellite, on sparse data, or on short histories.",
    "Live automatic detection is not validated: our test on continuous recorded data failed (EXP-015). A test on pre-cut segments passed (EXP-018).",
    "Onset times are indicative only. The order in which channels react has not worked as a guide to the cause (EXP-010).",
]

SHORT_LIMITS = ("This shows which channels were affected, not why. It was tested on other satellites, not on yours. "
                "Check the plots before acting.")


def _t(t: pd.Timestamp) -> str:
    return t.strftime("%Y-%m-%d %H:%M")


def explanation(r: RankResult) -> str:
    """Plain-English summary."""
    top = r.ranked[0]
    if not any(x.flagged for x in r.ranked) and r.few_stretches:
        return (f"{TOO_SHORT} Check {', '.join(x.channel for x in r.ranked[:3])} first ({top.channel} {top.detail}).")
    if not any(x.flagged for x in r.ranked):
        return (f"Nothing stands out. Between {_t(r.window[0])} and {_t(r.window[1])} UTC every channel behaved about as it "
                "normally does. The anomaly may not show in these channels, or the time may be off.")
    if r.finer:
        names = [x.channel for x in r.ranked[:3]]
        n = sum(x.flagged for x in r.ranked[3:])
        others = f" {n} other channel{'s' if n > 1 else ''} also stood out." if n else ""
        return (f"Check {', '.join(names[:-1])} and {names[-1]} first." if len(names) > 1 else f"Check {names[0]} first.") + (
            f" Between {_t(r.start)} and {_t(r.end)} UTC {'they' if len(names) > 1 else 'it'} behaved most unusually compared with "
            f"{'their' if len(names) > 1 else 'its'} own history ({top.channel} {top.detail}).{others} "
            "The first one is often next to the cause rather than the cause itself.")
    n = sum(x.flagged for x in r.ranked) - 1
    others = f" {n} other channel{'s' if n > 1 else ''} also stood out." if n else ""
    return (f"{top.channel} behaved most unusually between {_t(r.window[0])} and {_t(r.window[1])} UTC, compared with its "
            f"own history ({top.detail}).{others} Start looking there; it may be a symptom rather than the cause.")


TRUST = {  # EXP-070, counted over the answers that show this note: events of more than two hours with something unusual
    True: ("Clear lead: the first channel is far ahead of the fourth. In a test on real sensor failures in two rivers, the failed sensor was among the first three "
           "for about 2 in 3 answers like this (90 of 128). These numbers do not come from satellites."),
    False: ("No clear lead: the first channels are close together. In a test on real sensor failures in two rivers, the failed sensor was among the first three "
            "for about 2 in 5 answers like this (109 of 252), so look further down the list too. These numbers do not come from satellites."),
}


def trust(r: RankResult) -> str:
    """How often answers like this one were right in a test; empty where that was not tested."""
    return TRUST.get(r.clear_lead, "")


def early_note(r: RankResult) -> str:
    """What an early answer says about itself."""
    return (f"Early answer, from the first {(r.end - r.start) / pd.Timedelta(minutes=1):.0f} minutes after the marked time; it may change. "
            f"The full one follows once data up to {_t(r.full)} UTC are in.")


def summary(r: RankResult) -> str:
    if r.full is not None:
        return f"{early_note(r)} {summary(replace(r, full=None))}"
    n = sum(x.flagged for x in r.ranked)
    when = f"Between {_t(r.window[0])} and {_t(r.window[1])} UTC"
    if not n and r.few_stretches:
        return f"{when}: {TOO_SHORT[0].lower()}{TOO_SHORT[1:]}"
    if not n:
        return f"{when}, no channel stood out. The problem may not show in these channels, or the time may be off."
    return f"{when}, {n} of {len(r.ranked)} channels behaved unusually compared with their own history."


def top3(r: RankResult) -> list[tuple[str, str]]:
    """(channel, one-line reason) of the three most unusual channels."""
    return [(x.channel, ("unusual: " if x.flagged else "within its usual behaviour: ") + x.detail) for x in r.ranked[:3]]


def cause_hint(found: list[str]) -> str:
    """The command hint if there is one; otherwise say that there is none."""
    return next((h for h in found if "ommand-linked" in h or "command log" in h),
                "None. Add a command log to the mapping file to get one.")


# --------------------------------------------------------------------------- #
# Plots
# --------------------------------------------------------------------------- #

W, H, LEFT, RIGHT, TOP_PAD, BOTTOM = 720, 150, 96, 10, 8, 24


def _thin(x: np.ndarray, y: np.ndarray, n: int = 600) -> tuple[np.ndarray, np.ndarray]:
    """At most about 2n points, keeping each slot's minimum and maximum so spikes survive."""
    if len(x) <= 2 * n:
        return x, y
    slot = np.minimum(((x - x[0]) * n / max(x[-1] - x[0], 1)).astype(int), n - 1)
    keep = []
    for idx in np.split(np.arange(len(x)), np.flatnonzero(np.diff(slot)) + 1):
        keep += sorted({idx[int(np.argmin(y[idx]))], idx[int(np.argmax(y[idx]))]})
    return x[keep], y[keep]


def plot_span(r: RankResult) -> tuple[pd.Timestamp, pd.Timestamp]:
    """What a plot shows: from a day before the anomaly to six hours after it (at most a day of it)."""
    return r.start - BEFORE, min(r.end, r.start + pd.Timedelta(days=1)) + AFTER


def svg_plot(s: pd.Series, kind: str, r: RankResult, unit: str = "") -> str:
    """The channel from a day before the anomaly to six hours after it."""
    lo, hi = plot_span(r)
    s = s.loc[lo:hi]
    if s.empty:
        return "<p>No samples to plot.</p>"
    pw, ph = W - LEFT - RIGHT, H - TOP_PAD - BOTTOM
    if kind == "status":
        lanes = list(dict.fromkeys(s))
        if len(lanes) > MAX_LANES:
            lanes = lanes[:MAX_LANES - 1] + ["(other)"]
        place = {w: i for i, w in enumerate(lanes)}
        vals = np.array([place.get(v, len(lanes) - 1) for v in s], dtype=float)
        ymin, ymax, ticks = -0.5, len(lanes) - 0.5, [(i, str(w)) for i, w in enumerate(lanes)]
    else:
        vals = s.to_numpy(dtype=float)
        ymin, ymax = float(vals.min()), float(vals.max())
        pad = (ymax - ymin) * 0.06 or max(abs(ymax) * 0.05, 0.5)
        ticks = [(v, f"{v:.4g}") for v in dict.fromkeys((ymin, ymax))]
        ymin, ymax = ymin - pad, ymax + pad

    def px(t):
        return LEFT + pw * ((t - lo) / (hi - lo))

    def py(v):
        return TOP_PAD + ph * (1 - (v - ymin) / (ymax - ymin))

    sec = (s.index - lo).total_seconds().to_numpy()
    step = float(np.median(np.diff(sec))) if len(sec) > 1 else 0.0
    x, y = _thin(sec, vals)
    span = (hi - lo).total_seconds()
    parts, prev = [], None
    for xi, yi in zip(x, y):
        gx, gy = LEFT + pw * xi / span, py(yi)
        if prev is None or xi - prev > max(10 * step, 3600):  # break the line at gaps
            parts.append(f"M{gx:.1f} {gy:.1f}h.01")
        else:
            parts.append(f"H{gx:.1f}V{gy:.1f}" if kind == "status" else f"L{gx:.1f} {gy:.1f}")
        prev = xi
    x0, x1, xs = px(r.window[0]), px(r.window[1]), px(r.start)
    name = escape(str(s.name))
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{name} around the anomaly">',
           f'<rect class="win" x="{x0:.1f}" y="{TOP_PAD}" width="{max(x1 - x0, 2):.1f}" height="{ph}"><title>Window '
           f'examined: {_t(r.window[0])} to {_t(r.window[1])} UTC</title></rect>']
    for v, label in ticks:
        short = label if len(label) <= 14 else label[:13] + "…"
        out.append(f'<line class="grid" x1="{LEFT}" x2="{W - RIGHT}" y1="{py(v):.1f}" y2="{py(v):.1f}"/>'
                   f'<text x="{LEFT - 6}" y="{py(v) + 4:.1f}" text-anchor="end">{escape(short)}</text>')
    label = name + (f" ({escape(unit)})" if unit else "")
    out.append(f'<path class="data" d="{"".join(parts)}"><title>{label}</title></path>')
    out.append(f'<line class="mark" x1="{xs:.1f}" x2="{xs:.1f}" y1="{TOP_PAD}" y2="{TOP_PAD + ph}"/>')
    for t, anchor in ((lo, "start"), (hi, "end")):
        out.append(f'<text x="{px(t):.1f}" y="{H - 8}" text-anchor="{anchor}">{_t(t)}</text>')
    out.append(f'<text x="{min(xs, 520):.1f}" y="{H - 8}" text-anchor="middle">anomaly {r.start:%H:%M}</text></svg>')
    return "".join(out)


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #

CSS = """
:root{--bg:#fff;--ink:#1d2327;--soft:#5b6670;--line:#d9dee3;--data:#2a78d6;--win:#e9edf1;--warn:#fff6df;--warnline:#c98a00}
@media (prefers-color-scheme:dark){:root{--bg:#16191c;--ink:#e8ebee;--soft:#a3adb6;--line:#363d44;--data:#6aa9f0;--win:#262d34;--warn:#2d2614}}
body{background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem}
h1{font-size:1.5rem;margin-bottom:.2rem}h2{font-size:1.15rem;margin-top:2rem}h3{font-size:1rem;margin:1.2rem 0 .2rem}
h1,h3,td,p,li{overflow-wrap:anywhere}
.soft{color:var(--soft);font-size:.9rem;margin:0}.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;min-width:560px;font-size:.9rem;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:.35rem .6rem .35rem 0;border-bottom:1px solid var(--line);vertical-align:top}
.box{background:var(--warn);border-left:4px solid var(--warnline);padding:.6rem 1rem;margin:1.2rem 0}
.box ul{margin:.3rem 0;padding-left:1.1rem}
svg{width:100%;height:auto;display:block}svg text{fill:var(--soft);font-size:11px}
.sum{border:1px solid var(--line);border-radius:8px;padding:.8rem 1.1rem;margin:1rem 0}
a{color:var(--data)}
.sum h2{font-size:.85rem;color:var(--soft);margin:.8rem 0 .1rem}.sum h2:first-child{margin-top:0}
.sum p,.sum ol{margin:0}.sum ol{padding-left:1.3rem}.sum .box{margin:.8rem 0 0;padding:.4rem .8rem;font-size:.9rem}
.win{fill:var(--win)}.grid{stroke:var(--line);stroke-width:1}
.data{fill:none;stroke:var(--data);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.mark{stroke:var(--ink);stroke-width:1.5;stroke-dasharray:4 3}
"""
# Nothing in a report may run or load, even if a name from the data ever got past the escaping
REPORT_POLICY = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
POLICY = f'<meta http-equiv="Content-Security-Policy" content="{REPORT_POLICY}">'
HEAD = ["#", "Channel", "Score", "First unusual (UTC)", "What it did"]


def _rows(r: RankResult) -> list[list[str]]:
    return [[str(i), x.channel, f"{x.shown:.2f}{' (unusual)' if x.flagged else ''}",
             _t(x.onset) if x.onset is not None else "-", x.detail] for i, x in enumerate(r.ranked[:20], 1)]


def _context(r: RankResult) -> list[str]:
    return [f"Anomaly: {_t(r.start)} to {_t(r.end)} UTC. Window examined: {_t(r.window[0])} to {_t(r.window[1])} UTC.",
            f"Compared with each channel's own history, {_t(r.reference[0])} to {_t(r.reference[1])} UTC.",
            f"Marked unusual: channels whose 5-minute score over the first day is {FLAG} or more. {len(r.ranked)} channels ranked, {len(r.skipped)} not." if r.long else
            f"Scores of {FLAG} or more{', before or after the other channels are taken out,' if r.explained else ''} are marked unusual. {len(r.ranked)} channels ranked, {len(r.skipped)} not.",
            *(["An event of at most 2 hours: channels are ordered by every sample between its start and end."] if r.finer else []),
            *([f"For the order, weaker hints are added to the scores: the channel's own score, a move against its three closest channels, and values that repeat. "
               f"They do not count for what is marked unusual, so a score of {FLAG} or more can be without a mark."] if any(x.hints for x in r.ranked) else []),
            *(["An event of more than 2 hours: the order goes by the sum of four scores: jumps and new extremes on the first day, the first two hours sample by sample, how "
               "far a channel has moved away from the others, and how much more restless it is than on the day before the event."] if r.long else []),
            *(["What the other channels explain was taken out of the scores, so that a part that only reacts does not come before the one that failed."]
              if r.explained else []),
            *([f"What follows {', '.join(r.operating)} was taken out of the numbers first; those channels are not ranked themselves."]
              if r.operating else [])]


def _md(text: str) -> str:
    return str(text).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace("\n", " ")


def markdown(store: Store, r: RankResult) -> str:
    out = [f"# {_md(store.meta['name'])}: anomaly at {_t(r.start)} UTC", "", _md(explanation(r)), "", *([f"**How far to trust this.** {trust(r)}", ""] if trust(r) else [])]
    if r.warnings:
        out += ["**Warnings**", "", *[f"- {_md(w)}" for w in r.warnings], ""]
    out += ["## Channels, most unusual first", "", "| " + " | ".join(HEAD) + " |", "|---" * len(HEAD) + "|",
            *["| " + " | ".join(map(_md, row)) + " |" for row in _rows(r)], "", *[f"- {c}" for c in _context(r)], ""]
    h = hints(store, r)
    if h:
        out += ["## Hints", "", *[f"- {_md(x)}" for x in h], "", f"*{NOTE}*", ""]
    out += ["## Seen before?", "", *[f"- {_md(x)}" for x in seen_before(store, r)], "", f"*{SEEN_NOTE}*", ""]
    if r.skipped:
        out += ["**Not ranked**", "", *[f"- {_md(c)}: {why}" for c, why in r.skipped.items()], ""]
    return "\n".join(out + ["## Limits", "", *[f"- {x}" for x in LIMITS], ""])


def _list(items) -> str:
    return "<ul>" + "".join(f"<li>{escape(str(x))}</li>" for x in items) + "</ul>"


def html(store: Store, r: RankResult) -> str:
    def e(x):
        return escape(str(x))

    title = f"{e(store.meta['name'])}: anomaly at {_t(r.start)} UTC"
    out = ['<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">' + POLICY + '<meta name="viewport" '
           f'content="width=device-width,initial-scale=1"><title>{title}</title><style>{CSS}</style></head><body>',
           f"<h1>{title}</h1>"]
    h, seen = hints(store, r), seen_before(store, r)
    out.append(f'<section class="sum"><h2>What happened</h2><p>{e(summary(r))}</p><h2>Look at these first</h2><ol>'
               + "".join(f"<li><strong>{e(c)}</strong> {e(why)}</li>" for c, why in top3(r))
               + "</ol>" + (f"<h2>How far to trust this</h2><p>{e(trust(r))}</p>" if trust(r) else "")
               + f'<h2>Seen before?</h2><p>{e(seen[0])}</p><h2>Cause hint</h2><p>{e(cause_hint(h))}</p>'
               + f'<div class="box">{e(SHORT_LIMITS)} '
               '<a href="#limits">All limits</a></div></section>')
    out += [f'<p class="soft">{e(c)}</p>' for c in _context(r)]
    if r.warnings:
        out.append('<div class="box"><strong>Warnings</strong>' + _list(r.warnings) + "</div>")
    if h:
        out.append(f'<h2>Hints</h2>{_list(h)}<p class="soft">{e(NOTE)}</p>')
    if r.past:
        out.append(f'<h2>Similar past events</h2>{_list(seen)}<p class="soft">{e(SEEN_NOTE)}</p>')
    out.append('<h2>Most unusual channels</h2><p class="soft">Shaded: window examined. Dashed line: anomaly time. '
               "Times in UTC.</p>")
    for i, x in enumerate(r.ranked[:TOP], 1):
        kind, s = store.load(x.channel, *plot_span(r))
        unit = str(store.meta["units"].get(x.channel, ""))
        out.append(f"<h3>{i}. {e(x.channel)}{f' ({e(unit)})' if unit else ''}</h3>"
                   f'<p class="soft">Score {x.shown:.2f}. {e(x.detail)}.</p>' + svg_plot(s, kind, r, unit))
    out.append('<h2>Ranking</h2><div class="scroll"><table><tr>' + "".join(f"<th>{h}</th>" for h in HEAD) + "</tr>" +
               "".join("<tr>" + "".join(f"<td>{e(c)}</td>" for c in row) + "</tr>" for row in _rows(r)) + "</table></div>")
    out.append('<div class="box" id="limits"><strong>Limits</strong>' + _list(LIMITS) + "</div>")
    if r.skipped:
        out.append("<h2>Not ranked</h2>" + _list(f"{c}: {w}" for c, w in r.skipped.items()))
    return "".join(out) + "</body></html>\n"


def write_report(store: Store, r: RankResult, folder: str | Path) -> tuple[Path, Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"anomaly_{r.start:%Y%m%dT%H%M%S}" + ("_early" if r.full is not None else "")
    md, page = folder / f"{stem}.md", folder / f"{stem}.html"
    write_text(md, markdown(store, r))
    write_text(page, html(store, r))  # last and whole: live mode takes a page that is there for a finished report
    return md, page
