# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
Record NASA's public ISS telemetry feed (ISS Live), and get recorded spans back as one file (DEC-037).

  check    is the feed sending? Subscribe a few channels the way Lightstreamer's own ISS Live demo does
           and print what arrives (``--variants`` also tries the recorder's ways of subscribing)
  record   connect to the feed and write every update to a CSV file until a stop time, then gzip it
           (in CI, ``--hand-over`` starts the workflow's next run at the end of the slot while the feed sends)
  finish   gzip a recording that was cut off before ``record`` could (run after it in CI, always)
  tag      print the monthly release tag for a recorded file
  get      download the recorded files that overlap a time span from the repository's monthly
           iss-live-recordings-YYYY-MM releases, and merge them into one file (each update once). The month
           being recorded is a draft release: reading it needs GH_TOKEN or GITHUB_TOKEN with push access
  merge    the same for files already on disk
  archive  download an older recording of the feed made by others (2025-08-06 to 2025-08-17, one value a
           minute on 165 columns) and write it as one long CSV that the pilot kit reads (iss_archive.yaml)
  busy     in CI: is an earlier run of the workflow still recording well past now? (the workflow is triggered
           every hour because GitHub drops some scheduled runs; a run that finds one busy exits at once)

    python scripts/iss_feed.py record --out /tmp/iss --minutes 10
    python scripts/iss_feed.py record --out /tmp/iss                  # to the end of this 3-hour slot + 30 min
    python scripts/iss_feed.py get --start 2026-12-20 --end 2026-12-21 --out iss_2026-12-20.csv.gz
    python scripts/iss_feed.py merge a.csv.gz b.csv.gz --out merged.csv.gz
    python scripts/iss_feed.py archive --out examples/pilot/iss_archive/2025-08.csv.gz

``record`` needs lightstreamer-client-lib (Apache-2.0) and nothing else; ``get`` and ``merge`` need pandas
(ChronoScope's own install). The columns are described in docs/ISS_LIVE_DATA.md.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.chronoscope.ingestion import iss_live  # noqa: E402

WORK_NAME = "recording.csv"
SILENT_SECONDS = 60          # a spell this long without any update is listed in the summary
POLL_SECONDS = 1.0           # how often the main thread writes out what arrived
SETTLE_SECONDS = 2.0         # wait after disconnecting, for updates already on their way
EXTRA_FIELDS = ("Status.Indicator", "Status.Color", "CalibratedData")
DEFAULT_REPO = "PELEDIYAS369/chronoscope"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def notice(title: str, message: str, level: str = "notice") -> None:
    """A GitHub annotation in CI (readable on the check run without signing in), a plain line elsewhere."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        title = title.replace("%", "%25").replace(",", "%2C").replace(":", "%3A")
        message = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{level} title={title}::{message}", flush=True)
    else:
        print(f"[{level}] {title}: {message}", flush=True)


def github_output(**values: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            for k, v in values.items():
                f.write(f"{k}={v}\n")


# -- record -------------------------------------------------------------------------------------------- #

def load_channels() -> tuple[list[dict[str, str]], str]:
    """The demo's current channel list, or the copy saved in the repository if it cannot be read."""
    try:
        with urllib.request.urlopen(iss_live.CHANNEL_LIST_URL, timeout=30) as r:
            rows = iss_live.parse_channel_list(r.read())
        if len(rows) >= 100:
            return rows, iss_live.CHANNEL_LIST_URL
        notice("ISS channel list", f"only {len(rows)} channels in {iss_live.CHANNEL_LIST_URL}; using the saved list",
               "warning")
    except (OSError, ValueError, SyntaxError) as e:
        notice("ISS channel list", f"cannot read {iss_live.CHANNEL_LIST_URL} ({e}); using the saved list", "warning")
    return iss_live.read_channels(), f"saved list ({iss_live.FALLBACK_CHANNELS.name})"


class Recorder:
    """Takes updates on the client's thread; the main thread writes them out once a second."""

    def __init__(self, path: Path, all_fields: bool = False) -> None:
        self.path, self.all_fields = path, all_fields
        self._f = open(path, "w", newline="", encoding="utf-8")
        self._w = csv.writer(self._f, lineterminator="\n")
        self._w.writerow(list(iss_live.COLUMNS) + (["indicator", "color", "calibrated"] if all_fields else []))
        self._lock = threading.Lock()
        self._pending: list[list[str]] = []
        self.rows = self.snapshot_rows = self.lost_updates = 0
        self.per_channel: Counter[str] = Counter()
        self.first_received: datetime | None = None
        self.last_received: datetime | None = None
        self.batch_first: datetime | None = None   # first update of the latest flush
        self.aos_changes: list[tuple[datetime, str]] = []
        self.events: list[list[str]] = []
        self._printed = 0
        self.connected_at: datetime | None = None
        self.subscription_error: tuple[int, str] | None = None
        self.max_frequency: str | None = None

    # called on the client's thread
    def on_update(self, update) -> None:
        received = now_utc()
        name = update.getItemName()
        values = {f: update.getValue(f) for f in iss_live.FIELDS}
        row = iss_live.update_row(name, values, received, bool(update.isSnapshot()))
        if self.all_fields:
            row += ["" if values.get(f) is None else str(values[f]) for f in EXTRA_FIELDS]
        with self._lock:
            self._pending.append(row)
            if name == iss_live.TIME_CHANNEL:
                self.aos_changes.append((received, str(values.get("Status.Class"))))

    def event(self, kind: str, detail: object = "") -> None:
        with self._lock:
            self.events.append([iss_live.iso(now_utc()), kind, str(detail)])

    def new_events(self) -> list[list[str]]:
        """Events since the last call, to print as the run goes."""
        with self._lock:
            out, self._printed = self.events[self._printed:], len(self.events)
        return out

    def lost(self, name: str, count: int) -> None:
        with self._lock:
            self.lost_updates += int(count)
            self.events.append([iss_live.iso(now_utc()), "lost_updates", f"{name} {count}"])

    # main thread
    def flush(self) -> int:
        with self._lock:
            rows, self._pending = self._pending, []
        if not rows:
            return 0
        self._w.writerows(rows)
        self._f.flush()
        for r in rows:
            self.per_channel[r[1]] += 1
            if r[iss_live.SNAPSHOT] == "1":
                self.snapshot_rows += 1
        self.rows += len(rows)
        self.batch_first = _parse(rows[0][iss_live.RECEIVED])
        self.first_received = self.first_received or self.batch_first
        self.last_received = _parse(rows[-1][iss_live.RECEIVED])
        return len(rows)

    def close(self) -> None:
        self.flush()
        self._f.close()


def _listeners(rec: Recorder):
    from lightstreamer.client import ClientListener, SubscriptionListener

    class Client(ClientListener):
        def onStatusChange(self, status):
            if str(status).startswith("CONNECTED:") and rec.connected_at is None:
                rec.connected_at = now_utc()
            rec.event("client_status", status)

        def onServerError(self, code, message):
            rec.event("server_error", f"{code} {message}")

    class Sub(SubscriptionListener):
        def onSubscription(self):
            rec.event("subscribed")

        def onSubscriptionError(self, code, message):
            rec.subscription_error = (code, message)
            rec.event("subscription_error", f"{code} {message}")

        def onUnsubscription(self):
            rec.event("unsubscribed")

        def onItemUpdate(self, update):
            rec.on_update(update)

        def onItemLostUpdates(self, itemName, itemPos, lostUpdates):
            rec.lost(itemName, lostUpdates)

        def onRealMaxFrequency(self, frequency):
            rec.max_frequency = str(frequency)
            rec.event("real_max_frequency", frequency)

    return Client(), Sub()


def _finish(out: Path, start: datetime | None = None, end: datetime | None = None) -> Path | None:
    """gzip ``recording.csv`` under its run's name; None if there is nothing to keep."""
    work = out / WORK_NAME
    if not work.exists():
        return None
    with open(work, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    if len(rows) < 2:
        work.unlink()
        return None
    if start is None or end is None:  # cut off: name it by the first and last update received
        times = [_parse(r[iss_live.RECEIVED]) for r in rows[1:] if len(r) > iss_live.RECEIVED and r[iss_live.RECEIVED]]
        start, end = min(times), max(times)
    gz = out / iss_live.file_name(start, end)
    iss_live.gzip_file(work, gz)
    work.unlink()
    return gz


def dispatch_next(repo: str, workflow: str, ref: str, token: str | None, after_run: str = "") -> str | None:
    """
    Start the next run of the recording workflow. GitHub creates a run for a workflow_dispatch event even when the
    workflow's own token sends it (unlike most events). Returns None, or why the run could not be started.
    """
    if not token:
        return "no GITHUB_TOKEN"
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches",
        data=json.dumps({"ref": ref, "inputs": {"minutes": "0", "after_run": after_run}}).encode(),
        method="POST",
        headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60):
            return None
    except Exception as e:  # noqa: BLE001 - this run records on; the hourly schedule is the fallback
        return str(e)


def _hand_over(rec: Recorder, now: datetime, args) -> str:
    """At the end of its slot, a run that still gets live updates starts the next run itself (DEC-037)."""
    if not iss_live.feed_alive(rec.rows - rec.snapshot_rows, rec.last_received, now):
        result = "next run not started: no live update in the last hour (the hourly schedule tries again)"
    else:
        error = dispatch_next(args.repo, args.workflow, os.environ.get("GITHUB_REF_NAME") or "main",
                              os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"),
                              os.environ.get("GITHUB_RUN_ID", ""))
        result = "started the next run" if error is None else f"could not start the next run: {error}"
    rec.event("hand_over", result)
    return result


def cmd_record(args) -> int:
    from lightstreamer.client import LightstreamerClient, Subscription

    if args.log_level:   # the client library's own log, for a connection that does not come up
        import logging

        from lightstreamer.client import ConsoleLoggerProvider, ConsoleLogLevel
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", stream=sys.stdout)
        LightstreamerClient.setLoggerProvider(ConsoleLoggerProvider(getattr(ConsoleLogLevel, args.log_level)))

    start = now_utc()
    stop = (start + timedelta(minutes=args.minutes) if args.minutes > 0
            else iss_live.slot_end(start, args.slot_hours, args.overlap_minutes, args.offset_minutes))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    channels, list_source = load_channels()
    names = [c["channel"] for c in channels]
    if iss_live.TIME_CHANNEL not in names:
        names.append(iss_live.TIME_CHANNEL)
    iss_live.write_channels(channels, out / "channels.csv")
    print(f"recording {len(names)} channels from {iss_live.SERVER} ({iss_live.ADAPTER_SET}) "
          f"until {iss_live.iso(stop)}; channel list: {list_source}", flush=True)

    rec = Recorder(out / WORK_NAME, args.all_fields)
    stopping = threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stopping.set())

    client = LightstreamerClient(iss_live.SERVER, iss_live.ADAPTER_SET)
    client.connectionOptions.setSlowingEnabled(False)
    client_listener, sub_listener = _listeners(rec)
    client.addListener(client_listener)

    def subscription(unfiltered: bool):
        sub = Subscription("MERGE", names, list(iss_live.FIELDS))
        sub.setRequestedSnapshot("yes")
        if unfiltered:   # every update, none merged away
            sub.setRequestedMaxFrequency("unfiltered")
        else:            # the server may refuse that: then queue bursts instead of merging them
            sub.setRequestedBufferSize("unlimited")
        sub.addListener(sub_listener)
        return sub

    mode = "unfiltered"
    sub = subscription(True)
    client.subscribe(sub)
    client.connect()

    gaps: list[list[str]] = []   # [from, to, seconds]: spells without any update
    silent_since: datetime | None = None
    failed = None
    silent = False
    # the end of the slot (the stop less the overlap): the next run, started now, records the slot after
    hand_over_at = stop - timedelta(minutes=args.overlap_minutes) if args.hand_over and args.minutes <= 0 else None
    hand_over: str | None = None

    def gap(a: datetime, b: datetime, note: str = "") -> None:
        gaps.append([iss_live.iso(a), iss_live.iso(b), f"{(b - a).total_seconds():.0f}" + (f" {note}" if note else "")])

    while not stopping.is_set() and now_utc() < stop:
        time.sleep(POLL_SECONDS)
        n = rec.flush()
        now = now_utc()
        for e in rec.new_events():
            print(" ".join(e), flush=True)
        if n and silent_since is not None:
            gap(silent_since, rec.batch_first)
            silent_since = None
        if rec.subscription_error:
            if mode == "unfiltered":
                rec.event("fallback", "unfiltered dispatching refused; MERGE with an unlimited buffer")
                rec.subscription_error = None
                client.unsubscribe(sub)
                mode, sub = "buffered", subscription(False)
                client.subscribe(sub)
            else:
                failed = f"subscription refused: {rec.subscription_error}"
                break
        if rec.rows == 0:
            if rec.connected_at is None and now - start > timedelta(minutes=args.connect_minutes):
                failed = f"could not connect to {iss_live.SERVER} within {args.connect_minutes:g} minutes"
                break
            if rec.connected_at is not None and now - rec.connected_at > timedelta(minutes=args.silent_minutes):
                silent = True   # not even the last known values: the feed itself is off, so try again next run
                break
            continue
        if silent_since is None and (now - rec.last_received).total_seconds() >= SILENT_SECONDS:
            silent_since = rec.last_received
        if hand_over_at is not None and hand_over is None and now >= hand_over_at:
            hand_over = _hand_over(rec, now, args)

    try:
        client.unsubscribe(sub)
        client.disconnect()
    except Exception as e:  # the library's own state errors must not lose the recording
        rec.event("disconnect_error", e)
    time.sleep(SETTLE_SECONDS)
    rec.close()
    end = now_utc()
    for e in rec.new_events():
        print(" ".join(e), flush=True)
    if silent_since is not None:
        gap(silent_since, end, "(still silent at stop)")

    gz = _finish(out, start, end)
    aos = iss_live.aos_share(rec.aos_changes, start, end)
    summary = {
        "file": gz.name if gz else None,
        "started_utc": iss_live.iso(start), "ended_utc": iss_live.iso(end), "planned_stop_utc": iss_live.iso(stop),
        "server": iss_live.SERVER, "adapter_set": iss_live.ADAPTER_SET, "fields": list(iss_live.FIELDS),
        "dispatching": mode, "real_max_frequency": rec.max_frequency,
        "channel_list": list_source, "channels_subscribed": len(names),
        "channels_with_updates": len(rec.per_channel), "channels_without_updates":
            sorted(set(names) - set(rec.per_channel)),
        "rows": rec.rows, "snapshot_rows": rec.snapshot_rows, "lost_updates": rec.lost_updates,
        "first_received_utc": iss_live.iso(rec.first_received) if rec.first_received else None,
        "last_received_utc": iss_live.iso(rec.last_received) if rec.last_received else None,
        "signal_acquired_share": aos, "silent_spells": gaps,
        "bytes": gz.stat().st_size if gz else 0,
        "rows_per_channel": dict(sorted(rec.per_channel.items())),
        "events": rec.events,
        "feed_silent": silent,
        "hand_over": hand_over,
        "failed": failed,
    }
    summary_path = out / iss_live.file_name(start, end).replace(".csv.gz", ".json")
    summary_path.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    github_output(file=gz.name if gz else "", summary=summary_path.name, tag=iss_live.release_tag(start))

    hours = (end - start).total_seconds() / 3600
    live = rec.rows - rec.snapshot_rows
    notice("ISS live feed recorded",
           f"{rec.rows:,} rows ({live:,} live updates, {live / max(hours * 3600, 1):.1f} a second) on "
           f"{len(rec.per_channel)} of {len(names)} channels in {hours:.2f} h; signal acquired "
           f"{'unknown' if aos is None else f'{aos:.0%}'} of the time; {len(gaps)} silent spells over "
           f"{SILENT_SECONDS} s; dispatching {mode}; {rec.lost_updates} updates lost by the server; "
           f"file {summary['file']} ({summary['bytes'] / 1e6:.2f} MB)")
    if hand_over and hand_over.startswith("could not"):
        notice("ISS live feed", f"{hand_over}; the hourly schedule is the fallback", "warning")
    if failed:
        notice("ISS live feed failed", failed, "error")
        return 1
    if silent:
        notice("ISS live feed silent", f"connected and subscribed, but the server sent nothing (not even the last "
                                       f"known values) in {args.silent_minutes:g} minutes; stopped until the next run",
               "warning")
    return 0


# The demo's default channels: the clock/signal item, airlock and node pressures, a solar joint, a cooling loop
DEMO_CHANNELS = ("TIME_000001", "AIRLOCK000049", "NODE3000005", "NODE3000008", "NODE3000009", "S0000005",
                 "AIRLOCK000005", "P1000003")


def cmd_check(args) -> int:
    from lightstreamer.client import ClientListener, LightstreamerClient, Subscription, SubscriptionListener

    counts: Counter[str] = Counter()
    first: dict[str, str] = {}
    lock = threading.Lock()
    closing = threading.Event()

    def say(text: str) -> None:
        """Print from the client's threads, until the end: a print during shutdown can abort Python."""
        if not closing.is_set():
            print(text, flush=True)

    class Listen(SubscriptionListener):
        def __init__(self, tag):
            self.tag = tag

        def onSubscription(self):
            say(f"  {self.tag}: subscribed")

        def onSubscriptionError(self, code, message):
            say(f"  {self.tag}: subscription refused: {code} {message}")

        def onItemUpdate(self, update):
            with lock:
                counts[self.tag] += 1
                if self.tag not in first:
                    vals = ", ".join(f"{f}={update.getValue(f)!r}" for f in iss_live.FIELDS)
                    first[self.tag] = f"{update.getItemName()} snapshot={update.isSnapshot()} {vals}"

    class Status(ClientListener):
        def onStatusChange(self, status):
            say(f"client: {status}")

        def onServerError(self, code, message):
            say(f"client: server error {code} {message}")

    def sub(items, fields, tag, freq=None):
        s = Subscription("MERGE", list(items), list(fields))
        s.setRequestedSnapshot("yes")
        if freq:
            s.setRequestedMaxFrequency(freq)
        s.addListener(Listen(tag))
        return s

    variants = [("demo", [sub([c], iss_live.FIELDS, "demo", "unlimited") for c in DEMO_CHANNELS])]
    if args.variants:
        names = [c["channel"] for c in load_channels()[0]]
        variants += [
            ("time-4-fields", [sub(["TIME_000001"], ["TimeStamp", "Value", "Status.Class", "Status.Indicator"],
                                   "time-4-fields")]),
            ("all-2-fields", [sub(names, ["TimeStamp", "Value"], "all-2-fields")]),
            ("all-unlimited", [sub(names, iss_live.FIELDS, "all-unlimited", "unlimited")]),
            ("all-unfiltered", [sub(names, iss_live.FIELDS, "all-unfiltered", "unfiltered")]),
        ]
    client = LightstreamerClient(iss_live.SERVER, iss_live.ADAPTER_SET)
    client.connectionOptions.setSlowingEnabled(False)
    client.addListener(Status())
    client.connect()
    for tag, subs in variants:
        print(f"{tag}: {len(subs)} subscription(s), waiting {args.seconds:.0f} s", flush=True)
        for s in subs:
            client.subscribe(s)
        time.sleep(args.seconds)
        for s in subs:
            client.unsubscribe(s)
        time.sleep(1)
        with lock:
            notice(f"ISS feed check {tag}", f"{counts[tag]} updates in {args.seconds:.0f} s; first: "
                                            f"{first.get(tag, 'none')}")
    closing.set()
    client.disconnect()
    time.sleep(SETTLE_SECONDS)   # let the client's threads wind down before the interpreter does
    return 0 if counts["demo"] else 1


def cmd_finish(args) -> int:
    out = Path(args.out)
    gz = _finish(out)
    if gz:
        notice("ISS live feed", f"recording was cut off; kept what was written as {gz.name}", "warning")
        github_output(file=gz.name, tag=iss_live.release_tag(iss_live.file_span(gz.name)[0]))
    return 0


def cmd_tag(args) -> int:
    span = iss_live.file_span(args.file)
    if not span:
        print(f"not a recorded file name: {args.file}", file=sys.stderr)
        return 1
    print(iss_live.release_tag(span[0]))
    return 0


# -- get / merge ------------------------------------------------------------------------------------------ #

def _when(text: str) -> datetime:
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _api(url: str, token: str | None):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _download(asset: dict, dest: Path, token: str | None) -> None:
    """Public assets from their download link; a draft's through the API with the token (sent to GitHub only)."""
    url = asset["browser_download_url"]
    if asset.get("_draft"):
        req = urllib.request.Request(asset["url"], headers={"Accept": "application/octet-stream",
                                                            "Authorization": f"Bearer {token}"})
        try:
            urllib.request.build_opener(_NoRedirect).open(req, timeout=60)
            raise OSError(f"no redirect for {asset['name']}")
        except urllib.error.HTTPError as e:
            if e.code not in (301, 302, 307, 308):
                raise
            url = e.headers["Location"]
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=300) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    os.replace(tmp, dest)


def _write(df, out: str) -> None:
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)  # gzip when the name ends in .gz
    if len(df):
        print(f"{out}: {len(df):,} rows, {df['channel'].nunique()} channels, "
              f"{df['time_utc'].iloc[0]} to {df['time_utc'].iloc[-1]}")
    else:
        print(f"{out}: no rows")


