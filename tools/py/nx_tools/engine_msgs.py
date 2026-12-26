"""Reference encoder and validator for specs/engine-api.md."""
import math

import msgpack
import numpy as np

from nx_tools.descriptor import SITES

DTYPES = {"f32": np.float32, "f16": np.float16, "u32": np.uint32, "i32": np.int32, "u8": np.uint8}
# The only site addressed by dense neuron id; other sites are addressed by vector position.
NEURON_SITE = "mlp_act"
REQUEST_FIELDS = {
    "hello": (),
    "read": ("site", "selector", "reducer", "prompt"),
    # `mode`, because the envelope already uses `op`.
    "write": ("site", "selector", "mode", "value", "rows"),
    "generate": ("prompts", "sampling", "seed", "interventions", "reads", "logprobs", "window"),
    "cancel": ("target",),
    "ack": ("upto",),
}
EVENTS = {"token", "reads", "done"}


def encode(msg: dict) -> bytes:
    return msgpack.packb(msg, use_bin_type=True)


def _unique_map(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("duplicate map key")
    if not all(isinstance(k, str) for k in out):
        raise ValueError("map keys must be strings")
    return out


def decode(b: bytes) -> dict:
    msg = msgpack.unpackb(b, raw=False, object_pairs_hook=_unique_map)
    if not isinstance(msg, dict):
        raise ValueError("message must be a map")
    return msg


def tensor(a: np.ndarray) -> dict:
    for name, dt in DTYPES.items():
        if a.dtype == dt:
            return {"dtype": name, "shape": list(a.shape), "data": np.ascontiguousarray(a).astype(a.dtype.newbyteorder("<")).tobytes()}
    raise ValueError(f"unsupported dtype {a.dtype}")


def _is_uint(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def _need_uint(x, path):
    if not _is_uint(x):
        raise ValueError(f"{path}: must be a non-negative integer")


def _need_uints(x, path):
    if not isinstance(x, list) or not all(_is_uint(n) for n in x):
        raise ValueError(f"{path}: must be an array of non-negative integers")


def _need_float(x, path):
    if not isinstance(x, float) or not math.isfinite(x):
        raise ValueError(f"{path}: must be a finite float")


def _need_fields(m, fields, path):
    if not isinstance(m, dict):
        raise ValueError(f"{path}: must be a map")
    for k in fields:
        if k not in m:
            raise ValueError(f"{path}.{k}: missing")
    unknown = set(m) - set(fields)
    if unknown:
        raise ValueError(f"{path}: unknown fields {sorted(unknown)}")


def untensor(t: dict) -> np.ndarray:
    _need_fields(t, ("dtype", "shape", "data"), "tensor")
    _need_uints(t["shape"], "tensor.shape")
    if not isinstance(t["data"], bytes):
        raise ValueError("tensor.data: must be bin")
    name = t["dtype"]
    if name == "bf16":
        itemsize = 2
    elif name in DTYPES:
        itemsize = np.dtype(DTYPES[name]).itemsize
    else:
        raise ValueError(f"tensor.dtype: unknown {name!r}")
    if len(t["data"]) != math.prod(t["shape"]) * itemsize:
        raise ValueError("tensor data length does not match shape")
    if name == "bf16":
        # numpy has no bfloat16; its bits are the top half of the f32 with the same value.
        wide = np.frombuffer(t["data"], dtype="<u2").astype(np.uint32) << 16
        return wide.view(np.float32).reshape(t["shape"])
    return np.frombuffer(t["data"], dtype=np.dtype(DTYPES[name]).newbyteorder("<")).reshape(t["shape"])


def _check_site(site):
    if not isinstance(site, str) or site not in SITES:
        raise ValueError(f"site: unknown {site!r}")


def _check_selector(selector, site):
    _need_fields(selector, ("layers", "groups", "neurons", "positions"), "selector")
    for k in ("layers", "groups", "neurons"):
        if selector[k] is not None:
            _need_uints(selector[k], f"selector.{k}")
    if selector["neurons"] is not None and site != NEURON_SITE:
        raise ValueError(f"selector.neurons: only site {NEURON_SITE} has neuron ids")
    if selector["groups"] is not None and site not in (NEURON_SITE, "router_logits"):
        raise ValueError(f"selector.groups: must be nil for site {site}")
    if selector["positions"] not in ("all", "last"):
        _need_uints(selector["positions"], "selector.positions")


def _check_reducer(reducer, site):
    if not isinstance(reducer, dict):
        raise ValueError("reducer: must be a map")
    kind = reducer.get("kind")
    params = {"values": (), "topk": ("k",), "above": ("t",), "mean": (), "max": ()}
    if not isinstance(kind, str) or kind not in params:
        raise ValueError(f"reducer.kind: unknown {kind!r}")
    _need_fields(reducer, ("kind", *params[kind]), "reducer")
    if kind == "topk" and not (_is_uint(reducer["k"]) and reducer["k"] > 0):
        raise ValueError("reducer.k: must be a positive integer")
    if kind == "above":
        _need_float(reducer["t"], "reducer.t")
    if kind in ("topk", "above") and site != NEURON_SITE:
        raise ValueError(f"reducer.kind: {kind} is defined for site {NEURON_SITE} only")


def _check_read(read):
    _check_site(read["site"])
    _check_selector(read["selector"], read["site"])
    _check_reducer(read["reducer"], read["site"])


def _check_prompt(prompt, path):
    if not isinstance(prompt, dict) or set(prompt) not in ({"text"}, {"tokens"}):
        raise ValueError(f"{path}: must be a map with exactly one of text or tokens")
    if "text" in prompt:
        if not isinstance(prompt["text"], str):
            raise ValueError(f"{path}.text: must be a string")
    else:
        _need_uints(prompt["tokens"], f"{path}.tokens")


def _check_intervention(w):
    mode, value = w["mode"], w["value"]
    if mode == "clear":
        if any(w[k] is not None for k in ("site", "selector", "value", "rows")):
            raise ValueError("mode clear: site, selector, value and rows must be nil")
        return
    if mode not in ("add", "set", "scale"):
        raise ValueError(f"mode: unknown {mode!r}")
    _check_site(w["site"])
    _check_selector(w["selector"], w["site"])
    if w["rows"] is not None:
        _need_uints(w["rows"], "rows")
    if isinstance(value, dict) and mode != "scale":
        untensor(value)
    elif not (value == "mean" and mode == "set"):
        _need_float(value, "value")


def _check_generate(msg):
    if not isinstance(msg["prompts"], list) or not msg["prompts"]:
        raise ValueError("prompts: must be a non-empty array")
    for i, prompt in enumerate(msg["prompts"]):
        _check_prompt(prompt, f"prompts[{i}]")
    sampling = msg["sampling"]
    _need_fields(sampling, ("temperature", "top_p", "top_k", "max_tokens"), "sampling")
    _need_float(sampling["temperature"], "sampling.temperature")
    _need_float(sampling["top_p"], "sampling.top_p")
    _need_uint(sampling["top_k"], "sampling.top_k")
    _need_uint(sampling["max_tokens"], "sampling.max_tokens")
    _need_uint(msg["seed"], "seed")
    _need_uint(msg["logprobs"], "logprobs")
    if not (_is_uint(msg["window"]) and msg["window"] > 0):
        raise ValueError("window: must be a positive integer")
    for k in ("interventions", "reads"):
        if not isinstance(msg[k], list):
            raise ValueError(f"{k}: must be an array")
    for w in msg["interventions"]:
        _need_fields(w, REQUEST_FIELDS["write"], "interventions[]")
        if w["mode"] == "clear":
            raise ValueError("interventions[]: clear is only a write request")
        _check_intervention(w)
    for read in msg["reads"]:
        _need_fields(read, ("site", "selector", "reducer"), "reads[]")
        _check_read(read)


def _base(msg: dict):
    if type(msg.get("v")) is not int or msg["v"] != 1:
        raise ValueError("v: must be 1")
    _need_uint(msg.get("id"), "id")


def validate_request(msg: dict) -> None:
    _base(msg)
    op = msg.get("op")
    if not isinstance(op, str) or op not in REQUEST_FIELDS:
        raise ValueError(f"op: unknown {op!r}")
    _need_fields(msg, ("v", "id", "op", *REQUEST_FIELDS[op]), op)
    if op == "read":
        _check_read(msg)
        _check_prompt(msg["prompt"], "prompt")
    elif op == "write":
        _check_intervention(msg)
    elif op == "generate":
        _check_generate(msg)
    elif op == "cancel":
        _need_uint(msg["target"], "target")
    elif op == "ack":
        _need_uint(msg["upto"], "upto")


def validate_response(msg: dict) -> None:
    """Unknown response fields pass: a newer engine may add them."""
    _base(msg)
    if "event" in msg:
        if msg["event"] not in EVENTS:
            raise ValueError(f"event: unknown {msg['event']!r}")
        _need_uint(msg.get("seq"), "seq")
        return
    if msg.get("ok") is True:
        if not isinstance(msg.get("result"), dict):
            raise ValueError("result: must be a map")
        return
    if msg.get("ok") is False:
        e = msg.get("error")
        if not isinstance(e, dict) or not isinstance(e.get("code"), str) or not isinstance(e.get("message"), str):
            raise ValueError("error: code and message are required strings")
        return
    raise ValueError("ok: required")
