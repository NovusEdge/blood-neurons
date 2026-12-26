"""Reader and writer for .nxr engine recordings (specs/engine-api.md, section Recordings)."""
import struct
from pathlib import Path

MAGIC = b"NXR1"


def write(path, records):
    out = bytearray(MAGIC)
    for direction, raw in records:
        if direction not in (0, 1):
            raise ValueError("direction must be 0 or 1")
        out += struct.pack("<BI", direction, len(raw)) + raw
    Path(path).write_bytes(bytes(out))


def read(path):
    b = Path(path).read_bytes()
    if b[:4] != MAGIC:
        raise ValueError("not an NXR1 recording")
    at, recs = 4, []
    while at < len(b):
        if at + 5 > len(b):
            raise ValueError("truncated record header")
        direction, n = struct.unpack_from("<BI", b, at)
        at += 5
        if direction not in (0, 1) or at + n > len(b):
            raise ValueError("truncated or invalid record")
        recs.append((direction, b[at:at + n]))
        at += n
    return recs
