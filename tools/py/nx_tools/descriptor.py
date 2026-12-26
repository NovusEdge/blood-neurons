"""Reference implementation of specs/descriptor.md. The Blood port (pkg/formats) must agree with it on specs/fixtures/descriptor."""
import copy
import hashlib
import json
import re

SCHEMA = "nx.descriptor/1"
SITES = {"resid_pre", "resid_post", "mlp_in", "mlp_act", "mlp_out", "attn_pattern", "router_logits"}
# Larger integers lose precision in JSON readers that use doubles, the JS bridge among them.
MAX_INT = 2**53 - 1


def _check_canonical(x, path="$"):
    if isinstance(x, bool) or x is None or isinstance(x, str):
        return
    if isinstance(x, int):
        if not 0 <= x <= MAX_INT:
            raise ValueError(f"{path}: integers must be in 0..2^53-1")
        return
    if isinstance(x, float):
        raise ValueError(f"{path}: floats are not allowed in canonical JSON")
    if isinstance(x, list):
        for i, v in enumerate(x):
            _check_canonical(v, f"{path}[{i}]")
        return
    if isinstance(x, dict):
        for k, v in x.items():
            if not isinstance(k, str):
                raise ValueError(f"{path}: object keys must be strings")
            _check_canonical(v, f"{path}.{k}")
        return
    raise ValueError(f"{path}: unsupported type {type(x).__name__}")


def canonical_json(obj) -> bytes:
    _check_canonical(obj)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def descriptor_hash(d: dict) -> str:
    body = copy.deepcopy(d)
    body.get("meta", {}).pop("hash", None)
    return hashlib.sha256(canonical_json(body)).hexdigest()


def _need(d, path, kind):
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise ValueError(f"{path}: missing")
        cur = cur[part]
    if not isinstance(cur, kind) or (kind is int and isinstance(cur, bool)):
        raise ValueError(f"{path}: expected {kind.__name__}")
    return cur


def _is_lower_hex(s: str, length: int) -> bool:
    return re.fullmatch(f"[0-9a-f]{{{length}}}", s) is not None


def validate(d: dict) -> None:
    # Whatever passes here must also be hashable, or the failure surfaces later in descriptor_hash.
    _check_canonical(d)
    if _need(d, "schema", str) != SCHEMA:
        raise ValueError("schema: unknown descriptor schema")
    for p in ("identity.repo", "identity.base_model", "identity.variant", "precision.dtype", "tokenizer.hash", "meta.licence"):
        _need(d, p, str)
    if not _is_lower_hex(_need(d, "identity.revision", str), 40):
        raise ValueError("identity.revision: expected a 40-hex commit")
    if not _is_lower_hex(_need(d, "tokenizer.hash", str), 64):
        raise ValueError("tokenizer.hash: expected 64 hex characters")
    _need(d, "tokenizer.vocab_size", int)
    layers = _need(d, "topology.layers", int)
    _need(d, "topology.hidden", int)
    specs = _need(d, "topology.layer_specs", list)
    if len(specs) != layers:
        raise ValueError("topology.layer_specs: one entry per layer")
    total = _need(d, "addressing.neuron_count", int)
    ranges = _need(d, "addressing.ranges", list)
    nxt = 0
    previous = None
    for i, r in enumerate(ranges):
        if r.get("id_base") != nxt or not isinstance(r.get("count"), int) or r["count"] <= 0:
            raise ValueError(f"addressing.ranges[{i}]: ranges must be contiguous from 0 with positive counts")
        if not (0 <= r.get("layer", -1) < layers):
            raise ValueError(f"addressing.ranges[{i}].layer: out of range")
        if not isinstance(r.get("group"), int):
            raise ValueError(f"addressing.ranges[{i}].group: expected int")
        if previous is not None and (r["layer"], r["group"]) < previous:
            raise ValueError(f"addressing.ranges[{i}]: ranges must be sorted by layer then group")
        previous = (r["layer"], r["group"])
        nxt += r["count"]
    if nxt != total:
        raise ValueError("addressing.neuron_count: does not equal the sum of range counts")
    if total >= 2**32:
        raise ValueError("addressing.neuron_count: neuron ids must fit u32")
    unknown = set(_need(d, "sites", list)) - SITES
    if unknown:
        raise ValueError(f"sites: unknown site names {sorted(unknown)}")


def compare(a: dict, b: dict) -> dict:
    if (a["identity"]["repo"], a["identity"]["base_model"]) != (b["identity"]["repo"], b["identity"]["base_model"]):
        return {"result": "blocked", "fields": ["identity"]}
    blocked = []
    if a["topology"] != b["topology"]:
        blocked.append("topology")
    if a["addressing"] != b["addressing"]:
        blocked.append("addressing")
    if blocked:
        return {"result": "blocked", "fields": blocked}
    marked = []
    if a["identity"]["revision"] != b["identity"]["revision"]:
        marked.append("revision")
    if a["precision"] != b["precision"]:
        marked.append("dtype")
    if a["tokenizer"] != b["tokenizer"]:
        marked.append("tokenizer")
    if marked:
        return {"result": "marked", "fields": sorted(marked)}
    return {"result": "exact", "fields": []}


def neuron_id(d: dict, kind: str, layer: int, group: int, index: int) -> int:
    for r in d["addressing"]["ranges"]:
        if (r["kind"], r["layer"], r["group"]) == (kind, layer, group):
            if not 0 <= index < r["count"]:
                raise ValueError("index out of range")
            return r["id_base"] + index
    raise ValueError("no such range")


def address_of(d: dict, nid: int) -> tuple[str, int, int, int]:
    ranges = d["addressing"]["ranges"]
    lo, hi = 0, len(ranges) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        r = ranges[mid]
        if nid < r["id_base"]:
            hi = mid - 1
        elif nid >= r["id_base"] + r["count"]:
            lo = mid + 1
        else:
            return r["kind"], r["layer"], r["group"], nid - r["id_base"]
    raise ValueError("neuron id out of range")
