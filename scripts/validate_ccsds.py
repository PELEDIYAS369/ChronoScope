"""
Check ChronoScope's CCSDS/XTCE decoder against LASP's space_packet_parser (BSD-3, an independent
implementation) on real packets that ship with it: NASA CTIM (a 6U CubeSat) and JPSS-1 geolocation.

    git clone --depth 1 https://github.com/lasp/space_packet_parser /tmp/spp
    pip install space_packet_parser==6.2.0
    python scripts/validate_ccsds.py /tmp/spp/tests/test_data

Every field of every packet must agree, raw and engineering value. Exit code 1 on any difference.
"""

from __future__ import annotations

import math
import sys
import warnings
from pathlib import Path

from space_packet_parser import generators
from space_packet_parser.xtce import definitions

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.chronoscope.pilot.ccsds import Definition, split_packets  # noqa: E402

CASES = [("CTIM", "ctim/ctim_xtce_v1.xml", "ctim/ccsds_2021_155_14_39_51", "CCSDSTelemetryPacket"),
         ("JPSS-1", "jpss/jpss1_geolocation_xtce_v1.xml", "jpss/J01_G011_LZ_2021-04-09T00-00-00Z_V01.DAT1",
          "CCSDSPacket")]


def same(a, b) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        return (math.isnan(float(a)) and math.isnan(float(b))) or float(a) == float(b)
    return a == b


def main(data: Path) -> int:
    bad_total = 0
    warnings.simplefilter("ignore")
    for label, xtce, packets, root in CASES:
        theirs = definitions.XtcePacketDefinition.from_xtce(data / xtce)
        ours = Definition(data / xtce, root)
        raw_bytes = (data / packets).read_bytes()
        with open(data / packets, "rb") as fh:
            their_packets = [theirs.parse_bytes(b, root_container_name=root) for b in generators.ccsds_generator(fh)]
        our_packets = [ours.decode(p) for _, p in split_packets(raw_bytes)]
        fields = bad = 0
        if len(their_packets) != len(our_packets):
            print(f"{label}: packet count differs: {len(their_packets)} vs {len(our_packets)}")
            bad += 1
        for i, (t, (raw, eng, _, _)) in enumerate(zip(their_packets, our_packets)):
            names = set(t) - {"_spp_header"}
            if set(raw) != {n for n in names}:
                print(f"{label} packet {i}: fields differ: {sorted(set(raw) ^ names)[:5]}")
                bad += 1
                continue
            for n in names:
                fields += 1
                tv = t[n]
                traw = getattr(tv, "raw_value", tv)
                if not same(traw, raw[n]) or not same(type(eng[n])(tv) if not isinstance(eng[n], str) else str(tv),
                                                       eng[n]):
                    if bad < 10:
                        print(f"{label} packet {i} {n}: theirs raw={traw!r} eng={tv!r}, ours raw={raw[n]!r} eng={eng[n]!r}")
                    bad += 1
        print(f"{label}: {len(our_packets):,} packets, {fields:,} field values compared, {bad} differences")
        bad_total += bad
    return 1 if bad_total else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
