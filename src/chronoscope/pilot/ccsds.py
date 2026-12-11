"""
Raw CCSDS space packets, decoded with the team's own XTCE file, into ChronoScope's telemetry form.

    source:
      type: ccsds
      path: packets/            # a file, a folder (every file in it), or a pattern
      xtce: mysat.xml           # the team's XTCE packet definition (1.1 or 1.2, any namespace)
      time:                     # packet time = epoch + sum(raw value x seconds per count) - leap_seconds
        epoch: 2000-01-01T12:00:00Z
        parts: {SHCOARSE: 1, SHFINE: 0.0000152587890625}
        leap_seconds: 0
      root: CCSDSTelemetryPacket    # optional: the container a packet starts with
      frame_prefix: 0               # optional: bytes to skip before each packet (a ground-station header)
      keep_header: false            # optional: also keep fields of abstract containers (APID, counters)

What is read (and checked against LASP's space_packet_parser on NASA CTIM and JPSS-1 packets, see
docs/EXPERIMENTS.md EXP-019): SequenceContainer with BaseContainer and RestrictionCriteria (Comparison,
ComparisonList), ParameterRefEntry, ContainerRefEntry, fixed LocationInContainerInBits (previousEntry,
or containerStart in a container without a base); Integer, Float,
Enumerated, Boolean, fixed-size String and Binary types; unsigned, two's-complement, sign-magnitude and
ones'-complement integers, IEEE 754 floats, either byte order; Polynomial and Spline calibrators.

What is NOT read, and said so per packet: repeat/array/indirect entries, include conditions, sizes that
depend on another parameter, containerEnd/nextEntry locations, containerStart inside an inherited
container (tools disagree on its meaning), MIL-STD-1750A floats, math-operation calibrators. Context calibrators are
ignored (the default calibrator is used) with a note. Packets of a container that needs one of these are
skipped and counted, never decoded wrongly.

The XTCE file is parsed without fetching anything and without expanding entities.
"""

from __future__ import annotations

import math
import struct
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from lxml import etree

from src.chronoscope.pilot.config import PilotConfig, PilotError, utc

HEADER = 6  # bytes in the CCSDS primary header
_OPS = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
        "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}
_OP_WORDS = {"&lt;": "<", "&lt;=": "<=", "&gt;": ">", "&gt;=": ">="}


class Skip(Exception):
    """This packet cannot be decoded; the message says why."""


def _name(el) -> str:
    return etree.QName(el).localname


def _kids(el, *names):
    return [c for c in el if isinstance(c.tag, str) and _name(c) in names]


def _kid(el, name):
    k = _kids(el, name)
    return k[0] if k else None


def _find(el, name):
    """First descendant with this local name."""
    for c in el.iter():
        if isinstance(c.tag, str) and _name(c) == name:
            return c
    return None


def _short(ref: str) -> str:
    return ref.rstrip("/").split("/")[-1]


# --------------------------------------------------------------------------- #
# Definition
# --------------------------------------------------------------------------- #


@dataclass
class Encoding:
    kind: str  # int, float, string, binary
    bits: int
    signed: str = "unsigned"
    little: bool = False
    problem: str | None = None


@dataclass
class PType:
    name: str
    kind: str  # int, float, enum, bool, string, binary
    enc: Encoding
    calib: object = None  # callable raw -> engineering
    labels: dict = field(default_factory=dict)
    true_false: tuple = ("True", "False")
    unit: str = ""
    note: str | None = None


@dataclass
class Container:
    name: str
    abstract: bool
    base: str | None
    criteria: list  # [(parameter, op, value text, use calibrated)]
    entries: list  # [(kind 'p'|'c', name, offset bits | None, 'previousEntry'|'containerStart')]
    problem: str | None = None


def _polynomial(el):
    terms = [(float(t.get("coefficient", "0")), int(float(t.get("exponent", "0")))) for t in _kids(el, "Term")]
    return lambda x: sum(c * x ** e for c, e in terms)


def _spline(el):
    pts = sorted((float(p.get("raw")), float(p.get("calibrated"))) for p in _kids(el, "SplinePoint"))
    order = int(el.get("order", "1"))  # the XTCE schema's default; space_packet_parser 6.2 assumes 0
    extrapolate = el.get("extrapolate", "false").lower() == "true"
    xs = [p[0] for p in pts]
    if len(pts) < 2:
        raise PilotError("a SplineCalibrator needs two points or more")

    def f(x):
        i = bisect_right(xs, x) - 1
        if not extrapolate and (x < xs[0] or x > xs[-1]):
            return math.nan
        i = min(max(i, 0), len(pts) - 2)
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
        if order == 0:
            return y0 if x < x1 else y1
        return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return f


