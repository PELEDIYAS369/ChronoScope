"""
``pilot try``: check a mapping file before the first import, and the alert targets before the first anomaly.
Nothing is stored.

- Reads a sample of the source: the newest file; the last 24 hours of a database (``--hours``, ``--until``);
  the last 100 messages of each Kafka partition; what an MQTT broker delivers in 20 s (``--seconds``).
  Kafka is read without a consumer group, and MQTT with a client id of its own and a clean session, so the
  place of ``pilot watch`` does not move and it loses no message.
- Lists the channels in the sample. Names in the mapping file that match none of them are named, with the
  closest name found: otherwise a misspelt channel is simply never imported, and a misspelt limit never
  checked. A sample can miss a channel that was quiet at the time, so these are warnings, not failures.
- Warns about samples in the future (usually a wrong source.timezone) and rows whose time could not be read.
- Checks each alert target's settings (environment variables, address, certificate files) and, with
  ``--send-test``, sends it a test message (notify.test_answer).
"""

from __future__ import annotations

import dataclasses
import difflib
from dataclasses import dataclass, field
from fnmatch import fnmatchcase

import pandas as pd

from src.chronoscope.pilot import notify, sources
from src.chronoscope.pilot.config import PilotConfig, PilotError, utc

FUTURE = pd.Timedelta(minutes=10)  # newer than now by more than this: a time zone or clock problem
WILD = set("*?[")


@dataclass
class Finding:
    level: str  # ok, warn or fail
    what: str
    text: str


@dataclass
class Trial:
    findings: list[Finding] = field(default_factory=list)
    channels: dict[str, dict] = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        return any(f.level == "fail" for f in self.findings)

    def add(self, level: str, what: str, text: str) -> None:
        self.findings.append(Finding(level, what, text))

    def verdict(self) -> str:
        fails = sum(f.level == "fail" for f in self.findings)
        warns = sum(f.level == "warn" for f in self.findings)
        head = f"{_plural(fails, 'problem')} to fix" if fails else "No problems"
        return head + (f"; {_plural(warns, 'warning')} to look at." if warns else ".")

    def as_json(self) -> dict:
        return {"findings": [dataclasses.asdict(f) for f in self.findings], "channels": self.channels}


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _span(a: pd.Timestamp, b: pd.Timestamp) -> str:
    start, end = f"{a:%Y-%m-%d %H:%M}", f"{b:%Y-%m-%d %H:%M}"
    if start == end:
        return f"{start} UTC"
    return f"{start} to {end[11:] if a.date() == b.date() else end} UTC"


def _iso(t: pd.Timestamp) -> str:
    return f"{t:%Y-%m-%dT%H:%M:%S}Z"


def _summarise(batches) -> dict[str, dict]:
    """Samples, first and last time per channel, batch by batch (a day of a database can be large)."""
    out: dict[str, dict] = {}
    for batch in batches:
        for c, s in batch.items():
            if not len(s):
                continue
            first, last = s.index.min(), s.index.max()
            if c in out:
                o = out[c]
                o["samples"], o["first"], o["last"] = o["samples"] + len(s), min(o["first"], first), max(o["last"], last)
            else:
                out[c] = {"samples": len(s), "first": first, "last": last}
    return out


def _skipped(what: str, why: dict[str, int]) -> str:
    return f"{_plural(sum(why.values()), what)} skipped: " + "; ".join(f"{n:,} x {w}" for w, n in why.items())


