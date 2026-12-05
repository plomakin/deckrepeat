"""Minimal protobuf wire-format decoder/encoder (varint + length-delimited)."""

from __future__ import annotations


class ProtoError(Exception):
    pass


def read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ProtoError("truncated varint")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift > 70:
            raise ProtoError("varint too long")


def iter_fields(buf: bytes):
    """Yield (field_number, wire_type, value) tuples.

    value is int for varint/fixed types, bytes for length-delimited.
    """
    pos = 0
    n = len(buf)
    while pos < n:
        key, pos = read_varint(buf, pos)
        field, wt = key >> 3, key & 7
        if wt == 0:
            val, pos = read_varint(buf, pos)
        elif wt == 1:
            if pos + 8 > n:
                raise ProtoError("truncated fixed64")
            val = int.from_bytes(buf[pos:pos + 8], "little")
            pos += 8
        elif wt == 2:
            ln, pos = read_varint(buf, pos)
            if pos + ln > n:
                raise ProtoError("truncated bytes")
            val = bytes(buf[pos:pos + ln])
            pos += ln
        elif wt == 5:
            if pos + 4 > n:
                raise ProtoError("truncated fixed32")
            val = int.from_bytes(buf[pos:pos + 4], "little")
            pos += 4
        else:
            raise ProtoError("unsupported wire type %d" % wt)
        yield field, wt, val


def decode(buf: bytes) -> dict[int, list]:
    """Decode into {field_number: [values...]}."""
    out: dict[int, list] = {}
    for field, _wt, val in iter_fields(buf or b""):
        out.setdefault(field, []).append(val)
    return out


def get_str(msg: dict, field: int, default: str = "") -> str:
    vals = msg.get(field)
    if not vals or not isinstance(vals[-1], (bytes, bytearray)):
        return default
    return vals[-1].decode("utf-8", "replace")


def get_int(msg: dict, field: int, default: int = 0) -> int:
    vals = msg.get(field)
    if not vals or not isinstance(vals[-1], int):
        return default
    return vals[-1]


# ---- encoding (used for tests / synthetic fixtures) ----

def encode_varint(value: int) -> bytes:
    if value < 0:
        value += 1 << 64
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def field_varint(field: int, value: int) -> bytes:
    return encode_varint(field << 3) + encode_varint(value)


def field_bytes(field: int, value) -> bytes:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return encode_varint((field << 3) | 2) + encode_varint(len(value)) + value
