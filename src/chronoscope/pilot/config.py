"""Pilot mapping file (YAML or JSON): where the telemetry is and how to read it. See docs/PILOT_QUICKSTART.md."""

from __future__ import annotations

import codecs
import json
import re
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

import pandas as pd


class PilotError(Exception):
    """A problem the user can fix; the CLI prints it without a traceback."""


_TLS = {"tls", "ca_file", "cert_file", "key_file", "key_password_env"}  # see pilot/tls.py
_STREAM_KEYS = {
    "postgres": {"host", "port", "database", "user", "user_env", "password_env", "table", "time_column", "layout",
                 "columns", "channel_column", "value_column", "filter", "start", "chunk_days"} | _TLS,
    "kafka": {"servers", "topics", "group", "from", "user_env", "password_env", "sasl", "idle_seconds",
              "max_seconds"} | _TLS,
    "mqtt": {"host", "port", "topics", "client_id", "user_env", "password_env", "listen_seconds"} | _TLS,
}
_MESSAGE_KEYS = {"format", "time_key", "time_format", "timezone", "layout", "channel_key", "value_key",
                 "topic_in_name", "xtce", "time", "root", "frame_prefix", "keep_header"}
_STREAM_NEEDED = {"postgres": {"table", "time_column", "start"}, "kafka": {"servers", "topics"},
                  "mqtt": {"host", "topics"}}  # Postgres, Kafka, MQTT: see pilot/streams.py

_FILE = {"path", "layout", "time_column", "time_format", "epoch", "timezone", "channel_column", "value_column",
         "delimiter", "skip_rows", "missing", "decimal", "encoding", "subfolders", "skip_other_files"}
_SOURCE_KEYS = {
    "csv": _FILE,
    "parquet": _FILE,
    "excel": _FILE - {"delimiter", "skip_rows", "encoding"},
    "satnogs": {"frames", "norad", "decoder", "start"},
    "influxdb": {"url", "version", "org", "bucket", "database", "measurements", "channel_tags", "token_env",
                 "user_env", "password_env", "ca_file", "start", "chunk_days"},
    "yamcs": {"url", "instance", "parameters", "token_env", "user_env", "password_env", "ca_file", "start",
              "alarms"},
    "ccsds": {"path", "xtce", "time", "root", "frame_prefix", "keep_header"},
    "postgres": _STREAM_KEYS["postgres"],
    "kafka": _STREAM_KEYS["kafka"] | _MESSAGE_KEYS,
    "mqtt": _STREAM_KEYS["mqtt"] | _MESSAGE_KEYS,
}
_NEEDED = {"csv": {"path", "time_column"}, "parquet": {"path"}, "excel": {"path", "time_column"}, "satnogs": {"decoder"},
           "influxdb": {"url", "measurements", "start"}, "yamcs": {"url", "instance", "parameters", "start"},
           "ccsds": {"path", "xtce", "time"}, **_STREAM_NEEDED}
MAX_OPERATING = 6
MIN_KEEP = pd.Timedelta("90D")  # less history than this would weaken the ranking, and is more likely a slip
_CHANNEL_KEYS = {"include", "exclude", "units", "status", "numeric", "limits", "groups", "unusual", "unchanged", "operating"}
_COMMAND_KEYS = {"path", "time_column", "name_column", "time_format", "timezone", "delimiter"}


_TWO_WAYS = re.compile(r"\s*\d{1,2}([./-])\d{1,2}\1\d{2,4}(?!\d)")  # 03/02/2026: 3 February or 2 March?


def utc(value) -> pd.Timestamp:
    """Any timestamp as naive UTC (naive input is taken as UTC). A date that countries read differently is refused."""
    if isinstance(value, str) and _TWO_WAYS.match(value):
        raise PilotError(f"countries read the time {value!r} differently; write the year first, like 2026-03-01T12:00:00Z")
    try:
        t = pd.Timestamp(value)
    except (ValueError, TypeError) as e:
        raise PilotError(f"cannot read the time {value!r}; write it like 2026-03-01T12:00:00Z") from e
    if t is pd.NaT:
        raise PilotError("a time is empty")
    if not 1700 <= t.year <= 2250:  # further out, adding a few days to it can fail
        raise PilotError(f"the year of {value!r} is not possible here")
    return t.tz_convert("UTC").tz_localize(None) if t.tzinfo else t


def tls_files(d: dict, base: Path, where: str, encrypted: bool) -> None:
    """
    Certificate and key paths (pilot/tls.py) are relative to the mapping file. ``encrypted``: whether the
    other settings ask for TLS at all, since certificate files on a plain connection would be a mistake.
    """
    for k in ("ca_file", "cert_file", "key_file"):
        if d.get(k) is not None:
            p = Path(str(d[k]))
            d[k] = str(p if p.is_absolute() else base / p)
    if "key_file" in d and "cert_file" not in d:
        raise PilotError(f"{where}.key_file needs {where}.cert_file, the client certificate it belongs to")
    if "key_password_env" in d and "cert_file" not in d:
        raise PilotError(f"{where}.key_password_env is set but there is no {where}.cert_file")
    if {"ca_file", "cert_file"} & set(d) and not encrypted:
        fix = ("use an https:// address" if "url" in d else "set tls: starttls or ssl" if d.get("tls") == "none"
               else "set tls: true")
        raise PilotError(f"{where} names certificate files but its connection is not encrypted: {fix}")


