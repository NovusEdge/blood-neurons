"""Reference implementation of specs/descriptor.md. The Blood port (pkg/formats) must agree with it on specs/fixtures/descriptor."""
import copy
import hashlib
import json
import re

SCHEMA = "nx.descriptor/1"
SITES = {"resid_pre", "resid_post", "mlp_in", "mlp_act", "mlp_out", "attn_pattern", "router_logits"}
# Larger integers lose precision in JSON readers that use doubles, the JS bridge among them.
MAX_INT = 2**53 - 1
# Far above what a descriptor needs, and low enough that no reader's recursion overflows.
MAX_DEPTH = 64
# Any minor of major 1; "1.01" and "10" are not it.
_SCHEMA_MAJOR_1 = re.compile(r"nx\.descriptor/1(\.(0|[1-9][0-9]*))?")
# base_model and variant become directory names (descriptors/<base_model>/<variant>.json).
_PATH_COMPONENT = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_TYPE_NAMES = {str: "string", int: "integer", list: "array", dict: "object"}


def _check_text(s: str, path: str) -> None:
    # A lone surrogate survives json.loads and only fails when the string is encoded.
    if any("\ud800" <= c <= "\udfff" for c in s):
        raise ValueError(f"{path}: unpaired surrogate")


def _check_canonical(x, path="$", depth=0):
    if depth > MAX_DEPTH:
        raise ValueError(f"{path}: nested deeper than {MAX_DEPTH}")
    if isinstance(x, str):
        _check_text(x, path)
        return
    if isinstance(x, bool) or x is None:
        return
    if isinstance(x, int):
        if not 0 <= x <= MAX_INT:
            raise ValueError(f"{path}: integers must be in 0..2^53-1")
        return
    if isinstance(x, float):
        raise ValueError(f"{path}: floats are not allowed in canonical JSON")
    if isinstance(x, list):
        for i, v in enumerate(x):
            _check_canonical(v, f"{path}[{i}]", depth + 1)
        return
    if isinstance(x, dict):
        for k, v in x.items():
            if not isinstance(k, str):
                raise ValueError(f"{path}: object keys must be strings")
            _check_text(k, path)
            _check_canonical(v, f"{path}.{k}", depth + 1)
        return
    raise ValueError(f"{path}: unsupported type {type(x).__name__}")


def canonical_json(obj) -> bytes:
    _check_canonical(obj)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def descriptor_hash(d: dict) -> str:
    body = copy.deepcopy(d)
    body.get("meta", {}).pop("hash", None)
    return hashlib.sha256(canonical_json(body)).hexdigest()


def _expect(value, path: str, kind: type):
    # bool subclasses int in Python but is not a JSON integer.
    if not isinstance(value, kind) or isinstance(value, bool):
        raise ValueError(f"{path}: expected {_TYPE_NAMES[kind]}")
    return value


def _members(value, path: str, types: dict, allow_unknown: bool = False) -> dict:
    """Check that value is an object holding every member in types, and by default no other."""
    _expect(value, path, dict)
    prefix = "" if path == "$" else f"{path}."
    for name, kind in types.items():
        if name not in value:
            raise ValueError(f"{prefix}{name}: missing")
        _expect(value[name], f"{prefix}{name}", kind)
    unknown = sorted(set(value) - set(types))
    if unknown and not allow_unknown:
        raise ValueError(f"{prefix}{unknown[0]}: unknown member")
    return value


def _is_lower_hex(s: str, length: int) -> bool:
    return re.fullmatch(f"[0-9a-f]{{{length}}}", s) is not None


