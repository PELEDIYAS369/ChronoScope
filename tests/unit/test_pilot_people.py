"""Each person has their own token for the listener: it works alone, is taken back alone, and its use is noted."""

import json
import zipfile

import pandas as pd
import pytest
from starlette.testclient import TestClient

from src.chronoscope.cli import main
from src.chronoscope.pilot import people as pp
from src.chronoscope.pilot.alarms import build_app
from src.chronoscope.pilot.backup import backup
from src.chronoscope.pilot.config import PilotError
from src.chronoscope.pilot.store import Store

TOKEN, READ = "0123456789abcdef0123", "r" * 20


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def store(tmp_path):
    st = Store(tmp_path / "sat", create=True)
    st.append({"a": pd.Series([1.0, 2.0], index=pd.date_range("2026-03-01", periods=2, freq="1min"))})
    return st


@pytest.fixture
def client(store):
    return TestClient(build_app(store, TOKEN, read_token=READ))


def _ago(minutes):
    return f"{pd.Timestamp.now(tz='UTC') - pd.Timedelta(minutes=minutes):%Y-%m-%dT%H:%M:%SZ}"


def test_a_token_works_until_it_is_taken_back_and_the_others_go_on(store, client):
    asha, ben = pp.add(store.root, "Asha"), pp.add(store.root, "Ben")
    assert asha != ben
    assert all(client.get("/channels", headers=_auth(t)).status_code == 200 for t in (asha, ben, TOKEN, READ))
    assert pp.remove(store.root, "asha") == "Asha"
    assert client.get("/channels", headers=_auth(asha)).status_code == 401  # the same running listener
    assert all(client.get("/channels", headers=_auth(t)).status_code == 200 for t in (ben, TOKEN, READ))


def test_a_read_only_person_looks_but_changes_nothing(store, client):
    screen = pp.add(store.root, "Screen", read_only=True)
    assert client.get("/channels", headers=_auth(screen)).status_code == 200
    for path in ("/alarm", "/harmless", "/package", "/grafana"):
        assert client.post(path, json={"time": _ago(5)}, headers=_auth(screen)).status_code == 401
    assert not (store.root / "anomalies.jsonl").exists() and not (store.root / pp.ACTIVITY_FILE).exists()


def test_who_did_what(store, client):
    asha = pp.add(store.root, "Asha")
    assert client.post("/alarm", json={"time": _ago(300)}, headers=_auth(asha)).json()["marked"]
    assert client.post("/alarm", json={"time": _ago(300)}, headers=_auth(asha)).json()["already_marked"]  # not noted twice
    client.post("/grafana", json={"alerts": [{"status": "firing", "startsAt": _ago(10)}]}, headers=_auth(TOKEN))
    (store.root / "alerts.log").write_text("UNVALIDATED ALERT 2026-03-01 00:01:00 UTC a: unusual change, 2\n")
    body = {"time": "2026-03-01T00:01:00Z", "channel": "a"}
    assert client.post("/harmless", json=body, headers=_auth(asha)).status_code == 200
    assert client.post("/harmless", json={**body, "undo": True}, headers=_auth(asha)).status_code == 200
    got = client.get("/activity", headers=_auth(asha)).json()
    assert got["you"] == "Asha"
    assert [(r["who"], r["did"]) for r in got["activity"]] == [
        ("Asha", "took back harmless"), ("Asha", "marked harmless"), (pp.SHARED, "marked a problem"), ("Asha", "marked a problem")]
    assert client.get("/activity", headers=_auth(READ)).json() == {"you": pp.SHARED_READ, "activity": []}
    assert client.get("/activity").status_code == 401


def test_the_token_is_not_in_the_store_and_its_hash_does_not_sign_in(store, client):
    asha = pp.add(store.root, "Asha")
    text = (store.root / pp.PEOPLE_FILE).read_text()
    assert asha not in text
    assert client.get("/channels", headers=_auth(json.loads(text)["people"][0]["token_sha256"])).status_code == 401


@pytest.mark.parametrize("given", ["", "Bearer", "Bearer ", "bearer x", "Basic x", "Bearer \xe9"])
def test_other_headers_are_refused(store, client, given):
    pp.add(store.root, "Asha")
    assert client.get("/channels", headers={"Authorization": given.encode("latin-1")}).status_code == 401


@pytest.mark.parametrize("text", ["{", "[]", '{"people": [{"name": "x"}]}', '{"people": 3}'])
def test_a_damaged_file_shuts_personal_tokens_only_and_is_not_overwritten(store, client, capsys, text):
    asha = pp.add(store.root, "Asha")
    (store.root / pp.PEOPLE_FILE).write_text(text)
    res = client.get("/channels", headers=_auth(asha))
    assert res.status_code == 401 and str(store.root) not in res.text
    assert "people.json cannot be read" in capsys.readouterr().err
    assert client.get("/channels", headers=_auth(TOKEN)).status_code == 200
    with pytest.raises(PilotError):
        pp.add(store.root, "Ben")
    assert (store.root / pp.PEOPLE_FILE).read_text() == text


@pytest.mark.parametrize("name", ["", "  ", "a\x00b", "x" * 61, "Shared token", "ASHA"])
def test_names_that_are_refused(store, name):
    pp.add(store.root, "Asha")
    with pytest.raises(PilotError):
        pp.add(store.root, name)


def test_a_backup_does_not_let_a_removed_person_back_in(store, tmp_path):
    pp.add(store.root, "Asha")
    pp.note(store.root, "Asha", "marked a problem", "x")
    with zipfile.ZipFile(backup(store.root, tmp_path / "b")["path"]) as z:
        assert pp.PEOPLE_FILE not in z.namelist() and pp.ACTIVITY_FILE in z.namelist()


def test_the_command(store, client, capsys):
    run = ["pilot", "people", "--store", str(store.root)]
    assert main([*run, "--add", "Asha  Rao"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("token for Asha Rao: ")
    assert client.get("/activity", headers=_auth(out.split()[4])).json()["you"] == "Asha Rao"
    assert main([*run, "--add-read-only", "Screen"]) == 0
    capsys.readouterr()
    assert main(run) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "Asha Rao" in lines[0] and "full" in lines[0] and "read-only" in lines[1]
    assert main([*run, "--remove", "asha rao"]) == 0
    assert "Asha Rao can no longer sign in" in capsys.readouterr().out
    assert main([*run, "--remove", "nobody"]) != 0
