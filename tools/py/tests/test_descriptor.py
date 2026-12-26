import json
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

def test_real_descriptor_validates():
    real = json.loads((FIX.parents[2] / "descriptors" / "qwen3.5-4b" / "bf16.json").read_text())
    D.validate(real)
    assert real["meta"]["hash"] == D.descriptor_hash(real)
    assert real["addressing"]["neuron_count"] == 294912