def cmd_get(args) -> int:
    start, end = _when(args.start), _when(args.end)
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        print("no GH_TOKEN or GITHUB_TOKEN: reading only the months already published (the month being "
              "recorded is a draft)", file=sys.stderr)
    cache = Path(args.cache)
    cache.mkdir(parents=True, exist_ok=True)
    wanted = {}
    page = 1
    while True:
        rels = _api(f"https://api.github.com/repos/{args.repo}/releases?per_page=100&page={page}", token)
        for rel in rels:
            if not iss_live.TAG_RE.match(rel["tag_name"]):   # not the pull requests' test release
                continue
            for a in rel["assets"]:
                span = iss_live.file_span(a["name"])
                if span and a["name"].endswith(".csv.gz") and span[0] < end and span[1] > start:
                    wanted.setdefault(a["name"], {**a, "_draft": rel["draft"]})
        if len(rels) < 100:
            break
        page += 1
    if not wanted:
        print(f"no recorded file overlaps {iss_live.iso(start)} to {iss_live.iso(end)} in {args.repo}")
        return 1
    paths = []
    for a in sorted(wanted.values(), key=lambda a: a["name"]):
        dest = cache / a["name"]
        if not (dest.exists() and dest.stat().st_size == a["size"]):
            print(f"downloading {a['name']} ({a['size'] / 1e6:.1f} MB)", flush=True)
            _download(a, dest, token)
        paths.append(dest)
    _write(iss_live.merge(paths, start, end), args.out)
    return 0