def validate(d: dict) -> None:
    """Raise ValueError, its message starting with the path of the bad field, unless d is a descriptor."""
    # Whatever passes here must also be hashable, or the failure surfaces later in descriptor_hash.
    _check_canonical(d)
    _expect(d, "$", dict)
    # The schema decides which members are legal, so it is checked before them.
    if "schema" not in d:
        raise ValueError("schema: missing")
    if not _SCHEMA_MAJOR_1.fullmatch(_expect(d["schema"], "schema", str)):
        raise ValueError("schema: unknown descriptor schema")
    _members(d, "$", {"schema": str, "identity": dict, "precision": dict, "tokenizer": dict,
                      "topology": dict, "addressing": dict, "sites": list, "meta": dict})
    _validate_identity(d["identity"])
    _members(d["precision"], "precision", {"dtype": str})
    _members(d["tokenizer"], "tokenizer", {"hash": str, "vocab_size": int})
    if not _is_lower_hex(d["tokenizer"]["hash"], 64):
        raise ValueError("tokenizer.hash: expected 64 hex characters")
    _validate_topology(d["topology"])
    _validate_addressing(d["addressing"], d["topology"]["layers"])
    for i, site in enumerate(d["sites"]):
        if _expect(site, f"sites[{i}]", str) not in SITES:
            raise ValueError(f"sites[{i}]: unknown site name {site!r}")
    # meta is the only object that may carry members added by a later minor.
    _members(d["meta"], "meta", {"licence": str}, allow_unknown=True)
    if "hash" in d["meta"] and not _is_lower_hex(_expect(d["meta"]["hash"], "meta.hash", str), 64):
        raise ValueError("meta.hash: expected 64 hex characters")


def _validate_identity(identity: dict) -> None:
    _members(identity, "identity", {"repo": str, "revision": str, "base_model": str, "variant": str})
    for name in ("base_model", "variant"):
        if not _PATH_COMPONENT.fullmatch(identity[name]):
            raise ValueError(f"identity.{name}: expected {_PATH_COMPONENT.pattern}")
    if not _is_lower_hex(identity["revision"], 40):
        raise ValueError("identity.revision: expected a 40-hex commit")


def _validate_topology(topology: dict) -> None:
    _members(topology, "topology", {"layers": int, "hidden": int, "layer_specs": list})
    if len(topology["layer_specs"]) != topology["layers"]:
        raise ValueError("topology.layer_specs: one entry per layer")
    for i, spec in enumerate(topology["layer_specs"]):
        path = f"topology.layer_specs[{i}]"
        _members(spec, path, {"kinds": list, "mlp_width": int, "experts": int, "expert_width": int,
                              "activation": str})
        for j, kind in enumerate(spec["kinds"]):
            _expect(kind, f"{path}.kinds[{j}]", str)


def _validate_addressing(addressing: dict, layers: int) -> None:
    _members(addressing, "addressing", {"neuron_count": int, "ranges": list})
    next_id = 0
    previous = None
    for i, r in enumerate(addressing["ranges"]):
        path = f"addressing.ranges[{i}]"
        _members(r, path, {"kind": str, "layer": int, "group": int, "count": int, "id_base": int})
        if r["id_base"] != next_id or r["count"] <= 0:
            raise ValueError(f"{path}: ranges must be contiguous from 0 with positive counts")
        if r["layer"] >= layers:
            raise ValueError(f"{path}.layer: out of range")
        if previous is not None and (r["layer"], r["group"]) < previous:
            raise ValueError(f"{path}: ranges must be sorted by layer then group")
        previous = (r["layer"], r["group"])
        next_id += r["count"]
    if next_id != addressing["neuron_count"]:
        raise ValueError("addressing.neuron_count: does not equal the sum of range counts")
    if next_id >= 2**32:
        raise ValueError("addressing.neuron_count: neuron ids must fit u32")


def compare(a: dict, b: dict) -> dict:
    if a["identity"]["base_model"] != b["identity"]["base_model"]:
        return {"result": "blocked", "fields": ["identity"]}
    blocked = []
    if a["topology"] != b["topology"]:
        blocked.append("topology")
    if a["addressing"] != b["addressing"]:
        blocked.append("addressing")
    if blocked:
        return {"result": "blocked", "fields": blocked}
    marked = []
    if a["identity"]["repo"] != b["identity"]["repo"]:
        marked.append("repo")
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
