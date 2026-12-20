"""
Encrypted connections to the team's servers: which certificate authorities to trust, ChronoScope's own
client certificate, and error messages that say what to change.

    source: {type: influxdb, url: https://influx.ops.local:8086, ca_file: certs/ops-ca.pem, ...}
    source: {type: kafka, servers: [kafka.ops.local:9093], tls: true, ca_file: certs/ops-ca.pem,
             cert_file: certs/chronoscope.pem, key_file: certs/chronoscope.key, key_password_env: KEY_PASSWORD}

ca_file is the certificate (PEM) of the authority that signed the server's certificate, for teams that run
their own; it replaces the computer's list of trusted authorities for that connection. cert_file and
key_file (PostgreSQL, Kafka, MQTT) log ChronoScope in with a client certificate; key_password_env names the
environment variable that holds the key's passphrase, if it has one. Paths are relative to the mapping file.
The server's certificate and name are always checked; no setting turns that off.
"""

from __future__ import annotations

import os
import socket
import ssl
from pathlib import Path

from src.chronoscope.pilot.config import PilotError

FILES = ("ca_file", "cert_file", "key_file")
HOSTNAME_MISMATCH, IP_MISMATCH, EXPIRED = 62, 64, 10  # OpenSSL X509_V_ERR_* codes


class _NeedsPassphrase(Exception):
    pass


def _file(s: dict, key: str, where: str) -> str | None:
    if s.get(key) is None:
        return None
    if not Path(s[key]).is_file():
        raise PilotError(f"{where}.{key} not found: {s[key]}")
    return str(s[key])


def _secret(s: dict, key: str, where: str) -> str | None:
    if not s.get(key):
        return None
    value = os.environ.get(str(s[key]))
    if not value:
        raise PilotError(f"environment variable {s[key]} ({where}.{key}) is not set")
    return value


def verify(s: dict, where: str = "source"):
    """The ``verify`` argument for requests: the team's authority if given, else the usual list."""
    return _file(s, "ca_file", where) or True


def context(s: dict, where: str = "source") -> ssl.SSLContext:
    """A client TLS context that checks the server's certificate and name, with the client certificate if set."""
    ca = _file(s, "ca_file", where)
    try:
        ctx = ssl.create_default_context(cafile=ca)
    except (ssl.SSLError, OSError) as e:
        raise PilotError(f"{where}.ca_file {ca} cannot be used ({_short(e)}): it must hold the authority's "
                         "certificate in PEM form (text starting with -----BEGIN CERTIFICATE-----)") from None
    cert, key = _file(s, "cert_file", where), _file(s, "key_file", where)
    if cert:
        password = _secret(s, "key_password_env", where)

        def ask():  # without this OpenSSL would wait for someone to type the passphrase
            raise _NeedsPassphrase
        try:
            ctx.load_cert_chain(cert, key, password=password or ask)
        except _NeedsPassphrase:
            raise PilotError(f"{where}.key_file is protected by a passphrase: put it in an environment variable "
                             f"and name that variable in {where}.key_password_env") from None
        except (ssl.SSLError, OSError) as e:
            if "KEY_VALUES_MISMATCH" in str(e):
                why = "the key does not belong to the certificate"
            elif password:
                why = f"wrong passphrase in {s['key_password_env']}, or not PEM files ({_short(e)})"
            else:
                why = f"not a PEM certificate and key ({_short(e)})"
            raise PilotError(f"cannot use the client certificate {where}.cert_file / key_file: {why}") from None
    return ctx


def _short(e: BaseException) -> str:
    return (getattr(e, "verify_message", None) or getattr(e, "strerror", None) or str(e))[:200]


def _tls_error(exc: BaseException | None) -> ssl.SSLError | None:
    """The TLS error inside an exception that libraries wrapped one or more times, if any."""
    seen, todo, found = set(), [exc], None
    while todo:
        x = todo.pop(0)
        if not isinstance(x, BaseException) or id(x) in seen:
            continue
        seen.add(id(x))
        if isinstance(x, ssl.SSLCertVerificationError):
            return x
        if isinstance(x, ssl.SSLError) and found is None:
            found = x
        todo += [*getattr(x, "args", ()), getattr(x, "reason", None), x.__cause__, x.__context__]
    return found


def explain(exc: BaseException, where: str = "source") -> str | None:
    """What went wrong, in words, if the failure was a TLS one; else None."""
    e = _tls_error(exc)
    if e is None:
        return None
    if isinstance(e, ssl.SSLCertVerificationError):
        msg = _short(e).rstrip(".")
        if e.verify_code in (HOSTNAME_MISMATCH, IP_MISMATCH):
            return f"the server's certificate is for another name ({msg}): connect with a name the certificate lists"
        if e.verify_code == EXPIRED:
            return f"the server's certificate has expired ({msg})"
        return (f"the server's certificate is not trusted ({msg}). If your organisation signs its own "
                f"certificates, set {where}.ca_file to its certificate authority (a PEM file)")
    text = str(e)[:200]
    up = str(e).upper().replace(" ", "_")  # OpenSSL versions word the same failure differently
    if any(k in up for k in ("CERTIFICATE_REQUIRED", "UNKNOWN_CA", "BAD_CERTIFICATE", "CERTIFICATE_UNKNOWN")):
        return (f"the server refused the connection without a client certificate it trusts ({text}): "
                f"set {where}.cert_file and {where}.key_file")
    if any(k in up for k in ("WRONG_VERSION_NUMBER", "RECORD_LAYER_FAILURE", "PACKET_LENGTH_TOO_LONG")):
        return f"the server does not use TLS on this port ({text})"
    return f"TLS failed: {text}"


def probe(host: str, port: int, ctx: ssl.SSLContext, where: str = "source", timeout: float = 10,
          client_cert: bool = False) -> str | None:
    """
    Open a TLS connection and wait a moment, to explain a failure that a library only logged (Kafka) or did not
    see (an MQTT broker that drops the connection). None if nothing went wrong at the TLS level.
    """
    try:
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as s:
                s.settimeout(1)
                try:
                    if s.recv(1):
                        return None
                except (TimeoutError, socket.timeout):
                    return None  # the server waits for the client to speak, as it should
                except ssl.SSLError as e:
                    return explain(e, where)  # with TLS 1.3 a refused client certificate shows up here
                except OSError:
                    pass
                # closed (or reset, as on Windows) right after the handshake
                if client_cert:
                    return ("the server closed the connection right after the TLS handshake: it may not trust "
                            f"the client certificate in {where}.cert_file")
                return ("the server closed the connection right after the TLS handshake, which servers do without "
                        f"a client certificate they trust: set {where}.cert_file and {where}.key_file")
    except OSError as e:
        return explain(e, where)
