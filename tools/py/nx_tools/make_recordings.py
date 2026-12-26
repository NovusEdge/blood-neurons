"""Write the synthetic engine recordings under specs/fixtures/engine from a model descriptor."""
import argparse
import copy
import json
from pathlib import Path

import numpy as np

from nx_tools import descriptor as D, engine_msgs as E, recording as R

SEED = 20261226
POSITIONS = 7
TOP_K = 16
PROMPT = "The cat sat on the mat."
READ_REQUEST = {
    "v": 1, "id": 2, "op": "read", "site": "mlp_act",
    "selector": {"layers": None, "groups": None, "neurons": None, "positions": "all"},
    "reducer": {"kind": "topk", "k": TOP_K},
    "prompt": {"text": PROMPT},
}
HELLO_REQUEST = {"v": 1, "id": 1, "op": "hello"}


def _sorted(obj):
    if isinstance(obj, dict):
        return {k: _sorted(obj[k]) for k in sorted(obj)}
    if isinstance(obj, list):
        return [_sorted(v) for v in obj]
    return obj


def _ok(request, result):
    return {"v": 1, "id": request["id"], "ok": True, "result": result}


def _hello(d):
    return _ok(HELLO_REQUEST, {
        "descriptor": d,
        "descriptor_hash": d["meta"]["hash"],
        "engine": {"name": "synthetic", "commit": "none"},
        "sites": d["sites"],
        "ops": ["hello", "read"],
        "reducers": ["topk"],
        "limits": {"max_batch": 1, "max_capture_bytes": 1048576},
    })


def _topk(d):
    rng = np.random.default_rng(SEED)
    tokens = rng.integers(0, d["tokenizer"]["vocab_size"], POSITIONS)
    neurons = np.stack([
        rng.choice(d["addressing"]["neuron_count"], TOP_K, replace=False) for _ in range(POSITIONS)
    ])
    values = np.sort(rng.random((POSITIONS, TOP_K), dtype=np.float32) * 8, axis=1)[:, ::-1]
    return _ok(READ_REQUEST, {
        "tokens": [int(t) for t in tokens],
        "neurons": E.tensor(neurons.astype(np.uint32)),
        "values": E.tensor(values),
    })


def build(d: dict) -> tuple[dict, dict]:
    """Return ({file name: records}, README content) for descriptor `d`."""
    D.validate(d)
    if d["meta"]["hash"] != D.descriptor_hash(d):
        raise ValueError("meta.hash does not match the descriptor")

    quantized = copy.deepcopy(d)
    quantized["precision"]["dtype"] = "q4_k_m"
    quantized["meta"]["hash"] = D.descriptor_hash(quantized)

    exchanges = {
        "hello_exact.nxr": (
            [(HELLO_REQUEST, _hello(d))],
            "The descriptor unchanged; comparing it with the input descriptor is exact.",
        ),
        "hello_dtype.nxr": (
            [(HELLO_REQUEST, _hello(quantized))],
            "precision.dtype is q4_k_m and meta.hash is recomputed; comparing is marked on dtype.",
        ),
        "read_topk.nxr": (
            [(HELLO_REQUEST, _hello(d)), (READ_REQUEST, _topk(d))],
            f"hello, then random top-{TOP_K} neurons of mlp_act at {POSITIONS} positions. "
            "The token ids and values are not the output of any model.",
        ),
    }

    files, readme = {}, {}
    for name, (pairs, answer) in exchanges.items():
        records = []
        for request, response in pairs:
            E.validate_request(request)
            E.validate_response(response)
            records.append((0, E.encode(_sorted(request))))
            records.append((1, E.encode(_sorted(response))))
        files[name] = records
        readme[name] = {
            "synthetic": True,
            "descriptor_hash": pairs[0][1]["result"]["descriptor_hash"],
            "requests": [request for request, _ in pairs],
            "answer": answer,
        }
    return files, readme


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--descriptor", type=Path, required=True)
    args = parser.parse_args()

    files, readme = build(json.loads(args.descriptor.read_text(encoding="utf-8")))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, records in files.items():
        R.write(args.out_dir / name, records)
    (args.out_dir / "README.json").write_text(json.dumps(readme, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
