"""Encrypted connections (pilot/tls.py): real TLS handshakes on this computer with throwaway certificates."""

import http.server
import json
import shutil
import socket
import ssl
import threading

import pandas as pd
import pytest
import requests

from src.chronoscope.pilot import notify as nt
from src.chronoscope.pilot import sources as so
from src.chronoscope.pilot import tls
from src.chronoscope.pilot.config import PilotError, load_config
from tests.certs import KEY_PASSWORD, make
from tests.unit.test_pilot_notify import _answer

A, B = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-02")
INFLUX1 = {"results": [{"statement_id": 0, "series": [
    {"name": "eps", "columns": ["time", "volt"], "values": [[1767225600000, 7.5]]}]}]}


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    return {k: str(v) for k, v in make(tmp_path_factory.mktemp("certs")).items()}


def _server_ctx(certs, cert="server", want_client=False):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certs[f"{cert}.pem"], certs[f"{cert}.key"])
    if want_client:
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(certs["ca.pem"])
    return ctx


class _Server(http.server.ThreadingHTTPServer):
    """Answers every request with ``body`` over TLS (``ctx``) or plain HTTP, and keeps what it was sent."""

    def __init__(self, ctx, body):
        self.ctx, self.body, self.got = ctx, body, []
        super().__init__(("127.0.0.1", 0), _Handler)

    def get_request(self):
        sock, addr = self.socket.accept()
        if self.ctx is None:
            return sock, addr
        return self.ctx.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), addr

    def handle_error(self, request, client_address):
        pass  # handshakes that the client refuses are what several tests want


