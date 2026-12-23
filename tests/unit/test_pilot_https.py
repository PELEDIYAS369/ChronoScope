"""The pilot web page over https: the team's certificate, its renewal without a restart, and clear errors."""

import shutil
import socket
import ssl
import threading
import time

import pytest

pytest.importorskip("cryptography")

from src.chronoscope.pilot import alarms as al  # noqa: E402
from src.chronoscope.pilot.config import PilotError  # noqa: E402
from src.chronoscope.pilot.store import Store  # noqa: E402
from src.chronoscope.pilot.tls import Server  # noqa: E402
from tests import certs  # noqa: E402

TOKEN = "0123456789abcdef-secret"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in (al.CERT_ENV, al.KEY_ENV, al.KEY_PASSWORD_ENV, "CHRONOSCOPE_HOST", al.READ_TOKEN_ENV):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv(al.TOKEN_ENV, TOKEN)


@pytest.fixture
def files(tmp_path):
    return certs.make(tmp_path / "certs")


def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def serve(tmp_path, monkeypatch):
    """Runs the real listener in a thread, as ``pilot listen`` does, and stops it afterwards."""
    import uvicorn

    servers, threads = [], []

    class Kept(uvicorn.Server):
        def __init__(self, config):
            super().__init__(config)
            servers.append(self)

    monkeypatch.setattr(uvicorn, "Server", Kept)

    def start(tls=None, log=print):
        port = _port()
        t = threading.Thread(target=al.listen, args=(Store(tmp_path / "store", create=True), "127.0.0.1", port),
                             kwargs={"tls": tls, "log": log}, daemon=True)
        t.start()
        threads.append(t)
        end = time.monotonic() + 20
        while not (servers and servers[-1].started):
            assert time.monotonic() < end and t.is_alive(), "the listener did not start"
            time.sleep(0.02)
        return port

    yield start
    for s in servers:
        s.should_exit = True
    for t in threads:
        t.join(10)


def _ask(port, ca=None, name="localhost"):
    """GET / : the first line of the answer and the certificate the server showed (DER)."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as raw:
        s = ssl.create_default_context(cafile=ca).wrap_socket(raw, server_hostname=name) if ca else raw
        with s:
            shown = s.getpeercert(binary_form=True) if ca else None
            s.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            return s.recv(4096).split(b"\r\n")[0], shown


@pytest.mark.parametrize("name", ["localhost", "127.0.0.1"])  # a client that connects by address sends no name
def test_https_with_the_teams_certificate_and_a_renewal_without_a_restart(serve, files, tmp_path, monkeypatch, name):
    monkeypatch.setattr(al, "RENEWED", 0.05)
    said = []
    port = serve(Server(files["server.pem"], files["server.key"]), said.append)
    first, old = _ask(port, files["ca.pem"], name)
    assert first == b"HTTP/1.1 200 OK"
    with pytest.raises((OSError, AssertionError)):  # http gets no answer
        assert _ask(port)[0].startswith(b"HTTP")

    new = certs.make(tmp_path / "new")
    shutil.copy(new["server.pem"], files["server.pem"])  # the key follows a moment later
    end = time.monotonic() + 10
    while not any("old one stays" in x for x in said):
        assert time.monotonic() < end
        time.sleep(0.02)
    assert _ask(port, files["ca.pem"], name)[1] == old
    shutil.copy(new["server.key"], files["server.key"])
    while not any("took over" in x for x in said):
        assert time.monotonic() < end
        time.sleep(0.02)
    first, shown = _ask(port, new["ca.pem"], name)
    assert first == b"HTTP/1.1 200 OK" and shown != old


def test_http_stays_the_default(serve):
    assert al.server_tls() is None
    said = []
    assert _ask(serve(log=said.append))[0] == b"HTTP/1.1 200 OK" and said == []


def test_old_tls_versions_are_refused(files):
    assert Server(files["server.pem"], files["server.key"]).context.minimum_version == ssl.TLSVersion.TLSv1_2


def test_the_environment_names_the_files(files, monkeypatch):
    monkeypatch.setenv(al.CERT_ENV, str(files["client.pem"]))
    with pytest.raises(PilotError, match="both"):
        al.server_tls()
    monkeypatch.setenv(al.KEY_ENV, str(files["client-protected.key"]))
    with pytest.raises(PilotError, match=al.KEY_PASSWORD_ENV):
        al.server_tls()
    monkeypatch.setenv(al.KEY_PASSWORD_ENV, "wrong")
    with pytest.raises(PilotError, match="passphrase right"):
        al.server_tls()
    monkeypatch.setenv(al.KEY_PASSWORD_ENV, certs.KEY_PASSWORD)
    assert al.server_tls().cert == files["client.pem"]
    assert al.server_tls(files["server.pem"], files["server.key"]).cert == files["server.pem"]  # options come first


def test_files_that_cannot_be_used(files, tmp_path):
    with pytest.raises(PilotError, match="no certificate file"):
        Server(tmp_path / "none.pem", files["server.key"])
    with pytest.raises(PilotError, match="no key file"):
        Server(files["server.pem"], tmp_path / "none.key")
    with pytest.raises(PilotError, match="does not belong"):
        Server(files["server.pem"], files["elsewhere.key"])
    (tmp_path / "text.pem").write_text("hello")
    with pytest.raises(PilotError, match="PEM"):
        Server(tmp_path / "text.pem", files["server.key"])


def test_the_files_may_vanish_for_a_moment(files):
    s = Server(files["server.pem"], files["server.key"])
    assert s.valid is not None and 25 * 86400 < s.valid[1] - time.time() < 31 * 86400
    assert s.refresh() is None
    before, kept = s.now, files["server.pem"].read_bytes()
    files["server.pem"].unlink()
    assert "old one stays" in s.refresh() and s.now is before
    assert s.refresh() is None  # said once
    files["server.pem"].write_bytes(kept)
    assert "took over" in s.refresh() and s.now is not before


def test_the_command_takes_the_address_and_the_certificate(tmp_path, files, monkeypatch, capsys):
    from src.chronoscope.cli import main

    calls = []
    monkeypatch.setattr(al, "listen", lambda store, host, port, fleet, origins, tls, **_: calls.append((host, tls)))
    base = ["pilot", "listen", "--store", str(tmp_path / "store")]
    Store(tmp_path / "store", create=True).save()
    main(base)
    assert calls.pop() == ("127.0.0.1", None) and "http://127.0.0.1:8787/" in capsys.readouterr().out
    monkeypatch.setenv("CHRONOSCOPE_HOST", "0.0.0.0")
    main([*base, "--tls-cert", str(files["server.pem"]), "--tls-key", str(files["server.key"])])
    host, tls = calls.pop()
    assert host == "0.0.0.0" and tls.cert == files["server.pem"] and "https://0.0.0.0:8787/" in capsys.readouterr().out


def test_a_warning_when_others_can_reach_it_over_http(tmp_path, monkeypatch):
    import uvicorn

    class Stopped:
        started = True

        def __init__(self, config):
            pass

        def run(self):
            pass

    monkeypatch.setattr(uvicorn, "Server", Stopped)
    said = []
    al.listen(Store(tmp_path / "s", create=True), "0.0.0.0", 1, log=said.append)
    assert len(said) == 1 and "unencrypted" in said[0]
