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

``Server`` is the other side: the team's certificate for ChronoScope's own web page (``pilot listen --tls-cert``).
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


def _validity(cert: Path) -> tuple[int, int] | None:
    """From when until when the file's first certificate is valid, or None if this Python cannot say."""
    try:
        c = ssl._ssl._test_decode_cert(str(cert))  # the only reader in the standard library; it needs no trusted authority
        return ssl.cert_time_to_seconds(c["notBefore"]), ssl.cert_time_to_seconds(c["notAfter"])
    except (AttributeError, KeyError, ValueError, OSError):
        return None


class Server:
    """
    The TLS context of ``pilot listen``, from a certificate (PEM, with the certificates between it and the authority) and its key.

    ``refresh`` takes over renewed files without a restart: connections from then on get the new certificate, open ones go on.
    Files that cannot be used, such as a certificate that was copied before its key, leave the old one in place.
    """

    def __init__(self, cert: str | Path, key: str | Path, password: str | None = None, name: str = "--tls"):
        self.cert, self.key, self.password, self.name = Path(cert), Path(key), password, name
        self.valid: tuple[int, int] | None = None  # from and until, seconds since 1970, of the certificate in use
        self.seen = self._stamp()
        self.now = self._make()
        self.context = self._make()  # the one that the web server holds: it passes each connection on to ``now``
        self.context.sni_callback = self._pick

    def _stamp(self) -> tuple:
        try:
            return tuple((s.st_mtime_ns, s.st_size, s.st_ino) for s in (self.cert.stat(), self.key.stat()))
        except OSError:
            return ()

    def _pick(self, connection, _name, _context) -> None:
        connection.context = self.now

    def _make(self) -> ssl.SSLContext:
        for path, what in ((self.cert, "certificate"), (self.key, "key")):
            if not path.is_file():
                raise PilotError(f"{self.name}: no {what} file at {path}")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2

        def ask():
            raise _NeedsPassphrase
        try:
            ctx.load_cert_chain(self.cert, self.key, password=self.password or ask)
        except _NeedsPassphrase:
            raise PilotError(f"{self.name}: {self.key} is protected by a passphrase: put it in the environment variable "
                             "CHRONOSCOPE_TLS_KEY_PASSWORD") from None
        except (ssl.SSLError, OSError) as e:
            why = "the key does not belong to the certificate" if "KEY_VALUES_MISMATCH" in str(e) else (
                f"{_short(e)}; both must be PEM files, readable by this account" + (", and the passphrase right" if self.password else ""))
            raise PilotError(f"{self.name}: cannot use {self.cert} with {self.key}: {why}") from None
        self.valid = _validity(self.cert)
        return ctx

    def refresh(self) -> str | None:
        """Take over changed files; what happened, or None if nothing changed."""
        stamp = self._stamp()
        if stamp == self.seen:
            return None
        self.seen = stamp
        try:
            self.now = self._make()
        except PilotError as e:
            return f"the changed certificate is not used, the old one stays: {e}"
        return f"took over the changed certificate {self.cert}"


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