class _Handler(http.server.BaseHTTPRequestHandler):
    def _answer(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.server.got.append((self.command, self.path, dict(self.headers), self.rfile.read(n)))
        data = json.dumps(self.server.body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _answer

    def log_message(self, *a):
        pass


@pytest.fixture
def server(certs):
    """start(cert=..., plain=False, body=...) -> (server, https URL of it)"""
    running = []

    def start(cert="server", plain=False, body=INFLUX1):
        srv = _Server(None if plain else _server_ctx(certs, cert), body)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        running.append(srv)
        return srv, f"https://127.0.0.1:{srv.server_address[1]}"
    yield start
    for srv in running:
        srv.shutdown()
        srv.server_close()


def _influx1(url, **kw):
    return {"url": url, "version": 1, "database": "sat", "measurements": ["eps"], **kw}


# -- HTTP readers and notify targets --------------------------------------------- #

def test_influx_login_over_https_with_the_teams_own_authority(server, certs, monkeypatch):
    monkeypatch.setenv("U", "reader")
    monkeypatch.setenv("P", "pw")
    srv, url = server()
    (got,) = so.fetch_influxdb(_influx1(url, user_env="U", password_env="P", ca_file=certs["ca.pem"]), A, B)
    assert list(got["eps.volt"]) == [7.5]
    method, path, headers, _ = srv.got[0]
    assert method == "GET" and path.startswith("/query?") and headers["Authorization"].startswith("Basic ")


@pytest.mark.parametrize("ca", [None, "other-ca.pem"])
def test_a_server_certificate_from_an_unknown_authority_is_refused_and_explained(server, certs, ca):
    srv, url = server()
    src = _influx1(url, **({"ca_file": certs[ca]} if ca else {}))
    with pytest.raises(PilotError, match=r"certificate is not trusted .*set source\.ca_file"):
        list(so.fetch_influxdb(src, A, B))
    assert srv.got == []  # nothing was sent


def test_a_certificate_for_another_name_is_refused(server, certs):
    _, url = server(cert="elsewhere")
    with pytest.raises(PilotError, match="certificate is for another name"):
        list(so.fetch_influxdb(_influx1(url, ca_file=certs["ca.pem"]), A, B))


def test_https_to_a_plain_server_is_explained(server, certs):
    _, url = server(plain=True)
    with pytest.raises(PilotError, match="does not use TLS on this port"):
        list(so.fetch_influxdb(_influx1(url, ca_file=certs["ca.pem"]), A, B))


@pytest.mark.parametrize("said,means", [
    ("[SSL: WRONG_VERSION_NUMBER] wrong version number (_ssl.c:1035)", "does not use TLS on this port"),
    ("[SSL] record layer failure (_ssl.c:1018)", "does not use TLS on this port"),  # newer OpenSSL
    ("[SSL: TLSV13_ALERT_CERTIFICATE_REQUIRED] tlsv13 alert certificate required", "without a client certificate"),
    ("[SSL: SSLV3_ALERT_BAD_CERTIFICATE] sslv3 alert bad certificate", "without a client certificate"),
    ("[SSL: TLSV1_ALERT_UNKNOWN_CA] tlsv1 alert unknown ca", "without a client certificate"),
    ("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol", "TLS failed: "),
])
def test_openssl_wordings(said, means):
    assert means in tls.explain(ssl.SSLError(1, said))


def test_yamcs_with_the_teams_own_authority(server, certs):
    srv, url = server(body={"parameter": [{"generationTime": "2026-01-01T00:00:00Z",
                                            "engValue": {"type": "FLOAT", "floatValue": 1.5}}]})
    src = {"url": url, "instance": "sim", "parameters": ["/YSS/V"], "ca_file": certs["ca.pem"]}
    (got,) = so.fetch_yamcs(src, A, B)
    assert list(got["/YSS/V"]) == [1.5]


def test_notify_targets_trust_the_teams_own_authority(server, certs):
    srv, url = server(body={})
    t = {"type": "webhook", "url": url + "/hook", "ca_file": certs["ca.pem"]}
    nt.send_webhook(t, _answer(), requests.Session())
    assert srv.got[0][:2] == ("POST", "/hook")
    del t["ca_file"]
    with pytest.raises(PilotError, match=r"not trusted .*set notify webhook\.ca_file"):
        nt.send_webhook(t, _answer(), requests.Session())


def test_a_missing_ca_file_is_named():
    with pytest.raises(PilotError, match=r"source\.ca_file not found: .*nowhere\.pem"):
        so._auth({"url": "https://x", "ca_file": "/nowhere.pem"}, "Token")


# -- client certificates (PostgreSQL, Kafka, MQTT) ----------------------------------- #

@pytest.fixture
def wants_client_cert(certs):
    """A TLS server that wants a client certificate from the test authority; yields (port, names it saw)."""
    ctx = _server_ctx(certs, want_client=True)
    lsock = socket.create_server(("127.0.0.1", 0))
    seen = []

    def run():
        while True:
            try:
                c, _ = lsock.accept()
            except OSError:
                return
            try:
                with ctx.wrap_socket(c, server_side=True) as s:
                    seen.append(dict(x[0] for x in s.getpeercert()["subject"])["commonName"])
                    s.sendall(b"hello")
            except OSError:
                seen.append(None)
    threading.Thread(target=run, daemon=True).start()
    yield lsock.getsockname()[1], seen
    lsock.close()


def _hello(port, ctx):
    with socket.create_connection(("127.0.0.1", port), timeout=10) as raw:
        with ctx.wrap_socket(raw, server_hostname="127.0.0.1") as s:
            return s.recv(5)


def test_client_certificate(wants_client_cert, certs):
    port, seen = wants_client_cert
    ctx = tls.context({"ca_file": certs["ca.pem"], "cert_file": certs["client.pem"], "key_file": certs["client.key"]})
    assert _hello(port, ctx) == b"hello" and seen == ["chronoscope"]
    assert tls.probe("127.0.0.1", port, ctx) is None


def test_no_client_certificate_is_explained(wants_client_cert, certs):
    port, _ = wants_client_cert
    why = tls.probe("127.0.0.1", port, tls.context({"ca_file": certs["ca.pem"]}))
    # an alert on most systems; on Windows the server's close can arrive first as a reset
    assert "client certificate" in why and "trust" in why and "source.cert_file" in why, why


def test_a_server_that_hangs_up_after_the_handshake(certs):
    """What a refused client certificate can look like on Windows: the close arrives as a reset or an end."""
    ctx = _server_ctx(certs)
    lsock = socket.create_server(("127.0.0.1", 0))

    def run():
        while True:
            try:
                c, _ = lsock.accept()
            except OSError:
                return
            try:
                ctx.wrap_socket(c, server_side=True).close()
            except OSError:
                pass
    threading.Thread(target=run, daemon=True).start()
    try:
        port, client = lsock.getsockname()[1], tls.context({"ca_file": certs["ca.pem"]})
        assert "right after the TLS handshake" in tls.probe("127.0.0.1", port, client)
        assert "may not trust the client certificate" in tls.probe("127.0.0.1", port, client, client_cert=True)
    finally:
        lsock.close()


def test_a_server_that_waits_is_fine(certs):
    lsock = socket.create_server(("127.0.0.1", 0))
    ctx, held = _server_ctx(certs), []

    def run():
        c, _ = lsock.accept()
        held.append(ctx.wrap_socket(c, server_side=True))  # and says nothing, like Kafka and MQTT brokers
    threading.Thread(target=run, daemon=True).start()
    try:
        assert tls.probe("127.0.0.1", lsock.getsockname()[1], tls.context({"ca_file": certs["ca.pem"]})) is None
    finally:
        lsock.close()
        for h in held:
            h.close()


def test_key_with_a_passphrase(wants_client_cert, certs, monkeypatch):
    port, seen = wants_client_cert
    s = {"ca_file": certs["ca.pem"], "cert_file": certs["client.pem"], "key_file": certs["client-protected.key"]}
    with pytest.raises(PilotError, match=r"protected by a passphrase: .*source\.key_password_env"):
        tls.context(s)  # and nothing waits for someone to type it
    monkeypatch.setenv("KEY_PW", "not it")
    with pytest.raises(PilotError, match="wrong passphrase in KEY_PW"):
        tls.context({**s, "key_password_env": "KEY_PW"})
    monkeypatch.setenv("KEY_PW", KEY_PASSWORD)
    assert _hello(port, tls.context({**s, "key_password_env": "KEY_PW"})) == b"hello"


@pytest.mark.parametrize("settings,msg", [
    ({"cert_file": "server.pem", "key_file": "client.key"}, "the key does not belong to the certificate"),
    ({"cert_file": "client.key", "key_file": "client.key"}, "not a PEM certificate and key"),
    ({"ca_file": "client.key"}, r"source\.ca_file .* cannot be used .*PEM"),
    ({"cert_file": "missing.pem"}, r"source\.cert_file not found"),
])
def test_certificate_mistakes(certs, settings, msg):
    with pytest.raises(PilotError, match=msg):
        tls.context({k: certs.get(v, "/no/" + v) for k, v in settings.items()})


def test_a_tls_error_is_found_inside_library_errors(server, certs):
    _, url = server()
    with pytest.raises(ssl.SSLCertVerificationError) as caught:
        _hello(int(url.rsplit(":", 1)[1]), ssl.create_default_context(cafile=certs["other-ca.pem"]))

    class InterfaceError(Exception):  # how pg8000 wraps it
        pass
    wrapped = InterfaceError("communication error", caught.value)
    assert "certificate is not trusted" in tls.explain(wrapped)
    assert tls.explain(InterfaceError("password authentication failed")) is None


# -- mapping file ------------------------------------------------------------------ #

def test_certificate_paths_are_relative_to_the_mapping_file(tmp_path, certs, monkeypatch):
    ops = tmp_path / "ops"
    (ops / "certs").mkdir(parents=True)
    for name in ("ca.pem", "client.pem", "client.key"):
        shutil.copy(certs[name], ops / "certs" / name)
    (ops / "sat.yaml").write_text(
        "source: {type: mqtt, host: b, topics: [x], tls: true, ca_file: certs/ca.pem, cert_file: certs/client.pem,"
        " key_file: certs/client.key}\nnotify:\n  - {type: webhook, url: 'https://h/x', ca_file: certs/ca.pem}\n")
    monkeypatch.chdir(tmp_path)  # somewhere else
    c = load_config(ops / "sat.yaml")
    here = (ops / "certs").resolve()
    assert c.source["ca_file"] == str(here / "ca.pem") and c.source["key_file"] == str(here / "client.key")
    assert c.notify[0]["ca_file"] == str(here / "ca.pem")
    tls.context(c.source)  # loads


@pytest.mark.parametrize("text,msg", [
    ("source: {type: mqtt, host: b, topics: [x], tls: true, key_file: k.pem}", "key_file needs source.cert_file"),
    ("source: {type: mqtt, host: b, topics: [x], tls: true, key_password_env: K}", "but there is no source.cert_file"),
    ("source: {type: mqtt, host: b, topics: [x], ca_file: ca.pem}", "not encrypted: set tls: true"),
    ("source: {type: kafka, servers: [a:9093], topics: [x], tls: false, cert_file: c.pem}", "set tls: true"),
    ("source: {type: influxdb, url: 'http://i:8086', org: o, bucket: b, measurements: [m], start: 2026-01-01, "
     "ca_file: ca.pem}", "use an https:// address"),
    ("source: {type: influxdb, url: 'https://i', org: o, bucket: b, measurements: [m], start: 2026-01-01, "
     "cert_file: c.pem}", "unknown setting in source: cert_file"),
    ("source: {type: csv, path: t.csv, time_column: t}\nnotify:\n  - {type: email, host: h, from: a@x, to: b@x, "
     "tls: none, ca_file: ca.pem}", r"notify\[0\] .*set tls: starttls or ssl"),
])
def test_mapping_file_mistakes(tmp_path, text, msg):
    p = tmp_path / "c.yaml"
    p.write_text(text)
    with pytest.raises(PilotError, match=msg):
        load_config(p)
