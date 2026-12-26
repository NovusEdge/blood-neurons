"""Write specs/fixtures/safetensors/: files the Blood reader must accept, and damaged ones it must refuse."""
import json
import struct
from pathlib import Path

import numpy as np
from safetensors import TensorSpec, serialize
from safetensors.numpy import save_file

OUT = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "safetensors"


def _split(blob: bytes) -> tuple[dict, bytes]:
    (length,) = struct.unpack_from("<Q", blob)
    return json.loads(blob[8 : 8 + length]), blob[8 + length :]


def _join(header: dict, data: bytes) -> bytes:
    text = json.dumps(header, separators=(",", ":")).encode()
    return struct.pack("<Q", len(text)) + text + data


def _spec(dtype: str, array: np.ndarray) -> TensorSpec:
    # The spec holds a raw pointer: the caller keeps `array` alive until serialize returns.
    return TensorSpec(dtype=dtype, shape=list(array.shape), data_ptr=array.ctypes.data, data_len=array.nbytes)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    a = OUT / "a.safetensors"
    save_file({"xy": np.arange(6, dtype="<f4").reshape(3, 2), "cell": np.array([7, 8, 9], "<u4")},
              a, metadata={"grid": "4x2"})

    # numpy has no bfloat16, so this file goes through the lower-level serializer.
    h = np.array([1.5, -2.0], "<f2")
    # bf16 is the top half of the f32 bits; these values lose nothing by truncation.
    b = (np.array([1.0, 3.0], "<f4").view("<u4") >> 16).astype("<u2")
    (OUT / "half.safetensors").write_bytes(serialize({"h": _spec("float16", h), "b": _spec("bfloat16", b)}))

    header, data = _split(a.read_bytes())
    start, end = header["cell"]["data_offsets"]
    other_start, _ = header["xy"]["data_offsets"]
    header["cell"]["data_offsets"] = [other_start + 4, other_start + 4 + (end - start)]
    (OUT / "overlap.safetensors").write_bytes(_join(header, data))
    (OUT / "short.safetensors").write_bytes(a.read_bytes()[:-4])
    (OUT / "hugeheader.safetensors").write_bytes(struct.pack("<Q", 2**40) + a.read_bytes()[8:])


if __name__ == "__main__":
    main()