NOTE_KEYS = ("name", "cause", "fix")  # optional, for each of known_events


def _only(d: dict, allowed: set, where: str) -> None:
    if not isinstance(d, dict):
        raise PilotError(f"{where} must be a list of 'key: value' settings")
    extra = set(d) - allowed
    if extra:
        raise PilotError(f"unknown setting in {where}: {', '.join(sorted(map(str, extra)))} "
                         f"(allowed: {', '.join(sorted(allowed))})")


@dataclass
class PilotConfig:
    name: str
    source: dict
    base: Path
    include: list[str] = field(default_factory=lambda: ["*"])
    exclude: list[str] = field(default_factory=list)
    units: dict[str, str] = field(default_factory=dict)
    status: list[str] = field(default_factory=list)
    numeric: list[str] = field(default_factory=list)
    limits: dict[str, list] = field(default_factory=dict)
    groups: dict[str, str] = field(default_factory=dict)
    operating: list[str] = field(default_factory=list)  # what the machine was asked to do, e.g. load and speed (ranking.py)
    unchanged: dict[str, str] = field(default_factory=dict)  # the longest time each may keep one value (pilot/unchanged.py)
    unusual: bool = False  # "beyond everything seen before" alerts in live mode (pilot/unusual.py)
    known_events: list[list[str]] = field(default_factory=list)
    event_notes: dict[str, dict[str, str]] = field(default_factory=dict)  # "start|end" -> name, cause, fix (pilot/seen.py)
    commands: dict | None = None
    notify: list[dict] = field(default_factory=list)
    expect_data: str | None = None  # new data should arrive at least this often (notices.py)
    keep_data: str | None = None  # delete samples older than this (Store.prune); None keeps everything

    def wants(self, channel: str) -> bool:
        return (any(fnmatchcase(channel, p) for p in self.include)
                and not any(fnmatchcase(channel, p) for p in self.exclude))

    def path(self, p: str) -> Path:
        """Paths in the file are relative to the file."""
        return Path(p) if Path(p).is_absolute() else self.base / p


