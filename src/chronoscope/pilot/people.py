# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
A token for each person who uses ``pilot listen``, and a log of what each of them did.

``pilot people --add`` makes a random token and shows it once; the store keeps only its SHA-256 (people.json), which is
of no use for signing in. The listener reads people.json at every request, so removing a person works at once and nobody
else needs a new token. The two tokens in environment variables keep working, for Grafana and other systems.

activity.jsonl has one line for each problem marked, alert answered or package made through the listener, with the name
that the token belongs to. It shows who did what to colleagues of good will; whoever can write to the store folder can
change it, so it is not evidence.

people.json is left out of backups: an old one would let a person who was removed since back in.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from pathlib import Path

from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.sources import now
from src.chronoscope.pilot.state import append_line, read_lines, when_free, write_json

PEOPLE_FILE = "people.json"
ACTIVITY_FILE = "activity.jsonl"
MAX_NAME = 60
SHARED, SHARED_READ = "shared token", "shared read-only token"  # how the log names the environment variables' tokens


@dataclass(frozen=True)
class Person:
    name: str
    token_sha256: str
    read_only: bool
    added: str


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()  # no salt or slow hash needed: tokens are 256 random bits


def people(root) -> list[Person]:
    """Everyone who has a token. A file that cannot be read is an error: it must never look like an empty list."""
    path = Path(root) / PEOPLE_FILE
    try:
        rows = json.loads(when_free(lambda: path.read_text(encoding="utf-8")))["people"]
        return [Person(str(r["name"]), str(r["token_sha256"]), r["read_only"] is not False, str(r["added"])) for r in rows]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise PilotError(f"{path} cannot be read ({type(e).__name__}: {e}); until it is repaired or deleted no personal token "
                         "works") from None


def _save(root, rows: list[Person]) -> None:
    write_json(Path(root) / PEOPLE_FILE, {"people": [vars(p) for p in rows]})


def add(root, name: str, read_only: bool = False) -> str:
    """Give the person a token and return it. It is not kept, so this is the only time it can be shown."""
    name, rows = " ".join(name.split()), people(root)
    if not name or len(name) > MAX_NAME or not name.isprintable():
        raise PilotError(f"a name needs 1 to {MAX_NAME} printable characters")
    if name.casefold() in (SHARED, SHARED_READ):
        raise PilotError(f"{name!r} is what the log calls the token in the environment variable; choose another name")
    if any(p.name.casefold() == name.casefold() for p in rows):
        raise PilotError(f"{name} already has a token; for a new one, remove {name} first")
    token = secrets.token_urlsafe(32)
    _save(root, rows + [Person(name, _hash(token), read_only, f"{now():%Y-%m-%dT%H:%M:%SZ}")])
    return token


def remove(root, name: str) -> str:
    """Take the person's token back; the name as it was stored."""
    name, rows = " ".join(name.split()).casefold(), people(root)
    gone = [p.name for p in rows if p.name.casefold() == name]
    if not gone:
        raise PilotError("nobody of that name has a token" + (f"; there are: {', '.join(p.name for p in rows)}" if rows else ""))
    _save(root, [p for p in rows if p.name.casefold() != name])
    return gone[0]


def find(root, token: str) -> Person | None:
    """Whose token it is."""
    given, found = _hash(token), None
    for p in people(root):
        if hmac.compare_digest(given.encode(), p.token_sha256.encode()):
            found = p
    return found


def note(root, name: str, did: str, about: str) -> None:
    """Add a line to the log."""
    append_line(Path(root) / ACTIVITY_FILE, json.dumps({"at": f"{now():%Y-%m-%dT%H:%M:%SZ}", "who": name, "did": did, "about": about}))


def activity(root, limit: int = 50) -> list[dict]:
    """The newest lines of the log, newest first."""
    rows, _bad = read_lines(Path(root) / ACTIVITY_FILE, lambda r: {k: str(r[k]) for k in ("at", "who", "did", "about")})
    return rows[::-1][:limit]