def _sample(cfg: PilotConfig, hours: float, until, seconds: float, session) -> tuple[str, dict, list[str], str]:
    """
    (what was read, channel summary, warnings, what an empty sample means). ``cfg`` keeps every channel,
    so that the names in the mapping file can be compared with all the names in the data.
    """
    src, kind, notes = cfg.source, cfg.source["type"], []
    if kind in ("csv", "parquet", "excel", "ccsds"):
        from src.chronoscope.pilot.files import read_file, source_files

        paths = source_files(cfg)
        if not paths:
            raise PilotError(f"no files found at {cfg.path(src['path'])}")
        p = max(paths, key=lambda f: f.stat().st_mtime)
        what = p.name if len(paths) == 1 else f"{p.name}, the newest of {len(paths)} files"
        if kind == "ccsds":
            from src.chronoscope.pilot.ccsds import definition, read_packets

            notes += [f"XTCE file: {n}" for n in definition(cfg).notes]
            batch, bad, why = read_packets(p, cfg)
            if bad:
                notes.append(_skipped("packet", why))
        else:
            batch, bad = read_file(p, cfg)
            if bad:
                notes.append(f"{_plural(bad, 'row')} dropped: {'its' if bad == 1 else 'their'} time could not be "
                             "read (set source.time_format?)")
        return what, _summarise([batch]), notes, f"{what} holds no samples"
    if kind in ("kafka", "mqtt"):
        from src.chronoscope.pilot import streams

        topics = ", ".join(map(str, src["topics"]))
        if kind == "kafka":
            got = streams.peek_kafka(cfg, seconds=seconds)
            what = (f"Kafka topic{'s' if len(src['topics']) > 1 else ''} {topics} "
                    f"({_plural(got['partitions'], 'partition')}, {got['kept']:,} messages kept): "
                    f"the last {_plural(got['messages'], 'message')}")
            empty = f"Kafka topic{'s' if len(src['topics']) > 1 else ''} {topics} hold{'' if len(src['topics']) > 1 else 's'} no messages"
            if got["unread"]:
                notes.append(f"{_plural(got['unread'], 'partition')} not read to the end in {seconds:g} s (--seconds)")
        else:
            got = streams.peek_mqtt(cfg, seconds)
            what = f"MQTT broker {src['host']}, topics {topics}: {_plural(got['messages'], 'message')} in {seconds:g} s"
            empty = (f"no message arrived from MQTT broker {src['host']} in {seconds:g} s: is anything publishing "
                     f"on {topics}? (--seconds listens longer)")
        if got["skipped"]:
            notes.append(_skipped("message", got["skipped"]))
        return what, _summarise([got["batch"]]), notes, empty
    stop = utc(until) if until else sources.now()
    start = stop - pd.Timedelta(hours=hours)
    if kind == "satnogs":
        name, batches = "SatNOGS", sources.fetch_satnogs(cfg, start, stop, session)
    elif kind == "postgres":
        from src.chronoscope.pilot import streams

        name = f"PostgreSQL table {src['table']} on {src.get('host', 'localhost')}"
        batches = streams.fetch_postgres(src, start, stop)
    elif kind == "influxdb":
        name = f"{sources.influx_server(src, session) or 'InfluxDB'} at {src['url']}"
        batches = sources.fetch_influxdb(src, start, stop, session, log=notes.append)
    else:
        name = f"Yamcs at {src['url']}, instance {src['instance']}"
        batches = sources.fetch_yamcs(src, start, stop, session)
    empty = (f"{name} has no samples from {_span(start, stop)}: if the data is older, give --until (the time of a "
             "recent sample) or more --hours")
    return f"{name}, {_span(start, stop)}", _summarise(batches), notes, empty


def _source(cfg: PilotConfig, t: Trial, hours: float, until, seconds: float, session) -> None:
    every = dataclasses.replace(cfg, include=["*"], exclude=[])
    try:
        what, found, notes, empty = _sample(every, hours, until, seconds, session)
    except PilotError as e:
        return t.add("fail", "source", str(e))
    except Exception as e:  # noqa: BLE001 - the command reports whatever went wrong, without a traceback
        return t.add("fail", "source", f"{type(e).__name__}: {str(e)[:300]}")
    if not found:
        t.add("warn", "source", empty)
    else:
        n = sum(v["samples"] for v in found.values())
        first, last = min(v["first"] for v in found.values()), max(v["last"] for v in found.values())
        sep = ", " if cfg.source["type"] in ("kafka", "mqtt") else ": "  # a stream's text already has a colon
        extra = {"kafka": " (no consumer group: nothing is committed)",
                 "mqtt": " (own client id, clean session: the session of 'pilot watch' is untouched)"}
        t.add("ok", "source", f"{what}{sep}{_plural(n, 'sample')} of {_plural(len(found), 'channel')}, "
                              f"{_span(first, last)}{extra.get(cfg.source['type'], '')}")
        ahead = last - sources.now()
        if ahead > FUTURE:
            size = f"{ahead / pd.Timedelta(hours=1):.1f} hours" if ahead >= pd.Timedelta(hours=1) else \
                f"{ahead / pd.Timedelta(minutes=1):.0f} minutes"
            t.add("warn", "source", f"the newest sample is {size} in the future: is source.timezone right (or the "
                                    "clock that stamped the data)?")
    for note in notes:
        t.add("warn", "source", note)
    if cfg.source["type"] == "influxdb":
        _measurements(cfg.source, t, session)
    t.channels = {c: {"samples": int(v["samples"]), "first": _iso(v["first"]), "last": _iso(v["last"]),
                      "kept": cfg.wants(c)} for c, v in sorted(found.items())} if found else {}
    if found:
        _names(cfg, set(found), t)