def load_config(path: str | Path) -> PilotConfig:
    path = Path(path)
    if not path.exists():
        raise PilotError(f"config file not found: {path}")
    text = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix.lower() == ".json":
            raw = json.loads(text)
        else:
            from ruamel.yaml import YAML
            raw = YAML(typ="safe").load(text)
    except Exception as e:
        raise PilotError(f"{path} is not valid: {e}") from e
    _only(raw, {"name", "source", "channels", "known_events", "commands", "notify", "keep_data", "expect_data"}, str(path))
    from src.chronoscope.pilot.notify import check_config as check_notify

    notify = check_notify(raw.get("notify"))
    src = raw.get("source") or {}
    kind = src.get("type") if isinstance(src, dict) else None
    if kind not in _SOURCE_KEYS:
        raise PilotError(f"source.type must be one of {', '.join(_SOURCE_KEYS)}")
    _only(src, _SOURCE_KEYS[kind] | {"type"}, "source")
    missing = _NEEDED[kind] - set(src)
    if missing:
        raise PilotError(f"source needs: {', '.join(sorted(missing))}")
    if src.get("alarms", "WATCH") not in ("WATCH", "WARNING", "DISTRESS", "CRITICAL", "SEVERE"):
        raise PilotError("source.alarms must be WATCH, WARNING, DISTRESS, CRITICAL or SEVERE")
    if kind in ("csv", "parquet", "excel"):
        layout = src.setdefault("layout", "wide")
        if layout not in ("wide", "long"):
            raise PilotError("source.layout must be wide or long")
        if layout == "long" and not {"channel_column", "value_column"} <= set(src):
            raise PilotError("a long layout needs source.channel_column and source.value_column")
        for key in ("subfolders", "skip_other_files"):
            if not isinstance(src.get(key, False), bool):
                raise PilotError(f"source.{key} must be true or false")
        fmt = src.get("time_format")
        if isinstance(fmt, list) and (not fmt or not all(isinstance(f, str) and not f.startswith("unix_") for f in fmt)):
            raise PilotError('source.time_format as a list can hold patterns such as "%d.%m.%Y %H:%M:%S" and "iso" (for 2026-03-01T12:00:00Z), not unix times')
        if src.get("epoch") is not None:
            if not str(fmt).startswith("unix_"):
                raise PilotError("source.epoch is the moment a counting clock was zero, so it needs source.time_format: unix_s, unix_ms, unix_us or unix_ns")
            src["epoch"] = str(utc(str(src["epoch"])))
        if src.get("decimal", ".") not in (".", ","):
            raise PilotError('source.decimal must be "." or ","')
        try:
            plain = "a,;\n".encode(codecs.lookup(str(src.get("encoding", "utf-8"))).name) == b"a,;\n"
        except (LookupError, UnicodeError):
            plain = False
        if not plain:  # lines are found in the bytes, so UTF-16 cannot be read
            raise PilotError("source.encoding must be utf-8 or a one-byte encoding such as cp1252")
    if kind == "ccsds":
        from src.chronoscope.pilot.ccsds import check_config

        check_config(src)
    if kind in _STREAM_NEEDED:
        from src.chronoscope.pilot.streams import check_config as check_stream

        check_stream(src)
    base = path.resolve().parent
    tls_files(src, base, "source", bool(src.get("tls")) if kind in _STREAM_NEEDED
              else str(src.get("url", "")).lower().startswith("https://"))
    for i, t in enumerate(notify):
        tls_files(t, base, f"notify[{i}]", t.get("tls", "starttls") != "none" if t["type"] == "email"
                  else "url" not in t or str(t["url"]).lower().startswith("https://"))
    ch = raw.get("channels") or {}
    _only(ch, _CHANNEL_KEYS, "channels")
    for key in ("include", "exclude", "operating", "status", "numeric"):
        if isinstance(ch.get(key), str):  # one name written without brackets
            ch[key] = [ch[key]]
        if ch.get(key) is not None and not isinstance(ch[key], list):
            raise PilotError(f"channels.{key} must be a list of channel names")
    if isinstance(src.get("channel_tags"), str):
        src["channel_tags"] = [src["channel_tags"]]
    for c, lim in (ch.get("limits") or {}).items():
        if not isinstance(lim, list) or len(lim) != 2:
            raise PilotError(f"channels.limits.{c} must be [low, high]")
        for x in lim:
            if x is not None and (isinstance(x, bool) or not isinstance(x, (int, float))):
                raise PilotError(f"channels.limits.{c} must hold numbers or null, not {x!r}")
    if not isinstance(ch.get("unchanged") or {}, dict):
        raise PilotError("channels.unchanged must be channel names with a time each, such as {batt_temp: 2h}")
    for c, longest in (ch.get("unchanged") or {}).items():
        try:
            ok = isinstance(longest, str) and pd.Timedelta(longest) >= pd.Timedelta("1s")  # "5" would be 5 ns
        except ValueError:
            ok = False
        if not ok:
            raise PilotError(f"channels.unchanged.{c} must be a time with its unit, such as 30min, 2h or 1D, not {longest!r}")
    if len(ch.get("operating") or []) > MAX_OPERATING:
        raise PilotError(f"channels.operating can name at most {MAX_OPERATING} channels: the few that say what the machine was asked to do")
    if not isinstance(ch.get("unusual", False), bool):
        raise PilotError("channels.unusual must be true or false")
    cmd = raw.get("commands")
    if cmd is not None:
        _only(cmd, _COMMAND_KEYS, "commands")
        if not {"path", "time_column", "name_column"} <= set(cmd):
            raise PilotError("commands needs path, time_column and name_column")
    for e in raw.get("known_events") or []:
        if not isinstance(e, dict) or not {"start", "end"} <= set(e):
            raise PilotError("each of known_events needs a start and an end")
    keep = raw.get("keep_data")
    if keep is not None:
        try:
            ok = isinstance(keep, str) and pd.Timedelta(keep) >= MIN_KEEP
        except ValueError:
            ok = False
        if not ok:
            raise PilotError(f"keep_data must be a time in days of at least {MIN_KEEP.days}D, such as 800D, not {keep!r}")
    expect = raw.get("expect_data")
    if expect is not None:
        try:
            ok = isinstance(expect, str) and pd.Timedelta(expect) >= pd.Timedelta("1min")
        except ValueError:
            ok = False
        if not ok:
            raise PilotError(f"expect_data must be a time with its unit, at least 1min, such as 3h or 2D, not {expect!r}")
        if not any("problems" in t.get("send", ()) for t in notify):
            raise PilotError("expect_data says when to send a message, so one of notify needs send: [answers, problems]")
    known, notes = [], {}
    for e in raw.get("known_events") or []:
        known.append([str(utc(e["start"])), str(utc(e["end"]))])
        said = {k: " ".join(str(e[k]).split()) for k in NOTE_KEYS if e.get(k) is not None}
        if said:
            notes["|".join(known[-1])] = said
    return PilotConfig(name=str(raw.get("name") or path.stem), source=dict(src), base=base,
                       known_events=known, event_notes=notes, commands=cmd, notify=notify, keep_data=keep, expect_data=expect,
                       **{k: v for k, v in ch.items() if v is not None})
