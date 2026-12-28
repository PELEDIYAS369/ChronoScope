"""
A fair test on a team's own past anomalies, in two steps, on the team's own computer.

``pilot blind`` ranks every anomaly in a list of times, once, with the default settings, before anyone names the
affected channels. It writes the answers with a seal (a SHA-256 to note down or send to someone) and an empty form.
``pilot score`` compares the answers with the filled form: how often an affected channel was in the top 3, how often
luck would have managed it, and how often a plain z-score did.

Every anomaly in the list counts. One that could not be ranked is a miss; one whose channels the team does not know is
left out, and both are said. The seal shows that the answers were not changed after it was noted down. It cannot show
that nobody looked at the channels first.
"""

from __future__ import annotations

import csv
import difflib
import html
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.pilot import dates
from src.chronoscope.pilot.config import PilotError, utc
from src.chronoscope.pilot.incident import _sha256, input_fingerprints
from src.chronoscope.pilot.files import after
from src.chronoscope.pilot.ranking import DEFAULT_LENGTH, RankResult, rank
from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft.root_channel import chance_hit, paired_bootstrap, poisson_binomial_tail
from src.chronoscope.spacecraft.status_channels import SD_FLOOR, indicators
from src.chronoscope.version import describe

FORMAT = "chronoscope-blind-1"
TOP = 3
FEW = 10  # anomalies; below this the result says that it proves nothing
FORM_HEAD = ["id", "start", "end", "channels"]
ANSWERS, FORM, NAMES = "answers.json", "form.csv", "channels.csv"


def _table(path: Path) -> list[dict[str, str]]:
    """Rows of a CSV with lower-case column names; Excel's semicolons and byte-order mark are fine."""
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise PilotError(f"cannot read {path}: {e}") from e
    if raw.startswith((b"PK", b"\xff\xfe", b"\xfe\xff")):
        raise PilotError(f"{path} is not a CSV file; in Excel, save it as 'CSV UTF-8'")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")  # what Excel on Windows writes for a plain 'CSV'
    head = text.split("\n", 1)[0]
    rows = csv.DictReader(io.StringIO(text), delimiter=";" if head.count(";") > head.count(",") else ",")
    out = []
    for r in rows:
        extra = [x.strip() for x in r.pop(None, None) or [] if x.strip()]
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        if extra:  # several channels written without quotes: the cells past the header belong to the last column
            last = list(r)[-1]
            r[last] = ";".join([r[last], *extra])
        if any(r.values()):
            out.append(r)
    return out


def _times(cells: list[str | None], path: Path, timezone: str, clock: tuple[str, str | None] | None = None) -> list[pd.Timestamp | None]:
    """Times that are all written the same way; None where the cell is empty."""
    text = pd.Series([c or None for c in cells], dtype="string")
    if text.isna().all():
        return [None] * len(cells)
    counts = pd.to_numeric(text.dropna(), errors="coerce").notna().all() and not dates.readings(text)  # Unix times and 20260301120000 are dates
    if counts and not clock:
        raise PilotError(f"{path}: times such as {text.dropna().iloc[0]!r} are counts, not dates. If your telemetry has the same counting clock, name its column "
                         "too: --time-column NAME --time-format unix_s (and --epoch, the moment it was zero, if you know it)")
    if counts:
        return [None if t is pd.NaT else t for t in after(clock[1], dates.parse_times(text, clock[0]))]
    how = "write them with the year first, like 2026-03-01 12:00"
    try:
        found = dates.readings(text, timezone, good=0.5)  # a single slip is named below
        full = {f: t for f, t in found.items() if t.notna().all()}
        fmt = dates.choose(full or found, text.dropna().iloc[0], how)
        got = dates.parse_times(text, fmt, timezone)
    except PilotError as e:
        raise PilotError(f"{path}: {e}") from e
    for t, x in zip(got, text):
        if t is pd.NaT and not pd.isna(x):
            raise PilotError(f"{path}: cannot read the time {x!r}; {how}")
    return [None if t is pd.NaT else t for t in got]