def _measurements(src: dict, t: Trial, session) -> None:
    """source.measurements the database or bucket does not have: the sample would only look empty, or short."""
    where = f"bucket {src['bucket']}" if sources.influx_version(src) == 2 else f"database {src['database']}"
    try:
        there = sources.influx_measurements(src, session)
    except Exception as e:  # noqa: BLE001 - the check is a help; the sample above already said if the source works
        why = str(e) if isinstance(e, PilotError) else f"{type(e).__name__}: {str(e)[:300]}"
        return t.add("warn", "source", f"could not list the measurements to check source.measurements: {why}")
    own = sorted(m for m in there if not m.startswith("_"))
    for m in map(str, src["measurements"]):
        if m in there:
            continue
        close = difflib.get_close_matches(m, own, n=1, cutoff=0.6)
        hint = (f"did you mean {close[0]}?" if close else
                f"it has: {', '.join(own[:10])}{', ...' if len(own) > 10 else ''}" if own else "it has none")
        t.add("fail", "source", f"source.measurements names {m}, which {where} does not have ({hint})")


def _names(cfg: PilotConfig, found: set[str], t: Trial) -> None:
    """Names in the mapping file that match nothing in the sample, and what the mapping file leaves out."""
    kept = sorted(c for c in found if cfg.wants(c))
    if not kept:
        t.add("fail", "channels", f"the mapping file keeps none of the {_plural(len(found), 'channel')} in the "
                                  "sample: check channels.include and channels.exclude")
    elif len(kept) == len(found):
        every = {1: "the one channel", 2: "both channels"}.get(len(found), f"all {len(found):,} channels")
        t.add("ok", "channels", f"the mapping file keeps {every} in the sample")
    else:
        out = sorted(found - set(kept))
        t.add("ok", "channels", f"the mapping file keeps {len(kept):,} of the {_plural(len(found), 'channel')} in "
                                f"the sample (left out: {', '.join(out[:10])}{', ...' if len(out) > 10 else ''})")
    named = [("include", cfg.include), ("exclude", cfg.exclude), ("units", cfg.units), ("limits", cfg.limits),
             ("unchanged", cfg.unchanged), ("operating", cfg.operating),
             ("status", cfg.status), ("numeric", cfg.numeric), ("groups", cfg.groups)]
    for key, names in named:
        names = list(dict.fromkeys(map(str, names)))  # in order, once each
        # a name the same setting already uses is no typo: TEMP_2 next to TEMP_1 is another sensor
        pool = sorted(found - set(names))
        for name in names:
            if set(name) & WILD:
                if not any(fnmatchcase(c, name) for c in found):
                    t.add("warn", "channels", f"channels.{key} pattern {name} matches no channel in the sample")
            elif name not in found:
                close = difflib.get_close_matches(name, pool, n=1, cutoff=0.75)
                t.add("warn", "channels", f"channels.{key} names {name}, which is not in the sample"
                                          + (f" (did you mean {close[0]}?)" if close else ""))


def _targets(cfg: PilotConfig, t: Trial, send_test: bool, session) -> None:
    if send_test and session is None and any(x["type"] != "email" for x in cfg.notify):
        import requests

        session = requests.Session()
    for i, target in enumerate(cfg.notify):
        name, where = target.get("name", target["type"]), f"notify[{i}]"
        try:
            if send_test:
                notify.SENDERS[target["type"]](target, notify.test_answer(cfg.name), session)
                t.add("ok", where, f"{name}: test message sent")
            else:
                notify.ready(target)
                t.add("ok", where, f"{name}: settings look right; no test message sent (add --send-test)")
        except PilotError as e:
            t.add("fail", where, f"{name}: {e}")
        except Exception as e:  # noqa: BLE001 - one target's surprise must not hide the others
            t.add("fail", where, f"{name}: {type(e).__name__}: {str(e)[:300]}")


def run(cfg: PilotConfig, *, hours: float = 24, until=None, seconds: float = 20, send_test: bool = False,
        session=None) -> Trial:
    """Everything ``pilot try`` checks, as findings; the mapping file itself was checked by load_config."""
    if hours <= 0 or seconds < 0:
        raise PilotError("--hours must be more than 0 and --seconds 0 or more")
    t = Trial()
    _source(cfg, t, hours, until, seconds, session)
    _targets(cfg, t, send_test, session)
    return t
