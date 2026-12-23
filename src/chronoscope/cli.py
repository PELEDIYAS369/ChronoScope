# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
ChronoScope AI — Command Line Interface
Run ChronoScope operations from the terminal.
Useful for scripting, automation, and quick inspection.
"""

from __future__ import annotations
import argparse
import json
import sys
from datetime import datetime, timezone, timedelta
from typing import Any

import structlog
from src.chronoscope.controller import ChronoScopeController
from src.chronoscope.version import Version

logger = structlog.get_logger(__name__)


def cmd_status(args: argparse.Namespace) -> int:
    """Show system status and health."""
    controller = ChronoScopeController()
    health = controller.get_health()
    print("\nChronoScope AI — System Status")
    print("=" * 40)
    print(f"  Status:           {health.get('status', 'UNKNOWN')}")
    print(f"  Sessions loaded:  {health.get('sessions_loaded', 0)}")
    print(f"  Total packets:    {health.get('total_packets', 0)}")
    print(f"  Total anomalies:  {health.get('total_anomalies', 0)}")
    print(f"  Audit intact:     {health.get('audit_intact', False)}")
    print(f"  Uptime:           {health.get('uptime_seconds', 0):.1f}s")
    print()
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    """Ingest telemetry data into a new session."""
    from src.chronoscope.ingestion.noaa_dscovr import NOAADscovrIngester
    from src.chronoscope.domain.models import MissionPhase

    controller = ChronoScopeController(ingester=NOAADscovrIngester())

    hours = getattr(args, "hours", 2)
    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(hours=hours)
    spacecraft = getattr(args, "spacecraft", "DSCOVR")

    print(f"\nIngesting {hours}h of {spacecraft} telemetry...")
    print(f"  Source: NOAA SWPC")
    print(f"  Window: {start_time.strftime('%Y-%m-%d %H:%M')} → "
          f"{end_time.strftime('%H:%M')} UTC")

    session = controller.create_session(
        spacecraft_id=spacecraft,
        mission_phase=MissionPhase.NOMINAL,
        start_time=start_time,
        end_time=end_time,
    )
    result = controller.ingest(
        session_id=session.session_id,
        start_time=start_time,
        end_time=end_time,
    )

    if result.success:
        print(f"\n  ✓ {result.packets_ingested} packets ingested")
        print(f"  ✓ Session: {session.session_id}")
        print(f"  ✓ Duration: {result.duration_seconds:.2f}s")
    else:
        print(f"\n  ✗ Ingestion failed")
        for err in result.errors:
            print(f"    - {err}")
        return 1

    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    """Replay a session and print packet summary."""
    session_id = args.session_id
    controller = ChronoScopeController()

    print(f"\nReplaying session: {session_id}")
    print("=" * 40)

    try:
        summary = controller.replay_summary(session_id)
        print(f"  Packets:    {summary['packet_count']}")
        print(f"  Duration:   {summary['duration_seconds']:.1f}s")
        print(f"  Start:      {summary['start_time']}")
        print(f"  End:        {summary['end_time']}")
        print(f"  Anomalies:  {summary['anomaly_count']}")
        print(f"  Fingerprint:{summary['fingerprint'][:16]}...")
    except Exception as e:
        print(f"  Error: {e}")
        return 1

    return 0


def cmd_anomalies(args: argparse.Namespace) -> int:
    """List anomalies for a session."""
    session_id = args.session_id
    controller = ChronoScopeController()

    try:
        anomalies = controller.get_anomalies(session_id)
        if not anomalies:
            print(f"\nNo anomalies found for session {session_id}")
            return 0

        print(f"\nAnomalies for session {session_id[:8]}...")
        print("=" * 60)
        for flag in anomalies:
            print(f"\n  [{flag['severity'].upper()}] {flag['parameter']}")
            print(f"  Observed: {flag['observed_value']}")
            print(f"  Reason:   {flag['reason']}")
            print(f"  Time:     {flag['timestamp']}")
            if flag.get("suggested_actions"):
                print(f"  Actions:")
                for action in flag["suggested_actions"][:2]:
                    rate = action.get("success_rate", 0) * 100
                    print(f"    → {action['title']} ({rate:.0f}% success)")
    except Exception as e:
        print(f"  Error: {e}")
        return 1

    return 0


def _audit_saved_file(path_text: str, expect_latest: str | None) -> int:
    """Verify an audit log saved with AuditLog(path=...)."""
    from pathlib import Path
    from src.chronoscope.audit.log import AuditLog
    from src.chronoscope.domain.exceptions import AuditChainBrokenError

    path = Path(path_text)
    if not path.is_file():
        print(f"  Error: no audit log file at {path}")
        return 1
    try:
        # Loading re-checks every hash, and every signature if
        # CHRONOSCOPE_AUDIT_KEY is set.
        log = AuditLog(path=path)
        log.verify_chain(expected_latest_hash=expect_latest)
    except AuditChainBrokenError as e:
        print("  Chain intact:  ✗ BROKEN")
        print(f"  {e}")
        return 1

    has_signatures = any(e.signature for e in log.entries)
    if log.is_signed:
        signatures = "checked with CHRONOSCOPE_AUDIT_KEY"
    elif has_signatures:
        signatures = "present but NOT checked (set CHRONOSCOPE_AUDIT_KEY)"
    else:
        signatures = "none (unsigned log: catches accidents, not forgery)"

    print("  Chain intact:  ✓ YES")
    print(f"  Total entries: {log.entry_count}")
    print(f"  Signatures:    {signatures}")
    print(f"  Latest hash:   {log.latest_hash}")
    if expect_latest:
        print("  Ends at the latest hash you kept elsewhere: nothing was cut off.")
    else:
        print("  Keep the latest hash somewhere else and pass it with")
        print("  --expect-latest to also catch entries cut off the end.")
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    """Verify and display audit log status."""
    print("\nChronoScope AI — Audit Log Verification")
    print("=" * 40)

    if getattr(args, "file", None):
        return _audit_saved_file(args.file, getattr(args, "expect_latest", None))

    controller = ChronoScopeController()
    try:
        audit_status = controller.get_audit_status()
        intact = audit_status.get("chain_intact", False)
        entries = audit_status.get("entry_count", 0)
        print(f"  Chain intact:  {'✓ YES' if intact else '✗ BROKEN'}")
        print(f"  Total entries: {entries}")
        print(f"  Algorithm:     {audit_status.get('algorithm', 'sha256')}")
        if not intact:
            print("\n  WARNING: Audit chain integrity compromised.")
            print("  This may indicate tampering.")
            return 1
    except Exception as e:
        print(f"  Error: {e}")
        return 1

    print("\n  This checked the new, in-memory log of this run only.")
    print("  Use --file PATH to check an audit log saved to disk.")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    """Export session data to JSON."""
    session_id = args.session_id
    output_file = getattr(args, "output", None) or f"chronoscope_export_{session_id[:8]}.json"
    controller = ChronoScopeController()

    print(f"\nExporting session {session_id[:8]}... to{output_file}")

    try:
        data = controller.export_session(session_id)
        with open(output_file, "w") as f:
            json.dump(data, f, indent=2, default=str)
        print(f"  ✓ Exported {data['packet_count']} packets")
        print(f"  ✓ Saved to {output_file}")
    except Exception as e:
        print(f"  Error: {e}")
        return 1

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chronoscope",
        description="ChronoScope: spacecraft anomaly triage, plus telemetry replay and audit tools",
        epilog="Satellite pilot kit: chronoscope pilot --help",
    )
    parser.add_argument("--version", action=Version)
    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # status
    subparsers.add_parser("status", help="Show system status")

    # ingest
    ingest_parser = subparsers.add_parser("ingest", help="Ingest telemetry")
    ingest_parser.add_argument(
        "--spacecraft", default="DSCOVR", help="Spacecraft ID"
    )
    ingest_parser.add_argument(
        "--hours", type=float, default=2.0,
        help="Hours of data to ingest"
    )

    # replay
    replay_parser = subparsers.add_parser("replay", help="Replay a session")
    replay_parser.add_argument("session_id", help="Session ID to replay")

    # anomalies
    anom_parser = subparsers.add_parser("anomalies", help="List anomalies")
    anom_parser.add_argument("session_id", help="Session ID")

    # audit
    audit_parser = subparsers.add_parser("audit", help="Verify audit log")
    audit_parser.add_argument(
        "--file",
        help="Saved audit log (JSON lines) to verify; signatures are "
             "checked when CHRONOSCOPE_AUDIT_KEY is set",
    )
    audit_parser.add_argument(
        "--expect-latest",
        help="Latest hash kept elsewhere; catches entries cut off the end",
    )

    # export
    export_parser = subparsers.add_parser("export", help="Export session to JSON")
    export_parser.add_argument("session_id", help="Session ID")
    export_parser.add_argument("--output", help="Output file path")

    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["pilot"]:
        from src.chronoscope.pilot.cli import main as pilot_main
        return pilot_main(argv[1:])
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    commands = {
        "status": cmd_status,
        "ingest": cmd_ingest,
        "replay": cmd_replay,
        "anomalies": cmd_anomalies,
        "audit": cmd_audit,
        "export": cmd_export,
    }

    handler = commands.get(args.command)
    if not handler:
        parser.print_help()
        return 0

    return handler(args)


if __name__ == "__main__":
    sys.exit(main())