def read_events(path: str | Path, timezone: str = "UTC", clock: tuple[str, str | None] | None = None) -> tuple[list[dict], bool]:
    """(anomalies with id, start and end; whether the list already names channels). Times without an offset are in ``timezone``.
    ``clock``: (unix format, epoch) of a telemetry whose times are plain counts; the list may then use the same counts."""
    path = Path(path)
    rows = _table(path)
    if not rows or "start" not in rows[0]:
        raise PilotError(f"{path} needs a header line with 'start' (and optionally 'id' and 'end') and one anomaly per line")
    # start and end together, so that one clear date settles how all of them are written
    both = _times([r["start"] for r in rows] + [r.get("end") for r in rows], path, timezone, clock)
    out = []
    for i, (r, start, end) in enumerate(zip(rows, both, both[len(rows):]), 1):
        if start is None:
            raise PilotError(f"{path}, anomaly {i}: a time is empty")
        end = end if end is not None else start + DEFAULT_LENGTH
        if end < start:
            raise PilotError(f"{path}, anomaly {i}: the end is before the start")
        out.append({"id": r.get("id") or str(i), "start": start, "end": end})
    ids = [e["id"] for e in out]
    if twice := sorted({i for i in ids if ids.count(i) > 1}):
        raise PilotError(f"{path}: the id {twice[0]!r} is used twice")
    return out, any(r.get("channels") for r in rows)


# --------------------------------------------------------------------------- #
# Step 1: rank and seal
# --------------------------------------------------------------------------- #


def z_order(store: Store, r: RankResult) -> list[str]:
    """
    The same channels ordered by a plain z-score: the largest distance from the past mean inside the anomaly, in past
    SDs, with the same past as the ranking (known events left out).
    """
    z = {}
    for x in r.ranked:
        _, s = store.load(x.channel, start=r.reference[0], end=r.window[1])
        best = 0.0
        for q in indicators(s) if x.kind == "status" else [s]:
            past = q.loc[:r.window[0] - pd.Timedelta(1)]
            keep = np.ones(len(past), bool)
            for a, b in store.meta["known_events"]:
                keep &= ~((past.index >= utc(a)) & (past.index <= utc(b)))
            past, inside = past[keep], q.loc[r.start:r.end]
            inside = inside if len(inside) else q.loc[r.window[0]:]
            if len(past) and len(inside):
                best = max(best, float((inside - past.mean()).abs().max() / max(past.std(ddof=0), SD_FLOOR)))
        z[x.channel] = best
    return sorted(z, key=lambda c: -z[c])  # equal ones keep the ranking's order


def _seal(record: dict) -> str:
    return _sha256(json.dumps({k: v for k, v in record.items() if k != "seal"}, sort_keys=True,
                              ensure_ascii=False).encode("utf-8"))


def _text(t: pd.Timestamp) -> str:
    return t.isoformat() + "Z"


def _inside(store: Store, events: list[dict], events_file) -> None:
    chunks = [cs for cs in store.meta["chunks"].values() if cs]
    if not chunks:
        raise PilotError("the store is empty")
    first, last = pd.Timestamp(min(cs[0]["first"] for cs in chunks)), store.last_time()
    if out := [e for e in events if e["start"] > last or e["end"] < first]:
        raise PilotError(f"{len(out)} of the {len(events)} anomalies in {events_file} are outside the telemetry, which runs from {first:%Y-%m-%d %H:%M} "
                         f"to {last:%Y-%m-%d %H:%M} UTC: " + ", ".join(f"{e['id']} ({e['start']:%d %B %Y, %H:%M} UTC)" for e in out[:5])
                         + (", ..." if len(out) > 5 else "") + ". Nothing was ranked. Correct their dates, or take them off the list if there are no data for them")


def answer(store: Store, events_file: str | Path, out: str | Path, log=print, zone: str = "UTC",
           clock: tuple[str, str | None] | None = None) -> dict:
    """Rank every anomaly once and write the sealed answers and the empty form; refuses to replace earlier answers."""
    out = Path(out)
    if old := [f for f in (ANSWERS, FORM) if (out / f).exists()]:
        raise PilotError(f"{out / old[0]} exists. A fair test is run once: score it, or use another --out folder "
                         "and say that there was an earlier run")
    events, named = read_events(events_file, zone, clock)
    _inside(store, events, events_file)  # before anything is ranked: a wrong date must not use up the one fair run
    out.mkdir(parents=True, exist_ok=True)  # before the long part, so that a wrong folder is noticed at once
    known = list(store.meta["known_events"])
    answers = []
    try:
        # none of the anomalies may count as normal behaviour for another; for this run only, nothing is saved
        store.meta["known_events"] = known + [[str(e["start"]), str(e["end"])] for e in events]
        for i, e in enumerate(events, 1):
            row = {"id": e["id"], "start": _text(e["start"]), "end": _text(e["end"])}
            try:
                r = rank(store, e["start"], e["end"], compare=False)
                row |= {"ranking": [x.channel for x in r.ranked], "z_score": z_order(store, r),
                        "unusual": sum(x.flagged for x in r.ranked), "not_ranked": sorted(r.skipped)}
            except PilotError as err:
                row["error"] = str(err)
            answers.append(row)
            log(f"{i} of {len(events)}: {e['id']} " + ("could not be ranked: " + row["error"] if "error" in row else "ranked"))
    finally:
        store.meta["known_events"] = known
    record = {"format": FORMAT, "name": store.meta["name"], "made": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "software": describe(), "rule": f"a hit is at least one affected channel in the top {TOP}; one run, default settings",
              "channels_named_in_the_list": named, "channels": sorted(store.channels), "inputs": input_fingerprints(store),
              "answers": answers}
    record["seal"] = _seal(record)
    with open(out / FORM, "w", encoding="utf-8-sig", newline="") as fh:  # the mark lets Excel read other alphabets
        w = csv.writer(fh)
        w.writerow(FORM_HEAD)
        w.writerows([a["id"], a["start"], a["end"], ""] for a in answers)
    with open(out / NAMES, "w", encoding="utf-8-sig", newline="") as fh:  # to copy the names from
        csv.writer(fh).writerows([["channel"], *([c] for c in record["channels"])])
    (out / ANSWERS).write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
    return record


