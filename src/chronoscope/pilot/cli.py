"""
Pilot command line. Start with docs/FIRST_TRY.md.

    python -m src.chronoscope.cli pilot start  telemetry.csv --problems problems.csv
    python -m src.chronoscope.cli pilot try    --config sat.yaml --send-test
    python -m src.chronoscope.cli pilot ingest --config sat.yaml --store sat_store
    python -m src.chronoscope.cli pilot check  --store sat_store
    python -m src.chronoscope.cli pilot report --store sat_store --time 2026-03-01T12:00:00Z
    python -m src.chronoscope.cli pilot package --store sat_store --time 2026-03-01T12:00:00Z --key my.key
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
from pathlib import Path

from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.store import Store
from src.chronoscope.version import Version


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="chronoscope pilot", description="Plug a satellite's telemetry into ChronoScope.")
    p.add_argument("--version", action=Version)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, text, *, config=False, when=False):
        s = sub.add_parser(name, help=text, description=text)
        s.add_argument("--store", required=True, type=Path, help="Folder for the imported telemetry.")
        if config:
            s.add_argument("--config", required=True, type=Path, help="Mapping file (YAML or JSON).")
        if when:
            s.add_argument("--time", required=True, help="When the anomaly began, e.g. 2026-03-01T12:00:00Z (UTC).")
            s.add_argument("--end", help="When it ended (default: 30 minutes later).")
        return s

    text = ("Start here: look at a telemetry file, write its mapping file, import it, and test the ranking on your own past problems. "
            "Nothing leaves this computer.")
    s = sub.add_parser("start", help=text, description=text)
    s.add_argument("data", nargs="?", type=Path, help="CSV or Parquet file, or a folder of them that are written the same way.")
    s.add_argument("--problems", type=Path, help="CSV with the times of past problems: start, and optionally id and end. Leave the channels out.")
    s.add_argument("--out", type=Path, help="Folder for everything it makes (default: the file's name with _chronoscope).")
    s.add_argument("--name", help="The satellite's or machine's name, for the reports.")
    s.add_argument("--timezone", help="Zone of times that do not say one, also in the list of problems, e.g. Europe/Paris (default: UTC).")
    s.add_argument("--time-column", help="Column with the times, when it is not found.")
    s.add_argument("--time-format", help="How they are written, when it is not clear: %%d/%%m/%%Y %%H:%%M:%%S has the day first, %%m/%%d/%%Y the month; unix_s and unix_ms are counts.")
    s.add_argument("--epoch", help="For a clock that only counts, such as a satellite's own: the moment it was zero, e.g. 2023-12-01T00:00:00Z.")
    s.add_argument("--channel-column", help="One row per sample: the column with the channel names.")
    s.add_argument("--value-column", help="One row per sample: the column with the values.")
    s.add_argument("--example", action="store_true", help="Practise on an invented satellite with one known problem.")
    add("ingest", "Import telemetry into the store.", config=True)
    add("check", "Summarise the data's quality.").add_argument("--json", type=Path)
    for name, text in (("rank", "List the channels that misbehaved at a given time."),
                       ("report", "Write a Markdown and an HTML report about an anomaly.")):
        s = add(name, text, when=True)
        s.add_argument("--baseline-days", type=float, help="Days of history to compare with (default: all).")
        if name == "report":
            s.add_argument("--out", type=Path, help="Folder (default: STORE/reports).")
    s = add("package", "Write a sealed incident package (zip): report, ranking, evidence, input "
                       "fingerprints and a signed manifest.", when=True)
    s.add_argument("--baseline-days", type=float, help="Days of history to compare with (default: all).")
    s.add_argument("--out", type=Path, help="Folder (default: STORE/packages).")
    s.add_argument("--key", type=Path, help="Signing key file from 'pilot key' (default: CHRONOSCOPE_PACKAGE_KEY; "
                                           "without either the package is unsigned).")
    s.add_argument("--audit-log", type=Path, help="Also record the package in this audit log (JSON lines).")
    text = "Make a signing key for incident packages; prints its public key, to give to recipients."
    s = sub.add_parser("key", help=text, description=text)
    s.add_argument("--out", required=True, type=Path, help="New key file (never overwritten).")
    text = "Check an incident package: files intact, nothing added, signature valid, signer as expected."
    s = sub.add_parser("verify", help=text, description=text)
    s.add_argument("package", type=Path)
    s.add_argument("--expect-key", help="The sender's public key (64 hex characters).")
    s = add("storm", "Compare reset rates in geomagnetic storms and in quiet time.")
    s.add_argument("--kp", required=True, type=Path, help="Kp file (kp_ap.parquet).")
    s.add_argument("--reset-counter", help="Channel that counts resets.")
    s.add_argument("--uptime", help="Channel that counts time since the last reset.")
    s.add_argument("--uptime-scale", type=float, default=1.0, help="Seconds per unit of --uptime.")
    s.add_argument("--storm-kp", type=float, default=5.0,
                   help="Storm time is Kp at or above this (default 5.0, as in EXP-011; 5- = 4.67 then counts as "
                        "quiet). Use 4.67 to match NOAA's G1, which includes 5-.")
    s = add("watch", "Live mode: keep importing, show unvalidated alerts, report marked anomalies.", config=True)
    s.add_argument("--interval", type=float, default=60, help="Seconds between rounds.")
    s.add_argument("--baseline-days", type=float, default=365)
    s.add_argument("--cycles", type=int, help="Stop after this many rounds.")
    s.add_argument("--out", type=Path, help="Folder for reports (default: STORE/reports).")
    s = add("listen", "Receive Grafana alerts, so that a running watch writes a report for each.")
    s.add_argument("--host", help="Address to listen on (default: CHRONOSCOPE_HOST, else 127.0.0.1, this computer only; 0.0.0.0: others too).")
    s.add_argument("--tls-cert", help="Your certificate for https (PEM, with any intermediate ones; default: CHRONOSCOPE_TLS_CERT).")
    s.add_argument("--tls-key", help="Its key (PEM; default: CHRONOSCOPE_TLS_KEY; a passphrase goes in CHRONOSCOPE_TLS_KEY_PASSWORD).")
    s.add_argument("--port", type=int, default=8787)
    s.add_argument("--config", type=Path, help="The mapping file of 'pilot watch': tells its notify targets with send: [problems] when live "
                                                "mode itself stops, the disk fills up or the certificate expires.")
    s.add_argument("--backups", type=Path, metavar="FOLDER", help="With --config: also tell when the newest backup in this folder is over two days old.")
    s.add_argument("--fleet", type=Path, help="A fleet.json from 'pilot fleet', served at GET /fleet.")
    s.add_argument("--open", action="store_true", help="Open the web page in this computer's browser.")
    s.add_argument("--allow-origin", action="append", default=[],
                   help="Address of a browser console (e.g. OpenMCT) allowed to read the answers. Repeatable.")
    s = add("people", "Give each person their own token for the web page of 'pilot listen', or take one back. Without an option: "
                      "list them.")
    s = s.add_mutually_exclusive_group()
    s.add_argument("--add", metavar="NAME", help="Make a token for this person. It is shown once.")
    s.add_argument("--add-read-only", metavar="NAME", help="The same, but it can only look: no marking, no packages.")
    s.add_argument("--remove", metavar="NAME", help="Take the person's token back. Works at once.")
    s = add("rehearse", "Run the unusual-change alert over your own history: how often would it have gone off, and on which known events?")
    s.add_argument("--json", type=Path, help="Also write the figures to this file.")
    s = add("blind", "Fair test, step 1: rank a list of past anomalies once and seal the answers.")
    s.add_argument("--events", required=True, type=Path,
                   help="CSV of past anomalies: start, and optionally id and end (UTC unless they have an offset). No channels.")
    s.add_argument("--timezone", default="UTC", help="Zone of the times in the list that do not say one (default: UTC).")
    s.add_argument("--out", required=True, type=Path, help="New folder for the sealed answers and the form.")
    text = "Fair test, step 2: compare the sealed answers with the channels that were really affected."
    s = sub.add_parser("score", help=text, description=text)
    s.add_argument("--answers", required=True, type=Path, help="answers.json from 'pilot blind'.")
    s.add_argument("--form", type=Path, help="The filled form (default: form.csv next to the answers).")
    s.add_argument("--out", type=Path, help="Folder for result.html and result.json (default: next to the answers).")
    add("mark", "Tell a running watch about an anomaly, so that it writes a report.", when=True)
    s = add("harmless", "Tell live mode that an unusual-change alert was harmless, so that the same level stays quiet.")
    s.add_argument("--time", required=True, help="Time of the alert, as in alerts.log (UTC unless it has an offset).")
    s.add_argument("--channel", help="Only this channel (default: every unusual-change alert within 30 minutes of the time).")
    s.add_argument("--undo", action="store_true", help="Take the mark back.")
    s = sub.add_parser("demo", help="Try it in one step: the example satellite replayed live, on the web page.",
                       description="Replay the invented example satellite live (with a fault after a few seconds), "
                                   "run 'pilot watch' and 'pilot listen', and open the web page, already signed in.")
    s.add_argument("--store", type=Path, default=Path("demo_store"), help="Folder for the example store.")
    s.add_argument("--port", type=int, default=8787)
    s.add_argument("--no-browser", action="store_true", help="Only print the page's address.")
    s = add("status", "Is 'pilot watch' still running? Exit code 0 if so, 1 if not.")
    s.add_argument("--max-data-age", help="Also count it as not OK when the newest sample is older than this, "
                                          "e.g. 3h, 90min or 2d.")
    s.add_argument("--json", action="store_true", help="Print the status as JSON.")
    s = add("backup", "Copy the whole store into one checked zip file. 'pilot watch' may keep running.")
    s.add_argument("--out", required=True, type=Path, help="Folder for the backups, outside the store, best on another disk.")
    s.add_argument("--keep", type=int, help="Then delete this store's older backups there, so that this many are left.")
    s = add("restore", "Unpack a backup into a new store folder, checking every file.")
    s.add_argument("backup", type=Path, help="The zip file from 'pilot backup'.")
    text = ("Try a mapping file before the first import: read a sample of the data, compare its channels with the "
            "mapping file, and check the alert targets. Nothing is stored.")
    s = sub.add_parser("try", help=text, description=text)
    s.add_argument("--config", required=True, type=Path, help="Mapping file (YAML or JSON).")
    s.add_argument("--hours", type=float, default=24, help="Databases: hours of data to read (default 24).")
    s.add_argument("--until", help="Databases: end of those hours (default: now), e.g. 2026-03-01T00:00:00Z.")
    s.add_argument("--seconds", type=float, default=20, help="Kafka and MQTT: how long to wait for messages "
                                                             "(default 20).")
    s.add_argument("--send-test", action="store_true", help="Send a test message to each alert target (notify).")
    s.add_argument("--json", type=Path, help="Also write the findings and the channels found to this file.")
    text = "One page for several satellites: which ones have unusual channels, now or at a given time."
    s = sub.add_parser("fleet", help=text, description=text)
    s.add_argument("--stores", required=True, nargs="+", type=Path,
                   help="Store folders, or a folder that holds them.")
    s.add_argument("--time", help="Rank every satellite at this time (default: each one's latest hour).")
    s.add_argument("--end", help="When it ended (default: 30 minutes after --time).")
    s.add_argument("--baseline-days", type=float, help="Days of history to compare with (default: all).")
    s.add_argument("--out", type=Path, help="Folder for fleet.html and fleet.json (default: the current folder).")
    s.add_argument("--every", type=float, help="Keep rewriting the snapshot every this many seconds (no --time).")
    return p


def _check(store: Store, path: Path | None) -> None:
    from src.chronoscope.pilot.ranking import check

    c = check(store)
    if path:
        path.write_text(json.dumps(c, indent=1), encoding="utf-8")
    print(f"{c['name']}: {c['numeric']} numeric and {c['status']} status channels, {c['days']} days "
          f"({c['first'][:16]} to {c['last'][:16]} UTC)")
    print(f"{'channel':<32} {'kind':<8} {'samples':>9} {'step':>8} {'max gap':>9} {'filled':>7}  range / notes")
    for r in c["channels"]:
        if not r["samples"]:
            print(f"{r['channel'][:32]:<32} {r['kind']:<8} {0:>9}  {', '.join(r['notes'])}")
            continue
        step = f"{r['typical_step_s']:.0f} s" if r["typical_step_s"] is not None else "-"
        gap = f"{r['longest_gap_h']:.1f} h" if r["longest_gap_h"] is not None else "-"
        tail = f"{r['range']} {r['unit']}".strip()
        notes = f"; {', '.join(r['notes'])}" if r["notes"] else ""
        print(f"{r['channel'][:32]:<32} {r['kind']:<8} {r['samples']:>9,} {step:>8} {gap:>9} {r['coverage']:>7.0%}  {tail}{notes}")
    if c["wrong_dates"]:
        print(f"{c['wrong_dates']:,} samples are dated years away from all others, perhaps from before the clock was set. They are not used.")
    if not c["ready"]:
        print("Not ready: the ranking needs about 5 days of history at least; months are better.")
    if c["sparse"]:
        print(f"{c['sparse']} channels are sparse (data in under a third of the 5-minute steps): results there are not validated.")


def _fleet(args: argparse.Namespace) -> None:
    import time

    if args.every is None:
        _fleet_once(args)
        return
    if args.time or args.end:
        raise PilotError("--every makes a fresh snapshot each time; leave out --time and --end")
    if args.every < 10:
        raise PilotError("--every must be 10 seconds or more")
    print("Rewriting the fleet view. Ctrl-C stops.")
    while True:
        _fleet_once(args)
        time.sleep(args.every)


def _fleet_once(args: argparse.Namespace) -> None:
    from src.chronoscope.pilot.fleet import fleet, write

    f = fleet(args.stores, args.time, args.end, baseline_days=args.baseline_days)
    print(f.summary())
    for s in f.satellites:
        if s.error:
            print(f"  {s.name:<24} not ranked: {s.error}")
        else:
            top = ", ".join(x.channel for x in s.result.ranked[:3])
            print(f"  {s.name:<24} {len(s.unusual):>3} unusual of {len(s.result.ranked):<4} top 3: {top}")
        for n in s.notes:
            print(f"  {'':<24} {n}")
    for h in f.hints():
        print(f"Hint: {h}")
    page, data = write(f, args.out or Path("."))
    print(f"saved {page}\nsaved {data}")


def _start(args: argparse.Namespace) -> None:
    import pandas as pd

    from src.chronoscope.pilot import blind, start as st

    data, problems, out = args.data, args.problems, args.out
    if args.example:
        if data or problems:
            raise PilotError("--example brings its own telemetry and list of problems")
        out = out or Path("example_chronoscope")
        data, problems = st.example(out)
        print(f"An invented satellite, only to practise: {data} and {problems}")
    if data is None:
        raise PilotError("name your telemetry file, or use --example to practise on an invented satellite")
    out = out or Path(f"{data.resolve().name.split('.')[0]}_chronoscope")
    if problems and not problems.exists():
        raise PilotError(f"there is no file {problems}")
    zone = args.timezone or "UTC"
    if problems:  # its mistakes first: the import can take minutes. Whether counts are fine is known once the telemetry was looked at
        blind.read_events(problems, zone, st.clock(out, args.time_format, args.epoch) or ("unix_s", None))
    if args.timezone:
        try:
            pd.Timestamp.now(args.timezone)
        except Exception as e:
            raise PilotError(f"unknown time zone {args.timezone!r}; write it like Europe/Paris") from e
    store, cfg = st.start(data, out, name=args.name, timezone=args.timezone, time_column=args.time_column, time_format=args.time_format, epoch=args.epoch,
                          channel_column=args.channel_column, value_column=args.value_column,
                          ask=input if sys.stdin.isatty() and sys.stdout.isatty() else None,
                          check=(lambda clock: blind.read_events(problems, zone, clock)) if problems else None)
    lines, ready, last = st.quality(store)
    print("Your data:\n" + "\n".join(f"  {x}" for x in lines))
    if not ready:
        raise PilotError(f"more history is needed before a test makes sense. Add files, then delete the folder {out} and start again")
    where = args.out and f" --out {_quoted(args.out)}" or ""
    more = f" --timezone {args.timezone}" if args.timezone else ""
    if not problems:
        day = pd.Timestamp(last).floor("D") - pd.Timedelta(days=1)  # a day that the telemetry has
        print("\nNext: write the times of past problems that you understand into a CSV file, for example problems.csv:\n\n"
              f"  start,end\n  {day:%Y-%m-%d} 14:05,{day:%Y-%m-%d} 15:00\n\nLeave out which channels were affected. Then run\n\n"
              f"  chronoscope pilot start {_quoted(data)} --problems problems.csv{where}{more}\n\nOr look at one moment now:\n\n"
              f"  chronoscope pilot report --store {_quoted(out / st.STORE)} --time {day:%Y-%m-%d}T14:05:00Z")
        return
    print("\nRanking your past problems, once:")
    rec = blind.answer(store, problems, out / st.TEST, zone=zone, clock=st.clock(out))
    if rec["channels_named_in_the_list"]:
        print("Warning: the list names channels, so this is not a blind test. The result will say so.")
    form = out / st.TEST / blind.FORM
    print(f"\nThe answers are sealed ({rec['seal'][:16]}...). Do not look at them yet. Next:\n"
          f"  1. Open {form} and write in the last column which channels were really affected (several: a; b; c).\n"
          f"     The exact names are in {out / st.TEST / blind.NAMES}. Leave the cell empty if nobody knows.")
    if args.example:
        print("     In this example the radio got too hot and drained the battery: write radio_temp; batt_voltage")
    print(f"  2. Run: chronoscope pilot score --answers {_quoted(out / st.TEST / blind.ANSWERS)}")


def _quoted(p: Path) -> str:
    return f'"{p}"' if " " in str(p) else str(p)


def _demo(args: argparse.Namespace) -> None:
    import os
    import secrets
    import webbrowser

    import pandas as pd

    from src.chronoscope.pilot import demo
    from src.chronoscope.pilot.alarms import TOKEN_ENV, listen
    from src.chronoscope.pilot.watch import watch

    port = demo.free_port(args.port)
    if port != args.port:
        print(f"Port {args.port} is in use, perhaps by a demo that is still running; using {port} instead.")
    feed_dir = args.store.with_name(args.store.name + "_feed")
    config = demo.prepare(args.store, feed_dir, pd.Timestamp.now(tz="UTC"))
    print(f"Loading 26 days of invented history into {args.store}...")
    _run(_parser().parse_args(["watch", "--store", str(args.store), "--config", str(config), "--cycles", "1",
                               "--interval", "1"]))
    store, cfg, stop = Store(args.store), load_config(config), threading.Event()

    def run_watch():
        with store.writer():
            watch(cfg, store, args.store / "reports", interval=5, log=demo.console(), sleep=stop.wait)

    threading.Thread(target=run_watch, daemon=True).start()
    threading.Thread(target=demo.run_feeder, args=(demo.Feeder(feed_dir), args.store, stop), daemon=True).start()
    token = os.environ.get(TOKEN_ENV, "")
    if len(token) < 16:
        token = secrets.token_urlsafe(18)
        os.environ[TOKEN_ENV] = token
    url = f"http://127.0.0.1:{port}/#token={token}"  # after '#': the browser keeps it, no server sees it
    print(f"\nLive replay running: a new sample every 2 s. In {demo.FAULT_AFTER} s a fault starts and lasts {demo.FAULT_FOR} s; "
          "its report follows within a few seconds."
          f"\nOpen this address (it signs you in):\n  {url}\nCtrl-C stops.")
    if not args.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    try:
        listen(Store(args.store), "127.0.0.1", port)
    finally:
        stop.set()


def _run(args: argparse.Namespace) -> int | None:
    if args.cmd == "demo":
        return _demo(args)
    if args.cmd == "start":
        return _start(args)
    if args.cmd == "ingest":
        from src.chronoscope.pilot.sources import ingest, prune

        cfg = load_config(args.config)
        store = Store(args.store, create=True)
        with store.writer():
            got = ingest(cfg, store)
            prune(store)
        print(f"{got['new']:,} new samples; the store has {len(store.channels)} channels")
        if got.get("same_time"):
            print(f"Warning: {got['same_time']:,} samples had the same time as another sample of the same channel; "
                  "only the last of each was kept. If your clock has a finer part (sub-seconds), add it to the "
                  "time settings in the mapping file.")
        if not store.channels:
            raise PilotError("nothing was imported: check the time range and the channel list in the mapping file")
        return
    if args.cmd == "watch":
        from src.chronoscope.pilot.watch import watch

        cfg = load_config(args.config)
        store = Store(args.store, create=True)
        main_thread = threading.current_thread() is threading.main_thread()
        with store.writer():
            # systemctl stop, docker stop: end as Ctrl-C does, so that 'pilot status' says it stopped
            before = signal.signal(signal.SIGTERM, _stop) if main_thread else None
            try:
                print("Watching. Ctrl-C stops. Alerts are unvalidated range checks.")
                watch(cfg, store, args.out or args.store / "reports", interval=args.interval,
                      baseline_days=args.baseline_days, cycles=args.cycles)
            finally:
                if main_thread:
                    signal.signal(signal.SIGTERM, before)
        return
    if args.cmd == "fleet":
        _fleet(args)
        return
    if args.cmd == "try":
        from src.chronoscope.pilot.trial import run

        cfg = load_config(args.config)
        print(f"Trying {args.config.name} ({cfg.name}). Nothing is stored.")
        t = run(cfg, hours=args.hours, until=args.until, seconds=args.seconds, send_test=args.send_test)
        for f in t.findings:
            print(f"{f.level.upper():<5} {f.what:<9} {f.text}")
        if args.json:
            args.json.write_text(json.dumps(t.as_json(), indent=1), encoding="utf-8")
        print(t.verdict())
        return 1 if t.failed else 0
    if args.cmd == "key":
        from src.chronoscope.pilot.incident import write_key

        pub = write_key(args.out)
        print(f"saved {args.out} (keep it private; anyone with it can sign packages as you)")
        print(f"public key: {pub}")
        print("Give recipients the public key through another channel, so they can run: "
              "pilot verify <package> --expect-key <public key>")
        return
    if args.cmd == "verify":
        from src.chronoscope.pilot.incident_verify import main as verify_main

        code = verify_main([str(args.package)] + (["--expect-key", args.expect_key] if args.expect_key else []))
        if code:
            raise PilotError("the package did not pass the check" if code == 1 else "the package could not be read")
        return
    if args.cmd == "backup":
        from src.chronoscope.pilot.backup import backup

        got = backup(args.store, args.out, args.keep)
        print(f"saved {got['path']} ({got['files']} files, {got['bytes'] / 1e6:,.1f} MB, read back and checked)")
        for p in got["deleted"]:
            print(f"deleted older backup {p.name}")
        return
    if args.cmd == "restore":
        from src.chronoscope.pilot.backup import restore

        got = restore(args.backup, args.store)
        print(f"restored {got['store']}: {got['channels']} channels, newest sample {got['newest_sample']} UTC, "
              f"backup made {got['made']}")
        print("People's own tokens are not in backups: give them new ones with 'pilot people'.")
        print("Files and databases: the next 'pilot watch' reads what came after by itself. Kafka: first set the group "
              "back to the time of the backup; MQTT: what came after is lost (docs/OPERATIONS.md).")
        return
    if args.cmd == "score":
        from src.chronoscope.pilot.blind import FORM, summary, write_score

        s, page = write_score(args.answers, args.form or args.answers.parent / FORM, args.out)
        print("\n".join(summary(s)) + f"\nsaved {page}")
        return
    store = Store(args.store)
    if args.cmd == "check":
        _check(store, args.json)
    elif args.cmd in ("rank", "report"):
        from src.chronoscope.pilot.hints import hints
        from src.chronoscope.pilot.ranking import rank
        from src.chronoscope.pilot.report import LIMITS, explanation, trust, write_report
        from src.chronoscope.pilot.seen import lines

        r = rank(store, args.time, args.end, baseline_days=args.baseline_days)
        print(explanation(r) + "\n")
        if trust(r):
            print(trust(r) + "\n")
        for i, x in enumerate(r.ranked[:10], 1):
            print(f"{i:>3}. {x.channel:<32} score {x.shown:6.2f}{' unusual' if x.flagged else '        '}  {x.detail}")
        for w in r.warnings:
            print(f"Warning: {w}")
        for h in hints(store, r):
            print(f"Hint: {h}")
        for m in lines(store, r):
            print(f"Seen before? {m}")
        print(LIMITS[0])
        if args.cmd == "report":
            md, page = write_report(store, r, args.out or args.store / "reports")
            print(f"saved {page}\nsaved {md}")
    elif args.cmd == "rehearse":
        from src.chronoscope.pilot.rehearse import rehearse

        got = rehearse(store)
        print("\n".join(got.lines()))
        if args.json:
            args.json.write_text(json.dumps(got.as_json(), indent=1), encoding="utf-8")
            print(f"saved {args.json}")
    elif args.cmd == "blind":
        from src.chronoscope.pilot.blind import ANSWERS, FORM, NAMES, answer

        rec = answer(store, args.events, args.out, zone=args.timezone)
        if rec["channels_named_in_the_list"]:
            print("Warning: the list names channels, so this is not a blind test. The result will say so.")
        print(f"saved {args.out / ANSWERS}\nseal  {rec['seal']}\nNote the seal down, or send it to someone, before anyone "
              f"names the channels.\nThen fill the channels column of {args.out / FORM} (several: a; b; c; names: "
              f"{args.out / NAMES}) and run 'pilot score --answers {args.out / ANSWERS}'.")
    elif args.cmd == "package":
        from src.chronoscope.pilot.incident import load_key, write_package
        from src.chronoscope.pilot.ranking import rank

        secret = load_key(args.key)
        r = rank(store, args.time, args.end, baseline_days=args.baseline_days)
        got = write_package(store, r, args.out or args.store / "packages", secret=secret,
                            baseline_days=args.baseline_days, audit_log=args.audit_log)
        print(f"saved {got['path']} ({got['files']} files, manifest {got['manifest_sha256'][:16]})")
        print(f"signed by {got['signer']}" if got["signer"] else
              "UNSIGNED: no key given (--key or CHRONOSCOPE_PACKAGE_KEY); the hashes show changes, not the author")
    elif args.cmd == "status":
        from src.chronoscope.pilot.health import data_age, describe, status

        st = status(store.root, data_age(args.max_data_age))
        print(json.dumps(st, indent=1) if args.json else describe(st))
        return 0 if st["ok"] else 1
    elif args.cmd == "listen":
        import os

        from src.chronoscope.pilot.alarms import listen, server_tls

        tls, host = server_tls(args.tls_cert, args.tls_key), args.host or os.environ.get("CHRONOSCOPE_HOST") or "127.0.0.1"
        http = "https" if tls else "http"
        print(f"Web page: {http}://{host}:{args.port}/  (sign in with your own token from 'pilot people', or CHRONOSCOPE_HOOK_TOKEN)\n"
              f"Grafana webhook: {http}://{host}:{args.port}/grafana. Ctrl-C stops.")
        if args.open:
            import webbrowser

            threading.Timer(1.5, webbrowser.open, [f"{http}://{'localhost' if tls else '127.0.0.1'}:{args.port}/"]).start()
        listen(store, host, args.port, args.fleet, args.allow_origin, tls, config_file=args.config, backups=args.backups)
    elif args.cmd == "people":
        from src.chronoscope.pilot import people as pp

        name = args.add or args.add_read_only
        if name is not None:
            token = pp.add(store.root, name, read_only=args.add is None)
            print(f"token for {' '.join(name.split())}: {token}\nIt is not shown again. Hand it over privately; it is typed into the "
                  "web page of 'pilot listen'.")
        elif args.remove is not None:
            print(f"{pp.remove(store.root, args.remove)} can no longer sign in. The other tokens are unchanged.")
        else:
            for p in pp.people(store.root):
                print(f"{p.name:<30} {'read-only' if p.read_only else 'full':<10} since {p.added[:10]}")
            print("The tokens in CHRONOSCOPE_HOOK_TOKEN and CHRONOSCOPE_READ_TOKEN also work.")
    elif args.cmd == "storm":
        from src.chronoscope.pilot.storm import storm_check
        from src.chronoscope.spacecraft.satnogs import load_kp

        if not args.kp.exists():
            raise PilotError(f"Kp file not found: {args.kp} (docs/PILOT_QUICKSTART.md says how to get it)")
        r = storm_check(store, load_kp(args.kp), reset_counter=args.reset_counter, uptime=args.uptime,
                        uptime_scale=args.uptime_scale, storm_kp=args.storm_kp)
        print(f"channel {r['channel']}, storm = Kp {r['storm_kp']:g} or more")
        if 4.67 < r["storm_kp"] <= 5:
            print("Kp 5- (4.67), which NOAA counts as a G1 storm, is quiet time here; --storm-kp 4.67 includes it.")
        print(f"storm: {r['resets_storm']} resets in {r['hours_storm']} h; quiet: {r['resets_quiet']} in {r['hours_quiet']} h")
        print(r["verdict"])
    elif args.cmd == "harmless":
        from src.chronoscope.pilot.harmless import mark as harmless_mark

        done = harmless_mark(store.root, args.time, args.channel, args.undo)
        print(("no longer marked harmless: " if args.undo else "marked harmless: ") + ", ".join(done))
    else:
        from src.chronoscope.pilot.watch import mark

        mark(store, args.time, args.end)
        print("marked; a running 'pilot watch' will write the report")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # channel names may not fit the console's code page; a log file gets every line at once
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace", line_buffering=True)
    try:
        code = _run(_parser().parse_args(argv))
    except PilotError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("stopped")
        return 0
    return code or 0


def _stop(signum, frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    sys.exit(main())
