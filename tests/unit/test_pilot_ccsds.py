"""CCSDS packets decoded with an XTCE file (pilot/ccsds.py).

Packets are built here bit by bit, separately from the decoder, so a shared mistake is unlikely.
The check against real NASA packets and an independent decoder is scripts/validate_ccsds.py (EXP-019).
"""

import struct
from pathlib import Path

import pandas as pd
import pytest

from src.chronoscope.pilot.ccsds import Definition, Skip, read_packets, split_packets
from src.chronoscope.pilot.config import PilotError, load_config
from src.chronoscope.pilot.sources import ingest
from src.chronoscope.pilot.store import Store

XTCE = Path(__file__).parent / "data" / "testsat.xtce.xml"
EPOCH = pd.Timestamp("2000-01-01T12:00:00")


class Bits:
    def __init__(self):
        self.s = ""

    def add(self, value, n):
        self.s += format(value & ((1 << n) - 1), f"0{n}b")
        return self

    def raw(self, b: bytes):
        return self.add(int.from_bytes(b, "big"), 8 * len(b))

    def bytes(self):
        assert len(self.s) % 8 == 0
        return int(self.s, 2).to_bytes(len(self.s) // 8, "big")


def packet(apid, body: Bits, coarse=1000, fine=32768, sec=1, seq=0, version=0):
    b = Bits().add(coarse, 32).add(fine, 16) if sec else Bits()
    payload = b.s + body.s
    assert len(payload) % 8 == 0
    n = len(payload) // 8
    head = Bits().add(version, 3).add(0, 1).add(sec, 1).add(apid, 11).add(3, 2).add(seq, 14).add(n - 1, 16)
    head.s += payload
    return head.bytes()


def power(volt_raw=500, gyro=-5, temp_raw=150, mode=1, heater=1, **kw):
    body = Bits().add(volt_raw, 12).add(gyro, 12).add(temp_raw, 8).add(mode, 4).add(heater, 4)
    return packet(100, body, **kw)


def adcs(**kw):
    body = (Bits().raw(struct.pack(">f", 12.5)).add(0x85, 8).raw(struct.pack("<H", 0x1234))
            .raw(struct.pack("<d", -7000.25)).raw(b"FW1\0").add(0xBEEF, 16).add(0, 16).add(0x2A, 8))
    return packet(200, body, **kw)


@pytest.fixture(scope="module")
def d():
    return Definition(XTCE)


def test_root_found_and_units_read(d):
    assert d.root == "Primary"
    assert d.params["batt_v"].unit == "V" and d.params["batt_t"].unit == "degC"


def test_power_packet(d):
    raw, eng, leaf, header = d.decode(power())
    assert leaf == "Power"
    assert raw["APID"] == 100 and raw["COARSE"] == 1000 and raw["FINE"] == 32768
    assert eng["batt_v"] == pytest.approx(0.5 + 0.01 * 500)          # polynomial
    assert raw["gyro_x"] == -5 and eng["gyro_x"] == -5                # two's complement, 12 bits
    assert eng["batt_t"] == pytest.approx(-40 + 50 * 150 / 100 - 0)   # spline: 150 -> 35
    assert eng["mode"] == "NOMINAL" and eng["heater"] == "ON"
    assert {"APID", "SEQ_CTR", "PKT_LEN"} <= header and "COARSE" in header  # abstract parents only
    assert "batt_v" not in header


def test_enum_range_unknown_and_off(d):
    assert d.decode(power(mode=3, heater=0))[1]["mode"] == "SCIENCE"
    _, eng, _, _ = d.decode(power(mode=9, heater=0))
    assert eng["mode"] == "UNKNOWN(9)" and eng["heater"] == "OFF"


def test_spline_outside_points_is_nan(d):
    import math
    assert math.isnan(d.decode(power(temp_raw=250))[1]["batt_t"])


def test_adcs_packet(d):
    raw, eng, leaf, _ = d.decode(adcs())
    assert leaf == "Adcs"
    assert eng["sun_angle"] == 12.5
    assert raw["offset_sm"] == -5                    # sign-magnitude 0x85
    assert raw["counter_le"] == 0x1234               # little-endian
    assert eng["pos_x"] == -7000.25                  # little-endian float64
    assert eng["sw_name"] == "FW1"
    assert "spare" not in eng                        # binary: skipped, not a channel
    assert raw["late_byte"] == 0x2A                  # 16-bit gap from LocationInContainerInBits


def test_unsupported_container_is_skipped_not_guessed(d):
    with pytest.raises(Skip, match="Repeating"):
        d.decode(packet(300, Bits().add(2, 8).add(1, 8).add(2, 8)))


def test_no_matching_child_stops_at_parent(d):
    raw, eng, leaf, _ = d.decode(packet(999, Bits()))
    assert leaf == "WithTime" and raw["APID"] == 999


def test_short_packet(d):
    p = bytearray(power())
    p = bytes(p[:-2])
    p = p[:4] + (len(p) - 7).to_bytes(2, "big") + p[6:]
    with pytest.raises(Skip, match="shorter"):
        d.decode(p)


def test_split_packets_with_prefix_and_garbage():
    a, b = power(seq=1), adcs(seq=2)
    assert [p for _, p in split_packets(a + b)] == [a, b]
    assert [p for _, p in split_packets(b"\xAA" * 4 + a + b"\xBB" * 4 + b, prefix=4)] == [a, b]
    with pytest.raises(Skip, match="version"):
        list(split_packets(a + packet(100, Bits(), version=1)))
    with pytest.raises(Skip, match="cut short"):
        list(split_packets(a + b[:-1]))


def test_entities_are_not_expanded(tmp_path):
    x = tmp_path / "evil.xml"
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET")
    x.write_text(f'<?xml version="1.0"?><!DOCTYPE s [<!ENTITY e SYSTEM "file://{secret}">]>'
                 '<SpaceSystem name="&e;"><TelemetryMetaData><ContainerSet>'
                 '<SequenceContainer name="&e;"><EntryList/></SequenceContainer></ContainerSet>'
                 '</TelemetryMetaData></SpaceSystem>')
    try:
        d = Definition(x, root=None)
        assert all("TOPSECRET" not in n for n in d.containers)
    except PilotError as e:
        assert "TOPSECRET" not in str(e)


def test_bad_xtce_is_explained(tmp_path):
    with pytest.raises(PilotError, match="not found"):
        Definition(tmp_path / "none.xml")
    (tmp_path / "x.xml").write_text("<nope")
    with pytest.raises(PilotError, match="not valid XML"):
        Definition(tmp_path / "x.xml")
    with pytest.raises(PilotError, match="no container"):
        Definition(XTCE, root="Nope")


def _config(tmp_path, extra=""):
    (tmp_path / "pk").mkdir(exist_ok=True)
    cfg = tmp_path / "sat.yaml"
    cfg.write_text(f"""
name: TestSat
source:
  type: ccsds
  path: pk
  xtce: {XTCE}
  time: {{epoch: 2000-01-01T12:00:00Z, parts: {{COARSE: 1, FINE: 0.0000152587890625}}}}
{extra}""")
    return cfg


def test_config_checks(tmp_path):
    load_config(_config(tmp_path))
    bad = tmp_path / "b.yaml"
    bad.write_text(f"source: {{type: ccsds, path: pk, xtce: {XTCE}, time: {{epoch: 2000-01-01}}}}")
    with pytest.raises(PilotError, match="parts"):
        load_config(bad)
    bad.write_text(f"source: {{type: ccsds, path: pk, xtce: {XTCE}, time: {{epoch: 2000-01-01, parts: {{A: x}}}}}}")
    with pytest.raises(PilotError, match="seconds per count"):
        load_config(bad)


def test_read_packets_times_channels_and_skips(tmp_path):
    cfg = load_config(_config(tmp_path))
    f = tmp_path / "pk" / "pass1.bin"
    f.write_bytes(power(coarse=10, fine=32768, seq=1) + power(coarse=11, fine=0, volt_raw=600, seq=2)
                  + packet(300, Bits().add(0, 8)) + packet(100, Bits(), sec=0))
    batch, skipped, why = read_packets(f, cfg)
    assert skipped == 2 and len(why) == 2
    v = batch["batt_v"]
    assert list(v.index) == [EPOCH + pd.Timedelta(seconds=10.5), EPOCH + pd.Timedelta(seconds=11)]
    assert list(v) == pytest.approx([5.5, 6.5])
    assert "APID" not in batch and "COARSE" not in batch     # header and time are not channels
    assert set(batch["mode"]) == {"NOMINAL"}


def test_ingest_end_to_end(tmp_path):
    cfg = load_config(_config(tmp_path, "channels: {exclude: [gyro_x], units: {batt_v: volt}}"))
    (tmp_path / "pk" / "a").write_bytes(b"".join(power(coarse=100 + i, volt_raw=500 + i, seq=i) for i in range(50)))
    (tmp_path / "pk" / "b.dat").write_bytes(adcs(coarse=500))
    store = Store(tmp_path / "store", create=True)
    out = ingest(cfg, store, log=lambda *_: None)
    assert out["files"] == 2 and out["dropped_rows"] == 0
    assert "gyro_x" not in store.channels and {"batt_v", "mode", "sun_angle", "pos_x"} <= set(store.channels)
    assert store.meta["units"]["batt_v"] == "volt" and store.meta["units"]["batt_t"] == "degC"
    kind, s = store.load("batt_v")
    assert kind == "numeric" and len(s) == 50
    assert store.load("mode")[0] == "status"
    assert ingest(cfg, store, log=lambda *_: None)["files"] == 0  # unchanged files are not read again


def test_agrees_with_space_packet_parser_on_calibrators_and_enums(d, tmp_path):
    """Independent decoder (LASP, BSD-3), when installed; the CI ccsds job installs it."""
    pytest.importorskip("space_packet_parser")
    from space_packet_parser.xtce.definitions import XtcePacketDefinition

    x = tmp_path / "t.xml"  # it does not read sign-magnitude, which the Power packet does not use
    x.write_text(XTCE.read_text().replace('encoding="signMagnitude"', 'encoding="twosComplement"'))
    theirs = XtcePacketDefinition.from_xtce(x)
    for p in (power(), power(volt_raw=4095, gyro=-2048, temp_raw=37, mode=2, heater=0), power(temp_raw=0)):
        t = theirs.parse_bytes(p, root_container_name="Primary")
        raw, eng, _, _ = d.decode(p)
        for n in ("batt_v", "gyro_x", "batt_t", "mode", "heater"):
            assert t[n].raw_value == raw[n], n
            mine = eng[n]
            if n == "heater":  # it gives True/False; we keep the XTCE's own words for them
                assert bool(t[n]) == (mine == "ON")
                continue
            assert (str(t[n]) == mine) if isinstance(mine, str) else float(t[n]) == pytest.approx(mine), n