# --------------------------------------------------------------------------- #
# Step 2: score
# --------------------------------------------------------------------------- #


def read_answers(path: str | Path) -> dict:
    try:
        record = json.loads(Path(path).read_text(encoding="utf-8"))
        ok = record["format"] == FORMAT and record["seal"] == _seal(record)
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise PilotError(f"cannot read the answers in {path}: {e}") from e
    if not ok:
        raise PilotError(f"{path} was changed after it was written: its seal does not match")
    return record


def read_form(path: str | Path, record: dict) -> dict[str, list[str]]:
    """The affected channels of each anomaly; an empty list where the team left the cell empty."""
    rows = _table(Path(path))
    if not rows or not {"id", "channels"} <= set(rows[0]):
        raise PilotError(f"{path} needs the columns id and channels")
    ids, names, out, wrong = {a["id"] for a in record["answers"]}, record["channels"], {}, []
    for r in rows:
        if r["id"] not in ids:
            raise PilotError(f"{path}: there is no anomaly {r['id']!r} in the answers")
        if r["id"] in out:
            raise PilotError(f"{path}: anomaly {r['id']!r} is there twice")
        # a channel name may itself hold a comma or a space, so a cell that is one whole name is taken as it is
        parts = [r["channels"]] if r["channels"] in names else [x.strip() for x in r["channels"].replace("\n", ";").split(";")]
        got = [y.strip() for x in parts for y in ([x] if x in names else x.split(",")) if y.strip()]
        for c in got:
            if c not in names:
                near = difflib.get_close_matches(c, names, 1, 0.6)
                wrong.append(f"{c!r} (anomaly {r['id']}{f'; did you mean {near[0]!r}?' if near else ''})")
        out[r["id"]] = list(dict.fromkeys(got))
    if wrong:
        raise PilotError(f"{path} names channels that the store does not have: {'; '.join(wrong[:8])}. Nothing was scored")
    if missing := [a["id"] for a in record["answers"] if a["id"] not in out]:
        raise PilotError(f"{path} has no line for anomaly {', '.join(missing[:8])}. Every anomaly needs its line; leave "
                         "channels empty if they are not known")
    return out


def _verdict(n: int, hits: int, z_hits: int, p: float, ci: list[float] | None) -> list[str]:
    if not n:
        return ["No anomaly has its channels named, so there is nothing to score."]
    out = []
    if n < FEW:
        out.append(f"With {n} anomal{'y' if n == 1 else 'ies'}, this is too small a sample to prove anything, either way.")
    out.append("Better than luck." if p < 0.01 else "Not clearly better than luck.")
    if ci is None:
        out.append(f"ChronoScope and the z-score cannot be told apart on so few anomalies ({hits} hits and {z_hits}).")
    elif ci[0] > 0:
        out.append("ChronoScope found an affected channel more often than the z-score.")
    elif ci[1] < 0:
        out.append("The z-score found an affected channel more often than ChronoScope.")
    else:
        out.append("ChronoScope and the z-score could not be told apart.")
    return out


