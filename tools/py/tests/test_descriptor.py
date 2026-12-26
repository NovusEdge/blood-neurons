import json
import re
from pathlib import Path
import pytest
from nx_tools import descriptor as D

FIX = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "descriptor"

def load(name):
    return json.loads((FIX / name).read_text())

def test_canonical_json_sorts_keys_and_drops_whitespace():
    assert D.canonical_json({"b": 1, "a": [2, "é"]}) == '{"a":[2,"é"],"b":1}'.encode()

def test_canonical_json_rejects_floats():
    with pytest.raises(ValueError):
        D.canonical_json({"x": 1.5})

def test_hash_ignores_meta_hash():
    d = load("dense_min.json")
    h = D.descriptor_hash(d)
    d2 = json.loads(json.dumps(d)); d2["meta"]["hash"] = "0" * 64
    assert D.descriptor_hash(d2) == h

def test_fixture_hashes_match():
    hashes = load("hashes.json")
    for name, want in hashes.items():
        d = load(name)
        D.validate(d)
        assert D.descriptor_hash(d) == want, name
        assert d["meta"]["hash"] == want, name

@pytest.mark.parametrize("case", load("compare_cases.json"), ids=lambda case: case["name"])
def test_compare_cases(case):
    D.validate(case["a"])
    D.validate(case["b"])
    got = D.compare(case["a"], case["b"])
    assert got == case["want"], case["name"]

@pytest.mark.parametrize("fixture", ["dense_min.json", "moe_min.json"])
def test_address_round_trip(fixture):
    d = load(fixture)
    for nid in range(d["addressing"]["neuron_count"]):
        kind, layer, group, index = D.address_of(d, nid)
        assert D.neuron_id(d, kind, layer, group, index) == nid

def test_validate_rejects_gap_in_ranges():
    d = load("dense_min.json")
    d["addressing"]["ranges"][1]["id_base"] += 1
    with pytest.raises(ValueError, match="addressing.ranges"):
        D.validate(d)

def test_validate_rejects_ranges_out_of_layer_group_order():
    d = load("moe_min.json")
    ranges = d["addressing"]["ranges"]
    ranges[0]["group"], ranges[1]["group"] = 1, 0
    with pytest.raises(ValueError, match="sorted by layer then group"):
        D.validate(d)

@pytest.mark.parametrize("value", [-1, 2**53, 32.0])
def test_validate_rejects_numbers_that_cannot_be_hashed(value):
    d = load("dense_min.json")
    d["topology"]["layer_specs"][0]["mlp_width"] = value
    with pytest.raises(ValueError, match=r"topology\.layer_specs\[0\]\.mlp_width"):
        D.validate(d)

@pytest.mark.parametrize("schema", ["nx.descriptor/1", "nx.descriptor/1.1", "nx.descriptor/1.17"])
def test_validate_accepts_any_minor_with_extra_meta_member(schema):
    d = load("dense_min.json")
    d["schema"] = schema
    d["meta"]["added_later"] = {"a": 1}
    D.validate(d)

@pytest.mark.parametrize("schema", ["nx.descriptor/2", "nx.descriptor/10", "nx.descriptor/1.", "nx.descriptor/1.01",
                                    "nx.descriptor/1.1.1", "nx.descriptor/1\n", "nx.pack/1"])
def test_validate_refuses_other_majors_and_malformed_schema(schema):
    d = load("dense_min.json")
    d["schema"] = schema
    with pytest.raises(ValueError, match="^schema:"):
        D.validate(d)

def nested(depth):
    value = []
    for _ in range(depth):
        value = [value]
    return value