def _encoding(el) -> Encoding:
    kind = _name(el)
    order = el.get("byteOrder", "mostSignificantByteFirst")
    little = order == "leastSignificantByteFirst"
    if kind == "IntegerDataEncoding":
        kind = el.get("encoding", "unsigned")
        kind = "twosComplement" if kind in ("signed", "twosCompliment") else kind  # spellings seen in the wild
        e = Encoding("int", int(el.get("sizeInBits", "8")), kind, little)
        if e.signed not in ("unsigned", "twosComplement", "signMagnitude", "onesComplement"):
            e.problem = f"integer encoding {e.signed}"
        return e
    if kind == "FloatDataEncoding":
        e = Encoding("float", int(el.get("sizeInBits", "32")), "", little)
        if el.get("encoding", "IEEE754_1985") not in ("IEEE754_1985", "IEEE754"):
            e.problem = f"float encoding {el.get('encoding')}"
        elif e.bits not in (16, 32, 64):
            e.problem = f"{e.bits}-bit IEEE float"
        return e
    if kind in ("StringDataEncoding", "BinaryDataEncoding"):
        size = _kid(el, "SizeInBits")
        fixed = _find(size, "FixedValue") if size is not None else None
        if fixed is None:
            return Encoding("string" if kind.startswith("String") else "binary", 0,
                            problem=f"{kind} whose size is not fixed")
        return Encoding("string" if kind.startswith("String") else "binary", int(fixed.text))
    return Encoding("?", 0, problem=f"{kind}")


def _ptype(el) -> PType:
    kind = {"IntegerParameterType": "int", "FloatParameterType": "float", "EnumeratedParameterType": "enum",
            "BooleanParameterType": "bool", "StringParameterType": "string",
            "BinaryParameterType": "binary"}.get(_name(el))
    encs = _kids(el, "IntegerDataEncoding", "FloatDataEncoding", "StringDataEncoding", "BinaryDataEncoding")
    if kind is None or not encs:
        return PType(el.get("name"), "?", Encoding("?", 0, problem=f"{_name(el)} without a supported encoding"))
    enc = _encoding(encs[0])
    t = PType(el.get("name"), kind, enc)
    us = _find(el, "UnitSet")
    units = [u.text.strip() for u in (us if us is not None else []) if isinstance(u.tag, str) and u.text]
    t.unit = " ".join(units)
    default = _kid(encs[0], "DefaultCalibrator")
    if default is not None:
        poly, spline = _kid(default, "PolynomialCalibrator"), _kid(default, "SplineCalibrator")
        if poly is not None:
            t.calib = _polynomial(poly)
        elif spline is not None:
            t.calib = _spline(spline)
        else:
            enc.problem = "a calibrator other than polynomial or spline"
    if _kid(encs[0], "ContextCalibratorList") is not None:
        t.note = "context calibrators ignored; the default calibrator is used"
    if kind == "enum":
        el_list = _find(el, "EnumerationList")
        for e in (el_list if el_list is not None else []):
            if isinstance(e.tag, str) and _name(e) == "Enumeration":
                lo = int(e.get("value"))
                hi = int(e.get("maxValue", lo))
                for v in range(lo, hi + 1) if hi - lo < 100_000 else (lo,):
                    t.labels[v] = e.get("label")
    if kind == "bool":
        t.true_false = (el.get("oneStringValue", "True"), el.get("zeroStringValue", "False"))
    return t


def _location(el):
    loc = _kid(el, "LocationInContainerInBits")
    if loc is None:
        return None, "previousEntry"
    fixed = _find(loc, "FixedValue")
    ref = loc.get("referenceLocation", "previousEntry")
    if fixed is None or ref not in ("previousEntry", "containerStart"):
        return 0, "unsupported"
    return int(fixed.text), ref