def score(record: dict, truth: dict[str, list[str]]) -> dict:
    rows, chance = [], []
    for a in record["answers"]:
        real = truth[a["id"]]
        order = a.get("ranking", [])
        row = {"id": a["id"], "start": a["start"], "affected": real, "top": order[:TOP], "z_top": a.get("z_score", [])[:TOP]}
        if not real:
            rows.append(row | {"result": "left out: channels not known"})
            continue
        k = len(set(real) & set(order))
        p = 0.0 if not k else 1.0 if len(order) <= TOP else chance_hit(k, len(order), TOP)
        chance.append(p)
        first = next((i for i, c in enumerate(order, 1) if c in real), None)
        rows.append(row | {"hit": bool(set(real) & set(row["top"])), "z_hit": bool(set(real) & set(row["z_top"])),
                           "first_affected_rank": first, "chance": p,
                           "result": "could not be ranked, counts as a miss" if "error" in a
                           else "no affected channel could be ranked, counts as a miss" if not k else ""})
    done = [r for r in rows if "hit" in r]
    n, hits, z_hits = len(done), sum(r["hit"] for r in done), sum(r["z_hit"] for r in done)
    p = poisson_binomial_tail(chance, hits) if n else 1.0
    ci = paired_bootstrap([r["hit"] for r in done], [r["z_hit"] for r in done]) if n >= FEW else None
    out = {"name": record["name"], "seal": record["seal"], "answers_made": record["made"], "software": record["software"],
           "rule": record["rule"], "anomalies": len(rows), "scored": n, "left_out": len(rows) - n,
           "counted_as_misses": sum(bool(r["result"]) for r in done), "hits": hits, "z_score_hits": z_hits,
           "luck": sum(chance), "p_luck": p, "difference_ci95": ci, "verdict": _verdict(n, hits, z_hits, p, ci)}
    if record["channels_named_in_the_list"]:
        out["verdict"].insert(0, "Not a blind test: the list of anomalies already named channels.")
    return out | {"per_anomaly": rows}


def summary(s: dict) -> list[str]:
    if not s["scored"]:
        return s["verdict"]
    out = [f"An affected channel in the top {TOP}, for {s['scored']} past anomalies of {s['name']}:",
           f"  ChronoScope  {s['hits']} of {s['scored']}",
           f"  z-score      {s['z_score_hits']} of {s['scored']}",
           f"  luck         about {s['luck']:.1f} (chance of {s['hits']} or more by luck: "
           + ("under 0.0001)" if s["p_luck"] < 1e-4 else f"{s['p_luck']:.2g})")]
    if s["counted_as_misses"]:
        out.append(f"{s['counted_as_misses']} could not be ranked, or had no ranked affected channel; they count as misses.")
    if s["left_out"]:
        out.append(f"{s['left_out']} left out, because their channels are not known.")
    return out + s["verdict"]


CSS = ("body{font:16px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;color:#1c2330}"
       "table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #d5dae3;padding:.4rem;text-align:left;"
       "vertical-align:top}.big td{font-size:1.3rem}.soft{color:#56607a}.scroll{overflow-x:auto}")


def page(s: dict) -> str:
    e = html.escape

    def row(cells, tag="td"):
        return "<tr>" + "".join(f"<{tag}>{e(str(c))}</{tag}>" for c in cells) + "</tr>"

    big = "".join(row(c) for c in (("ChronoScope", f"{s['hits']} of {s['scored']}"), ("Plain z-score", f"{s['z_score_hits']} of {s['scored']}"),
                                   ("Luck", f"about {s['luck']:.1f}"))) if s["scored"] else ""
    notes = [x for x in summary(s) if not x.startswith(" ")][1 if s["scored"] else 0:]
    body = "".join(row((r["id"], r["start"], ", ".join(r["affected"]), ", ".join(r["top"]), ", ".join(r["z_top"]),
                        r["result"] or ("hit" if r["hit"] else "miss"))) for r in s["per_anomaly"])
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
            f'initial-scale=1"><title>Test on past anomalies: {e(s["name"])}</title><style>{CSS}</style></head><body>'
            f'<h1>Test on past anomalies: {e(s["name"])}</h1><p>Anomalies with an affected channel among the first {TOP}:</p>'
            f'<table class="big">{big}</table>' + "".join(f"<p>{e(x)}</p>" for x in notes)
            + '<h2>Every anomaly</h2><div class="scroll"><table>'
            + row(("Anomaly", "Start (UTC)", "Affected channels", "ChronoScope's first 3", "z-score's first 3", "Result"), "th")
            + body + f'</table></div><p class="soft">Rule, fixed before scoring: {e(s["rule"])}. Answers made {e(s["answers_made"])} '
            f'with ChronoScope {e(s["software"])}. Seal {e(s["seal"])}. The ranking shows which channels behaved most unusually, '
            "not the cause.</p></body></html>")


def write_score(answers: str | Path, form: str | Path, out: str | Path | None = None) -> tuple[dict, Path]:
    record = read_answers(answers)
    s = score(record, read_form(form, record))
    out = Path(out) if out else Path(answers).parent
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "result.html").write_text(page(s), encoding="utf-8")
    return s, out / "result.html"
