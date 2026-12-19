# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
ChronoScope AI — Audit Log (hash chain, optional HMAC signing and file storage)

Every action taken in ChronoScope is recorded here, and each entry's hash
includes the previous entry's hash.

What this does and does not protect against:

- Unsigned (no key): editing, deleting or inserting an entry is caught, but
  only if the editor did not also recompute the hashes. Anyone who can edit
  the log can rebuild the whole chain, so an unsigned chain catches accidents
  and careless edits, not a deliberate forger.
- Signed (CHRONOSCOPE_AUDIT_KEY set, or signing_key passed): every entry also
  carries an HMAC-SHA256 signature made with a secret key. Changing,
  inserting or rebuilding entries is caught unless the forger has the key.
- Cutting entries off the END of a log leaves a shorter chain that is still
  valid. That is caught only by comparing latest_hash with a copy kept
  somewhere else (pass it to verify_chain(expected_latest_hash=...)).
- File storage (path=...): entries are appended to a JSON-lines file and
  re-verified when the file is opened again. One writer per file.
"""

from __future__ import annotations
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any
import hashlib
import hmac
import json
import os
import uuid
import structlog

from src.chronoscope.domain.exceptions import AuditChainBrokenError
from src.chronoscope.domain.constants import (
    AUDIT_HASH_ALGORITHM,
    AUDIT_LOG_VERSION,
)

logger = structlog.get_logger(__name__)

# Environment variable holding the secret key used to sign audit entries.
AUDIT_KEY_ENV = "CHRONOSCOPE_AUDIT_KEY"


class AuditEventType(Enum):
    """Every type of event that gets recorded."""
    # Session events
    SESSION_CREATED = "session_created"
    SESSION_LOADED = "session_loaded"
    SESSION_CLOSED = "session_closed"

    # Replay events
    REPLAY_STARTED = "replay_started"
    REPLAY_PAUSED = "replay_paused"
    REPLAY_SEEKED = "replay_seeked"
    REPLAY_RESET = "replay_reset"
    REPLAY_SPEED_CHANGED = "replay_speed_changed"

    # Ingestion events
    INGESTION_STARTED = "ingestion_started"
    INGESTION_COMPLETED = "ingestion_completed"
    INGESTION_FAILED = "ingestion_failed"

    # Anomaly events
    ANOMALY_DETECTED = "anomaly_detected"
    ANOMALY_ACKNOWLEDGED = "anomaly_acknowledged"
    ANOMALY_DISMISSED = "anomaly_dismissed"
    OPERATOR_ACTION_TAKEN = "operator_action_taken"
    OPERATOR_ACTION_OUTCOME = "operator_action_outcome"

    # System events
    SYSTEM_STARTUP = "system_startup"
    SYSTEM_SHUTDOWN = "system_shutdown"
    DETERMINISM_VERIFIED = "determinism_verified"
    DETERMINISM_VIOLATION = "determinism_violation"

    # Export events
    REPORT_EXPORTED = "report_exported"
    AUDIT_EXPORTED = "audit_exported"

    # Causal analysis events (DEC-035): what produced a causal answer, so it can be rerun
    CAUSAL_DISCOVERY_RUN = "causal_discovery_run"
    CAUSAL_EXPLANATION_ISSUED = "causal_explanation_issued"


@dataclass(frozen=True)
class AuditEntry:
    """
    A single immutable audit log entry.
    frozen=True means it cannot be changed after creation.
    The hash chain links each entry to the previous one; the optional
    signature is an HMAC of entry_hash made with the log's secret key.
    """
    entry_id: str
    timestamp: datetime
    event_type: AuditEventType
    actor: str                      # Who or what caused this event
    session_id: str | None
    spacecraft_id: str | None
    details: dict[str, Any]
    previous_hash: str              # Hash of the previous entry
    entry_hash: str                 # Hash of this entire entry
    signature: str | None = None    # HMAC-SHA256(key, entry_hash), if signed

    @classmethod
    def create(
        cls,
        event_type: AuditEventType,
        actor: str,
        details: dict[str, Any],
        previous_hash: str,
        session_id: str | None = None,
        spacecraft_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> AuditEntry:
        """
        Create a new audit entry with computed hash.
        The hash covers all fields including previous_hash,
        so any change to any field invalidates the chain.
        """
        entry_id = str(uuid.uuid4())
        ts = timestamp or datetime.now(timezone.utc)

        # Compute hash before creating immutable object
        entry_hash = cls._compute_hash(
            entry_id=entry_id,
            timestamp=ts,
            event_type=event_type,
            actor=actor,
            session_id=session_id,
            spacecraft_id=spacecraft_id,
            details=details,
            previous_hash=previous_hash,
        )

        return cls(
            entry_id=entry_id,
            timestamp=ts,
            event_type=event_type,
            actor=actor,
            session_id=session_id,
            spacecraft_id=spacecraft_id,
            details=details,
            previous_hash=previous_hash,
            entry_hash=entry_hash,
        )

    @staticmethod
    def _compute_hash(
        entry_id: str,
        timestamp: datetime,
        event_type: AuditEventType,
        actor: str,
        session_id: str | None,
        spacecraft_id: str | None,
        details: dict[str, Any],
        previous_hash: str,
    ) -> str:
        """Compute SHA-256 hash covering all entry fields."""
        content = json.dumps({
            "entry_id": entry_id,
            "timestamp": timestamp.isoformat(),
            "event_type": event_type.value,
            "actor": actor,
            "session_id": session_id,
            "spacecraft_id": spacecraft_id,
            "details": details,
            "previous_hash": previous_hash,
        }, sort_keys=True, default=str)

        return hashlib.sha256(content.encode()).hexdigest()

    def verify_self(self) -> bool:
        """Verify this entry's hash is consistent with its content."""
        expected = self._compute_hash(
            entry_id=self.entry_id,
            timestamp=self.timestamp,
            event_type=self.event_type,
            actor=self.actor,
            session_id=self.session_id,
            spacecraft_id=self.spacecraft_id,
            details=self.details,
            previous_hash=self.previous_hash,
        )
        return expected == self.entry_hash

    def to_dict(self) -> dict[str, Any]:
        """Serialize entry to dictionary for export."""
        return {
            "entry_id": self.entry_id,
            "timestamp": self.timestamp.isoformat(),
            "event_type": self.event_type.value,
            "actor": self.actor,
            "session_id": self.session_id,
            "spacecraft_id": self.spacecraft_id,
            "details": self.details,
            "previous_hash": self.previous_hash,
            "entry_hash": self.entry_hash,
            "signature": self.signature,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuditEntry:
        """Rebuild an entry from to_dict() output (e.g. a saved log line)."""
        return cls(
            entry_id=data["entry_id"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            event_type=AuditEventType(data["event_type"]),
            actor=data["actor"],
            session_id=data.get("session_id"),
            spacecraft_id=data.get("spacecraft_id"),
            details=data.get("details") or {},
            previous_hash=data["previous_hash"],
            entry_hash=data["entry_hash"],
            signature=data.get("signature"),
        )


# Genesis hash — the starting point of every chain
GENESIS_HASH = hashlib.sha256(
    f"ChronoScope-Audit-Chain-v{AUDIT_LOG_VERSION}".encode()
).hexdigest()


def _as_key_bytes(key: bytes | str | None) -> bytes | None:
    if key is None:
        return None
    key_bytes = key.encode("utf-8") if isinstance(key, str) else bytes(key)
    return key_bytes or None


class AuditLog:
    """
    Audit log built on a hash chain, with optional HMAC signing and
    optional append-only file storage (see the module docstring for
    exactly what each mode protects against).

    Args:
        log_id: identifier for this log (random if omitted).
        signing_key: secret key for HMAC-SHA256 signatures. If omitted,
            the CHRONOSCOPE_AUDIT_KEY environment variable is used; if that
            is unset too, entries are not signed.
        path: JSON-lines file to append every entry to. If the file already
            holds entries, they are loaded and verified first, and the chain
            continues from them.
    """

    def __init__(
        self,
        log_id: str | None = None,
        *,
        signing_key: bytes | str | None = None,
        path: str | Path | None = None,
    ):
        self.log_id = log_id or str(uuid.uuid4())
        self._entries: list[AuditEntry] = []
        self._current_hash = GENESIS_HASH
        self._signing_key = _as_key_bytes(
            signing_key if signing_key is not None
            else os.environ.get(AUDIT_KEY_ENV)
        )
        self._path = Path(path) if path is not None else None
        self.logger = structlog.get_logger(__name__).bind(
            log_id=self.log_id
        )
        if self._path is not None and self._path.exists():
            self._load_from_file()

    @property
    def entry_count(self) -> int:
        return len(self._entries)

    @property
    def latest_hash(self) -> str:
        return self._current_hash

    @property
    def entries(self) -> list[AuditEntry]:
        """Read-only view of all entries."""
        return list(self._entries)

    @property
    def is_signed(self) -> bool:
        """True when new entries are signed and signatures are checked."""
        return self._signing_key is not None

    @property
    def path(self) -> Path | None:
        """File the log is saved to, or None if it lives only in memory."""
        return self._path

    def _sign(self, entry_hash: str) -> str:
        assert self._signing_key is not None
        return hmac.new(
            self._signing_key, entry_hash.encode(), hashlib.sha256
        ).hexdigest()

    def _load_from_file(self) -> None:
        assert self._path is not None
        with self._path.open("r", encoding="utf-8") as fh:
            for line_no, line in enumerate(fh, start=1):
                if not line.strip():
                    continue
                try:
                    entry = AuditEntry.from_dict(json.loads(line))
                except (ValueError, KeyError, TypeError) as exc:
                    raise AuditChainBrokenError(
                        entry_id=f"line {line_no}",
                        expected_hash="a readable audit entry",
                        actual_hash=f"unreadable line ({exc})",
                    ) from exc
                self._entries.append(entry)
        if self._entries:
            self._current_hash = self._entries[-1].entry_hash
        # Refuse to continue a log that has been tampered with.
        self.verify_chain()

    def _append_to_file(self, entry: AuditEntry) -> None:
        assert self._path is not None
        self._path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry.to_dict(), sort_keys=True, default=str)
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def record(
        self,
        event_type: AuditEventType,
        actor: str,
        details: dict[str, Any],
        session_id: str | None = None,
        spacecraft_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> AuditEntry:
        """
        Record a new event in the audit log.
        Automatically chains to the previous entry, signs it if a key is
        set, and saves it to the file (if any) before it counts as recorded.
        """
        entry = AuditEntry.create(
            event_type=event_type,
            actor=actor,
            details=details,
            previous_hash=self._current_hash,
            session_id=session_id,
            spacecraft_id=spacecraft_id,
            timestamp=timestamp,
        )
        if self._signing_key is not None:
            entry = replace(entry, signature=self._sign(entry.entry_hash))

        if self._path is not None:
            self._append_to_file(entry)

        self._entries.append(entry)
        self._current_hash = entry.entry_hash

        self.logger.debug(
            "audit_entry_recorded",
            event_type=event_type.value,
            actor=actor,
            entry_id=entry.entry_id[:8],
            chain_hash=entry.entry_hash[:16],
            signed=entry.signature is not None,
        )

        return entry

    def verify_chain(self, expected_latest_hash: str | None = None) -> bool:
        """
        Verify the entire chain is intact.
        Walks every entry and checks:
        1. Each entry's previous_hash matches the hash of the entry before it
        2. Each entry's self-hash is valid
        3. If this log has a signing key: each entry's signature is valid
        4. If expected_latest_hash is given (a copy kept elsewhere): the
           chain ends there, which catches entries cut off the end

        Raises AuditChainBrokenError if tampering detected.
        Returns True if chain is fully intact.
        """
        expected_previous = GENESIS_HASH

        for entry in self._entries:
            # Check previous hash linkage
            if entry.previous_hash != expected_previous:
                raise AuditChainBrokenError(
                    entry_id=entry.entry_id,
                    expected_hash=expected_previous,
                    actual_hash=entry.previous_hash,
                )

            # Check entry self-consistency
            if not entry.verify_self():
                raise AuditChainBrokenError(
                    entry_id=entry.entry_id,
                    expected_hash="valid self-hash",
                    actual_hash="invalid — entry was modified",
                )

            # Check the signature (only possible with the key)
            if self._signing_key is not None:
                expected_sig = self._sign(entry.entry_hash)
                if not isinstance(entry.signature, str) or not hmac.compare_digest(
                    entry.signature, expected_sig
                ):
                    raise AuditChainBrokenError(
                        entry_id=entry.entry_id,
                        expected_hash="valid signature",
                        actual_hash="missing or invalid signature",
                    )

            expected_previous = entry.entry_hash

        if (
            expected_latest_hash is not None
            and expected_previous != expected_latest_hash
        ):
            raise AuditChainBrokenError(
                entry_id="end of log",
                expected_hash=expected_latest_hash,
                actual_hash=expected_previous,
            )

        self.logger.info(
            "chain_verified",
            entry_count=len(self._entries),
            latest_hash=self._current_hash[:16],
            signed=self.is_signed,
        )

        return True

    def get_entries_for_session(
        self,
        session_id: str,
    ) -> list[AuditEntry]:
        """Get all entries related to a specific session."""
        return [
            e for e in self._entries
            if e.session_id == session_id
        ]

    def get_entries_by_type(
        self,
        event_type: AuditEventType,
    ) -> list[AuditEntry]:
        """Get all entries of a specific event type."""
        return [
            e for e in self._entries
            if e.event_type == event_type
        ]

    def get_entries_by_actor(self, actor: str) -> list[AuditEntry]:
        """Get all entries by a specific actor."""
        return [
            e for e in self._entries
            if e.actor == actor
        ]

    def _chain_status(self) -> tuple[bool, str | None]:
        try:
            return self.verify_chain(), None
        except AuditChainBrokenError as e:
            return False, str(e)

    def export_json(self) -> str:
        """
        Export the complete audit log as JSON.
        Includes chain verification result.
        Anyone receiving this export can re-check the hash chain; checking
        the signatures needs the secret key.
        """
        chain_intact, chain_error = self._chain_status()

        export = {
            "log_id": self.log_id,
            "version": AUDIT_LOG_VERSION,
            "hash_algorithm": AUDIT_HASH_ALGORITHM,
            "signed": self.is_signed,
            "genesis_hash": GENESIS_HASH,
            "entry_count": self.entry_count,
            "latest_hash": self._current_hash,
            "chain_intact": chain_intact,
            "chain_error": chain_error,
            "entries": [e.to_dict() for e in self._entries],
        }

        return json.dumps(export, indent=2, default=str)

    def get_summary(self) -> dict[str, Any]:
        """Return a summary of audit log statistics."""
        event_counts: dict[str, int] = {}
        actors: set[str] = set()

        for entry in self._entries:
            key = entry.event_type.value
            event_counts[key] = event_counts.get(key, 0) + 1
            actors.add(entry.actor)

        chain_intact, _ = self._chain_status()

        return {
            "log_id": self.log_id,
            "total_entries": self.entry_count,
            "unique_actors": len(actors),
            "event_breakdown": event_counts,
            "latest_hash": self._current_hash[:16] + "...",
            "chain_intact": chain_intact,
            "signed": self.is_signed,
        }
