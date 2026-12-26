import json
from pathlib import Path

import numpy as np
import pytest

from nx_tools import descriptor as D, engine_msgs as E, recording as R
from nx_tools.make_recordings import build

SPECS = Path(__file__).resolve().parents[3] / "specs" / "fixtures"
FIX = SPECS / "engine"

# The Blood client builds this exact map (spec section Recordings); the recorded engine matches nothing else.
PINNED_READ = {
    "v": 1, "id": 2, "op": "read", "site": "mlp_act",
    "selector": {"layers": None, "groups": None, "neurons": None, "positions": "all"},
    "reducer": {"kind": "topk", "k": 16},
    "prompt": {"text": "The cat sat on the mat."},
}

INTERVENTION = {
    "site": "mlp_act",
    "selector": {"layers": [3], "groups": None, "neurons": None, "positions": "all"},
    "mode": "set", "value": "mean", "rows": [0],
}

REQUESTS = {
    "hello": {},
    "read": {k: PINNED_READ[k] for k in ("site", "selector", "reducer", "prompt")},
    "write": INTERVENTION,
    "generate": {
        "prompts": [{"text": "a"}, {"tokens": [1, 2]}],
        "sampling": {"temperature": 0.7, "top_p": 1.0, "top_k": 0, "max_tokens": 8},
        "seed": 1,
        "interventions": [INTERVENTION],
        "reads": [{"site": "mlp_act", "selector": PINNED_READ["selector"], "reducer": {"kind": "max"}}],
        "logprobs": 5,
        "window": 64,
    },
    "cancel": {"target": 3},
    "ack": {"upto": 0},
}


def request(op, **changes):
    return {"v": 1, "id": 4, "op": op, **REQUESTS[op], **changes}


def messages(name):
    return [(direction, E.decode(raw)) for direction, raw in R.read(FIX / name)]


def test_tensor_round_trip():
    a = np.arange(12, dtype=np.float32).reshape(3, 4)
    t = E.tensor(a)
    assert t["dtype"] == "f32" and t["shape"] == [3, 4] and len(t["data"]) == 48
    assert np.array_equal(E.untensor(t), a)


def test_bf16_widens_to_f32():
    # 1.0 and -2.5 in bf16, little-endian.
    t = {"dtype": "bf16", "shape": [2], "data": b"\x80\x3f\x20\xc0"}
    assert E.untensor(t).tolist() == [1.0, -2.5]


@pytest.mark.parametrize("t", [
    {"dtype": "f32", "shape": [2], "data": b"\0" * 7},
    {"dtype": "bf16", "shape": [2], "data": b"\0" * 2},
    {"dtype": "f64", "shape": [1], "data": b"\0" * 8},
    {"dtype": "u8", "shape": [-1], "data": b""},
    {"dtype": "u8", "shape": [1]},
])
def test_untensor_rejects_malformed(t):
    with pytest.raises(ValueError):
        E.untensor(t)


@pytest.mark.parametrize("op", sorted(REQUESTS))
def test_each_op_validates_and_rejects_missing_or_unknown_fields(op):
    E.validate_request(request(op))
    with pytest.raises(ValueError):
        E.validate_request(request(op, extra=1))
    for field in request(op):
        with pytest.raises(ValueError):
            E.validate_request({k: v for k, v in request(op).items() if k != field})


@pytest.mark.parametrize("msg", [
    request("read", prompt={"text": "a", "tokens": [1]}),
    request("read", prompt={}),
    request("read", prompt={"tokens": [-1]}),
    request("read", reducer={"kind": "topk"}),
    request("read", reducer={"kind": "max", "k": 3}),
    request("read", reducer="topk"),
    request("read", selector={**PINNED_READ["selector"], "layer": [1]}),
    request("read", selector={**PINNED_READ["selector"], "positions": "first"}),
    request("read", site="mlp_pre"),
    request("read", site="resid_pre", reducer={"kind": "max"},
            selector={**PINNED_READ["selector"], "groups": [0]}),
    request("write", mode="scale"),
    request("write", mode="add"),
    request("generate", interventions=[{**INTERVENTION, "op": "set"}]),
    request("hello", id=True),
    request("hello", v=2),
])
def test_bad_requests_are_rejected(msg):
    with pytest.raises(ValueError):
        E.validate_request(msg)