MALFORMED = [
    ("schema", lambda d: d.pop("schema")),
    ("extra", lambda d: d.update(schema="nx.descriptor/1.1", extra=1)),
    ("identity", lambda d: d.update(identity=[])),
    ("identity.extra", lambda d: d["identity"].update(extra=1)),
    ("precision.dtype", lambda d: d["precision"].pop("dtype")),
    ("topology", lambda d: d.pop("topology")),
    ("topology.layer_specs[0]", lambda d: d["topology"]["layer_specs"].__setitem__(0, None)),
    ("topology.layer_specs[1].experts", lambda d: d["topology"]["layer_specs"][1].pop("experts")),
    ("topology.layer_specs[0].kinds[0]", lambda d: d["topology"]["layer_specs"][0].update(kinds=[1])),
    ("addressing.ranges[0]", lambda d: d["addressing"]["ranges"].__setitem__(0, [])),
    ("addressing.ranges[0].kind", lambda d: d["addressing"]["ranges"][0].pop("kind")),
    ("addressing.ranges[0].kind", lambda d: d["addressing"]["ranges"][0].update(kind=1)),
    ("addressing.ranges[0].layer", lambda d: d["addressing"]["ranges"][0].update(layer="0")),
    ("addressing.ranges[0].group", lambda d: d["addressing"]["ranges"][0].update(group=False)),
    ("addressing.ranges[1].count", lambda d: d["addressing"]["ranges"][1].update(count=True)),
    ("addressing.ranges[0].extra", lambda d: d["addressing"]["ranges"][0].update(extra=1)),
    ("identity.base_model", lambda d: d["identity"].update(base_model="../dense-min")),
    ("identity.variant", lambda d: d["identity"].update(variant="BF16")),
    ("sites[0]", lambda d: d.update(sites=[{}])),
    ("meta", lambda d: d.update(meta=None)),
    ("meta.hash", lambda d: d["meta"].update(hash=None)),
    ("meta.hash", lambda d: d["meta"].update(hash="A" * 64)),
    ("$.identity.repo", lambda d: d["identity"].update(repo="\ud800")),
    ("$.meta.deep", lambda d: d["meta"].update(deep=nested(5000))),
]

@pytest.mark.parametrize("path, damage", MALFORMED, ids=[path for path, _ in MALFORMED])
def test_validate_names_the_damaged_field(path, damage):
    d = load("dense_min.json")
    damage(d)
    with pytest.raises(ValueError, match="^" + re.escape(path)):
        D.validate(d)

def test_nesting_limit_is_64_containers_around_a_value():
    d = load("dense_min.json")
    # `meta.deep` sits inside 2 objects, and nested(n) puts its innermost array inside n more.
    d["meta"]["deep"] = nested(62)
    D.validate(d)
    d["meta"]["deep"] = nested(63)
    with pytest.raises(ValueError, match="nested deeper"):
        D.validate(d)

@pytest.mark.parametrize("case", load("canonical_cases.json"), ids=lambda case: case["name"])
def test_canonical_cases(case):
    assert D.canonical_json(case["input"]).hex() == case["canonical_hex"]

def test_canonical_json_rejects_a_lone_surrogate_key():
    with pytest.raises(ValueError, match="surrogate"):
        D.canonical_json({"\ud800": 1})

@pytest.mark.parametrize("root", [None, [], "x", 1])
def test_validate_rejects_non_object_root(root):
    with pytest.raises(ValueError, match=r"^\$:"):
        D.validate(root)

def node_paths(value, prefix=()):
    yield prefix
    children = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, child in children:
        yield from node_paths(child, (*prefix, key))

def test_validate_raises_only_value_error_on_any_damaged_node():
    original = load("moe_min.json")
    for path in list(node_paths(original))[1:]:
        for replacement in (None, [], {}, "x", 0, True, [None], "delete"):
            d = json.loads(json.dumps(original))
            parent = d
            for key in path[:-1]:
                parent = parent[key]
            if replacement == "delete":
                del parent[path[-1]]
            else:
                parent[path[-1]] = replacement
            try:
                D.validate(d)
            except ValueError:
                pass

def test_real_descriptor_validates():
    real = json.loads((FIX.parents[2] / "descriptors" / "qwen3.5-4b" / "bf16.json").read_text())
    D.validate(real)
    assert real["meta"]["hash"] == D.descriptor_hash(real)
    assert real["addressing"]["neuron_count"] == 294912