class Definition:
    """An XTCE telemetry definition, reduced to what decoding packets needs."""

    def __init__(self, path: str | Path, root: str | None = None) -> None:
        path = Path(path)
        if not path.exists():
            raise PilotError(f"XTCE file not found: {path}")
        parser = etree.XMLParser(resolve_entities=False, no_network=True, remove_comments=True, huge_tree=False)
        try:
            doc = etree.parse(str(path), parser).getroot()
        except etree.XMLSyntaxError as e:
            raise PilotError(f"{path.name} is not valid XML: {e}") from e
        self.types: dict[str, PType] = {}
        self.params: dict[str, PType] = {}
        self.containers: dict[str, Container] = {}
        seen: dict[str, set] = {"type": set(), "parameter": set(), "container": set()}
        dup: set[str] = set()
        param_type: dict[str, str] = {}
        for el in doc.iter():
            if not isinstance(el.tag, str):
                continue
            n = _name(el)
            if n.endswith("ParameterType") and el.getparent() is not None and _name(el.getparent()) == "ParameterTypeSet":
                t = _ptype(el)
                dup |= {t.name} & seen["type"]
                seen["type"].add(t.name)
                self.types[t.name] = t
            elif n == "Parameter" and el.getparent() is not None and _name(el.getparent()) == "ParameterSet":
                name = el.get("name")
                dup |= {name} & seen["parameter"]
                seen["parameter"].add(name)
                param_type[name] = _short(el.get("parameterTypeRef", ""))
            elif n == "SequenceContainer":
                c = self._container(el)
                dup |= {c.name} & seen["container"]
                seen["container"].add(c.name)
                self.containers[c.name] = c
        if dup:
            raise PilotError(f"{path.name}: names used twice in different space systems ({', '.join(sorted(dup)[:5])}); "
                             "this is not supported yet")
        for p, tname in param_type.items():
            if tname not in self.types:
                raise PilotError(f"{path.name}: parameter {p} has an unknown type {tname!r}")
            self.params[p] = self.types[tname]
        if not self.containers:
            raise PilotError(f"{path.name} defines no SequenceContainer")
        self.children: dict[str, list[str]] = {}
        for c in self.containers.values():
            if c.base:
                if c.base not in self.containers:
                    raise PilotError(f"{path.name}: container {c.name} has an unknown base {c.base!r}")
                self.children.setdefault(c.base, []).append(c.name)
            for kind, name, *_ in c.entries:
                if kind == "p" and name not in self.params:
                    raise PilotError(f"{path.name}: container {c.name} uses an unknown parameter {name!r}")
                if kind == "c" and name not in self.containers:
                    raise PilotError(f"{path.name}: container {c.name} includes an unknown container {name!r}")
        if root:
            if root not in self.containers:
                raise PilotError(f"{path.name} has no container {root!r}")
            self.root = root
        else:
            tops = [c.name for c in self.containers.values() if not c.base and c.name in self.children]
            if len(tops) != 1:
                raise PilotError(f"{path.name}: cannot tell which container a packet starts with "
                                 f"({', '.join(tops) or 'none has children'}); set source.root")
            self.root = tops[0]
        self.notes = sorted({f"{p}: {t.note}" for p, t in self.params.items() if t.note})

    @staticmethod
    def _container(el) -> Container:
        base, criteria, problem = None, [], None
        b = _kid(el, "BaseContainer")
        if b is not None:
            base = _short(b.get("containerRef"))
            rc = _kid(b, "RestrictionCriteria")
            if rc is not None:
                for k in rc:
                    if not isinstance(k.tag, str):
                        continue
                    if _name(k) == "Comparison":
                        comps = [k]
                    elif _name(k) == "ComparisonList":
                        comps = _kids(k, "Comparison")
                    else:
                        comps, problem = [], f"restriction {_name(k)}"
                    for c in comps:
                        op = c.get("comparisonOperator", "==")
                        criteria.append((_short(c.get("parameterRef")), _OP_WORDS.get(op, op), c.get("value"),
                                         c.get("useCalibratedValue", "true").lower() == "true"))
        entries = []
        el_list = _kid(el, "EntryList")
        for e in (el_list if el_list is not None else []):
            if not isinstance(e.tag, str):
                continue
            n = _name(e)
            if _kid(e, "IncludeCondition") is not None or _kid(e, "RepeatEntry") is not None:
                problem = problem or f"{n} with an include condition or repeat"
            off, ref = _location(e)
            if ref == "unsupported":
                problem = problem or "a location that is not a fixed previousEntry or containerStart offset"
            elif ref == "containerStart" and base is not None:
                # tools disagree on whether this counts from the packet or from the inherited part
                problem = problem or "containerStart in a container with a base container"
            if n == "ParameterRefEntry":
                entries.append(("p", _short(e.get("parameterRef")), off, ref))
            elif n == "ContainerRefEntry":
                entries.append(("c", _short(e.get("containerRef")), off, ref))
            else:
                problem = problem or n
        return Container(el.get("name"), el.get("abstract", "false").lower() == "true", base, criteria, entries,
                         problem)

    # -- decoding ------------------------------------------------------------ #

    def decode(self, packet: bytes) -> tuple[dict, dict, str, set]:
        """(raw values, engineering values, last container, header fields) of one whole packet."""
        raw, eng, header = {}, {}, set()
        nbits = len(packet) * 8
        value = int.from_bytes(packet, "big")
        state = {"pos": 0}

        def field_bits(start, size):
            if start + size > nbits:
                raise Skip("packet shorter than its definition")
            return (value >> (nbits - start - size)) & ((1 << size) - 1)

        def one(name, start):
            t = self.params[name]
            e = t.enc
            if e.problem:
                raise Skip(f"{name}: {e.problem} is not supported")
            bits = field_bits(start, e.bits)
            if e.little:
                if e.bits % 8:
                    raise Skip(f"{name}: little-endian field of {e.bits} bits")
                bits = int.from_bytes(bits.to_bytes(e.bits // 8, "big"), "little")
            if e.kind == "int":
                r = bits
                top = 1 << (e.bits - 1)
                if e.signed == "twosComplement" and bits & top:
                    r = bits - (1 << e.bits)
                elif e.signed == "signMagnitude" and bits & top:
                    r = -(bits & (top - 1))
                elif e.signed == "onesComplement" and bits & top:
                    r = -((~bits) & ((1 << e.bits) - 1))
            elif e.kind == "float":
                fmt = {16: "e", 32: "f", 64: "d"}[e.bits]
                r = struct.unpack(">" + fmt, bits.to_bytes(e.bits // 8, "big"))[0]
            elif e.kind == "string":
                r = bits.to_bytes(e.bits // 8, "big").split(b"\0")[0].decode("utf-8", "replace")
            else:
                r = None
            raw[name] = r
            if t.kind == "enum":
                eng[name] = t.labels.get(r, f"UNKNOWN({r})")
            elif t.kind == "bool":
                eng[name] = t.true_false[0] if r else t.true_false[1]
            elif t.kind in ("int", "float") and e.kind in ("int", "float"):
                eng[name] = t.calib(r) if t.calib else (float(r) if t.kind == "float" else r)
            elif t.kind == "string":
                eng[name] = r
            return e.bits

        def entries(c: Container, hidden: bool):
            start = state["pos"]
            for kind, name, off, ref in c.entries:
                if off is not None:
                    state["pos"] = (start if ref == "containerStart" else state["pos"]) + off
                if kind == "p":
                    if hidden:
                        header.add(name)
                    state["pos"] += one(name, state["pos"])
                else:
                    inner = self.containers[name]
                    if inner.problem:
                        raise Skip(f"container {name} uses {inner.problem}, which is not supported")
                    entries(inner, hidden)

        current = self.containers[self.root]
        while True:
            if current.problem:
                raise Skip(f"container {current.name} uses {current.problem}, which is not supported")
            entries(current, current.abstract)
            nxt = [self.containers[k] for k in self.children.get(current.name, []) if self._matches(k, raw, eng)]
            if not nxt:
                break
            current = nxt[0]
        return raw, eng, current.name, header

    def _matches(self, name, raw, eng) -> bool:
        for p, op, text, calibrated in self.containers[name].criteria:
            have = (eng if calibrated else raw).get(p)
            if have is None:
                return False
            try:
                want = type(have)(text) if not isinstance(have, (int, float)) else float(text)
                if not _OPS[op](float(have) if isinstance(have, (int, float)) else have, want):
                    return False
            except (ValueError, KeyError):
                return False
        return True


# --------------------------------------------------------------------------- #
# Files of packets
# --------------------------------------------------------------------------- #


def split_packets(data: bytes, prefix: int = 0):
    """Yield (offset, packet bytes). Stops at the first header that cannot be a CCSDS packet."""
    pos = 0
    while pos + prefix + HEADER <= len(data):
        head = data[pos + prefix:pos + prefix + HEADER]
        if head[0] >> 5 != 0:  # version must be 0
            raise Skip(f"no CCSDS packet at byte {pos + prefix} (version bits are not 0)")
        size = HEADER + int.from_bytes(head[4:6], "big") + 1
        end = pos + prefix + size
        if end > len(data):
            raise Skip(f"the last packet, at byte {pos + prefix}, is cut short")
        yield pos + prefix, data[pos + prefix:end]
        pos = end
    if pos != len(data):
        raise Skip(f"{len(data) - pos} bytes left over at the end of the file")


def _time_config(src: dict):
    t = src.get("time")
    if not isinstance(t, dict) or not isinstance(t.get("parts"), dict) or not t["parts"] or "epoch" not in t:
        raise PilotError("source.time needs an epoch and parts, e.g. "
                         "{epoch: 2000-01-01T12:00:00Z, parts: {SHCOARSE: 1, SHFINE: 0.0000152587890625}}")
    extra = set(t) - {"epoch", "parts", "leap_seconds"}
    if extra:
        raise PilotError(f"unknown setting in source.time: {', '.join(sorted(extra))}")
    parts = {}
    for k, v in t["parts"].items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise PilotError(f"source.time.parts.{k} must be seconds per count, a number")
        parts[str(k)] = float(v)
    return utc(t["epoch"]), parts, float(t.get("leap_seconds", 0))


_CACHE: dict = {}


def definition(cfg: PilotConfig) -> Definition:
    p = cfg.path(cfg.source["xtce"])
    key = (str(p.resolve()) if p.exists() else str(p), p.stat().st_mtime_ns if p.exists() else 0,
           cfg.source.get("root"))
    if key not in _CACHE:
        d = Definition(p, cfg.source.get("root"))
        _CACHE.clear()
        _CACHE[key] = d
    return _CACHE[key]


def check_config(src: dict) -> None:
    _time_config(src)
    for k in ("frame_prefix",):
        if k in src and (isinstance(src[k], bool) or not isinstance(src[k], int) or src[k] < 0):
            raise PilotError(f"source.{k} must be a whole number of bytes, 0 or more")


def units(cfg: PilotConfig) -> dict[str, str]:
    return {p: t.unit for p, t in definition(cfg).params.items() if t.unit}


def decode_bytes(data: bytes, cfg: PilotConfig) -> tuple[dict[str, pd.Series], dict[str, int]]:
    """Packets back to back (a file, or one stream message) -> wanted channels, and packets skipped by reason."""
    src = cfg.source
    d = definition(cfg)
    epoch, parts, leap = _time_config(src)
    missing = set(parts) - set(d.params)
    if missing:
        raise PilotError(f"source.time.parts names {', '.join(sorted(missing))}, not in the XTCE file")
    keep_header = bool(src.get("keep_header", False))
    rows: dict[str, tuple[list, list]] = {}
    skipped: dict[str, int] = {}
    epoch_s = epoch.value / 1e9
    try:
        for _, pkt in split_packets(data, int(src.get("frame_prefix", 0))):
            try:
                raw, eng, _, header = d.decode(pkt)
                if any(raw.get(k) is None for k in parts):
                    raise Skip("time fields are not in this packet")
            except Skip as e:
                skipped[str(e)] = skipped.get(str(e), 0) + 1
                continue
            seconds = sum(raw[k] * s for k, s in parts.items()) - leap
            t = pd.Timestamp(round((epoch_s + seconds) * 1e6), unit="us")
            for name, v in eng.items():
                if name in parts or (name in header and not keep_header) or not cfg.wants(name):
                    continue
                times, values = rows.setdefault(name, ([], []))
                times.append(t)
                values.append(v)
    except Skip as e:
        skipped[str(e)] = skipped.get(str(e), 0) + 1
    out = {}
    for name, (times, values) in rows.items():
        s = pd.Series(values, index=pd.DatetimeIndex(times), dtype=object)
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
            s = s.astype(float)
        out[name] = s
    return out, skipped


def read_packets(path: str | Path, cfg: PilotConfig) -> tuple[dict[str, pd.Series], int, dict[str, int]]:
    """All wanted channels of one packet file, the number of packets skipped, and why."""
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise PilotError(f"cannot read {path}: {e}") from e
    out, skipped = decode_bytes(data, cfg)
    return out, sum(skipped.values()), skipped