def test_clear_and_patch_interventions_validate():
    E.validate_request(request("write", mode="clear", site=None, selector=None, value=None, rows=None))
    E.validate_request(request("write", value=E.tensor(np.zeros(4, dtype=np.float32))))


@pytest.mark.parametrize("msg", [
    {"v": 1, "id": 1},
    {"v": 1, "id": 1, "ok": True},
    {"v": 1, "id": 1, "ok": 1, "result": {}},
    {"v": 1, "id": 1, "ok": False, "error": {"code": "internal"}},
    {"v": 1, "id": 1, "event": "token"},
])
def test_bad_responses_are_rejected(msg):
    with pytest.raises(ValueError):
        E.validate_response(msg)


def test_decode_rejects_duplicate_keys():
    # {"v": 1, "v": 2}
    with pytest.raises(ValueError):
        E.decode(b"\x82\xa1v\x01\xa1v\x02")


def test_recording_round_trip(tmp_path):
    recs = [(0, E.encode({"v": 1, "id": 1, "op": "hello"})), (1, E.encode({"v": 1, "id": 1, "ok": True, "result": {}}))]
    p = tmp_path / "x.nxr"
    R.write(p, recs)
    assert p.read_bytes()[:4] == b"NXR1"
    assert R.read(p) == recs


@pytest.mark.parametrize("cut", [1, 3])
def test_recording_rejects_truncation(tmp_path, cut):
    p = tmp_path / "t.nxr"
    R.write(p, [(0, b"\x80")])
    p.write_bytes(p.read_bytes()[:-cut])
    with pytest.raises(ValueError):
        R.read(p)


@pytest.mark.parametrize("name", ["hello_exact.nxr", "hello_dtype.nxr", "read_topk.nxr"])
def test_fixtures_are_valid(name):
    for direction, msg in messages(name):
        (E.validate_request if direction == 0 else E.validate_response)(msg)


def test_read_topk_fixture_matches_the_pinned_request_and_shape():
    recs = messages("read_topk.nxr")
    assert [d for d, _ in recs] == [0, 1, 0, 1]
    assert recs[2][1] == PINNED_READ
    assert json.loads((FIX / "README.json").read_text())["read_topk.nxr"]["requests"][1] == PINNED_READ
    neuron_count = recs[1][1]["result"]["descriptor"]["addressing"]["neuron_count"]
    result = recs[3][1]["result"]
    neurons, values = E.untensor(result["neurons"]), E.untensor(result["values"])
    assert len(result["tokens"]) == 7
    assert neurons.dtype == np.uint32 and neurons.shape == (7, 16) and neurons.max() < neuron_count == 294912
    assert values.dtype == np.float32 and values.shape == (7, 16)
    assert np.all(np.diff(values, axis=1) <= 0)
    assert all(len(set(row)) == 16 for row in neurons.tolist())


def test_recordings_do_not_depend_on_descriptor_key_order():
    d = json.loads((SPECS / "descriptor" / "dense_min.json").read_text())

    def reorder(x):
        if isinstance(x, dict):
            return {k: reorder(x[k]) for k in reversed(x)}
        return [reorder(v) for v in x] if isinstance(x, list) else x

    assert build(d) == build(reorder(d))


def test_recordings_were_built_from_the_committed_descriptor():
    real = json.loads((SPECS.parents[1] / "descriptors" / "qwen3.5-4b" / "bf16.json").read_text())

    def hello_descriptor(name):
        return messages(name)[1][1]["result"]["descriptor"]

    assert hello_descriptor("hello_exact.nxr") == real
    assert D.compare(hello_descriptor("hello_dtype.nxr"), real) == {"result": "marked", "fields": ["dtype"]}