def cmd_busy(args) -> int:
    """
    Print whether an earlier run of the recording workflow will still be recording ``--margin`` minutes from now.

    The workflow is triggered every hour, because GitHub drops some scheduled runs, but one recorder at a time is
    enough: a run stops 30 minutes after the next three-hour mark (``slot_end``), so a run that finds an earlier
    one stopping later than ``--margin`` minutes from now exits, and the next trigger after that takes over with
    an overlap. Pull request runs are ignored. If GitHub cannot be asked, the answer is "not busy": two
    recordings are better than none.
    """
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    me = int(os.environ.get("GITHUB_RUN_ID") or 0)
    now = now_utc()
    try:
        runs = _api(f"https://api.github.com/repos/{args.repo}/actions/workflows/{args.workflow}/runs"
                    "?status=in_progress&per_page=100", token)["workflow_runs"]
    except Exception as e:  # noqa: BLE001 - any failure means "record anyway"
        notice("ISS live feed", f"could not list the running recordings ({e}); recording anyway", "warning")
        github_output(busy="false")
        return 0
    mine = next((r for r in runs if r["id"] == me), None)
    my_start = _when(mine["run_started_at"]) if mine else now
    for r in runs:
        if r["id"] == me or r["event"] == "pull_request" or not r.get("run_started_at"):
            continue
        start = _when(r["run_started_at"])
        if (start, r["id"]) > (my_start, me):
            continue   # a run that started after this one leaves the recording to it
        stop = iss_live.slot_end(start)
        if stop > now + timedelta(minutes=args.margin):
            print(f"run {r['id']} (started {iss_live.iso(start)}) records until {iss_live.iso(stop)}: "
                  "nothing to do")
            github_output(busy="true")
            return 0
    github_output(busy="false")
    return 0


def _fetch_text(url: str) -> str:
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read().decode("utf-8")


def cmd_archive(args) -> int:
    """The older recording by others (``iss_live.ARCHIVE_REPO``), as one long CSV: time_utc, channel, value."""
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    opener = gzip.open if out.name.endswith(".gz") else open
    total = 0
    with opener(tmp, "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(iss_live.ARCHIVE_COLUMNS)
        for name in iss_live.ARCHIVE_FILES:
            rows = list(iss_live.archive_rows(name, _fetch_text(
                f"https://raw.githubusercontent.com/{iss_live.ARCHIVE_REPO}/{args.commit}/{name}")))
            w.writerows(rows)
            total += len(rows)
            print(f"{name}: {len(rows):,} values", flush=True)
    os.replace(tmp, out)
    print(f"{out}: {total:,} values from {len(iss_live.ARCHIVE_FILES)} files of "
          f"github.com/{iss_live.ARCHIVE_REPO} at {args.commit[:7]}")
    return 0


def cmd_merge(args) -> int:
    _write(iss_live.merge(args.files, _when(args.start) if args.start else None,
                          _when(args.end) if args.end else None), args.out)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="is the feed sending?")
    c.add_argument("--seconds", type=float, default=30.0, help="how long to wait for each way of subscribing")
    c.add_argument("--variants", action="store_true", help="also try the recorder's ways of subscribing")
    r = sub.add_parser("record", help="record the live feed")
    r.add_argument("--out", required=True, help="folder for the recorded file, its summary and the channel list")
    r.add_argument("--minutes", type=float, default=0, help="record this long (0: to the end of the slot)")
    r.add_argument("--slot-hours", type=float, default=3.0)
    r.add_argument("--overlap-minutes", type=float, default=30.0)
    r.add_argument("--offset-minutes", type=int, default=41, help="minutes past 00:00 UTC of the first slot")
    r.add_argument("--connect-minutes", type=float, default=5.0, help="fail if not connected by then")
    r.add_argument("--silent-minutes", type=float, default=20.0,
                   help="stop (without failing) if the feed has sent nothing at all by then")
    r.add_argument("--all-fields", action="store_true", help="also keep Status.Indicator, Status.Color, "
                                                              "CalibratedData")
    r.add_argument("--log-level", choices=["DEBUG", "INFO", "WARN"], help="print the client library's log")
    r.add_argument("--hand-over", action="store_true",
                   help="in CI: at the end of the slot, start the workflow's next run if the feed is still sending")
    r.add_argument("--repo", default=os.environ.get("GH_REPO") or DEFAULT_REPO, help="for --hand-over")
    r.add_argument("--workflow", default="iss-live.yml", help="for --hand-over")
    f = sub.add_parser("finish", help="gzip a recording that was cut off")
    f.add_argument("out")
    t = sub.add_parser("tag", help="monthly release tag of a recorded file")
    t.add_argument("file")
    g = sub.add_parser("get", help="download and merge recorded files from the releases")
    g.add_argument("--start", required=True, help="UTC, e.g. 2026-12-20 or 2026-12-20T06:00")
    g.add_argument("--end", required=True)
    g.add_argument("--out", required=True, help="output CSV (.csv.gz to compress)")
    g.add_argument("--repo", default=DEFAULT_REPO)
    g.add_argument("--cache", default=".cache/iss-live", help="where downloaded files are kept")
    b = sub.add_parser("busy", help="is an earlier run of the workflow still recording? (CI)")
    b.add_argument("--repo", default=os.environ.get("GH_REPO") or DEFAULT_REPO)
    b.add_argument("--workflow", default="iss-live.yml")
    b.add_argument("--margin", type=float, default=45.0, help="minutes: a run stopping sooner leaves room")
    a = sub.add_parser("archive", help="download the older recording by others (August 2025)")
    a.add_argument("--out", required=True, help="output CSV (.csv.gz to compress)")
    a.add_argument("--commit", default=iss_live.ARCHIVE_COMMIT, help="the archive's commit to read")
    m = sub.add_parser("merge", help="merge recorded files on disk")
    m.add_argument("files", nargs="+")
    m.add_argument("--out", required=True)
    m.add_argument("--start")
    m.add_argument("--end")
    args = p.parse_args(argv)
    return {"check": cmd_check, "record": cmd_record, "finish": cmd_finish, "tag": cmd_tag, "get": cmd_get,
            "merge": cmd_merge, "busy": cmd_busy, "archive": cmd_archive}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
