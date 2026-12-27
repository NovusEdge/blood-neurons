import json
from pathlib import Path

import numpy as np
import pytest

from nx_tools import pack_ref as P
from nx_tools.make_tiny_pack import build, build_bad
from nx_tools.pack_from_dataset import nearest_rank_p99, quantize_weight

FIXTURES = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "pack"


def test_chunk_bytes_match_the_spec_layout():
    raw = P.encode_chunk(2, [("x", np.array([1, 2, 3], "<u2")), ("w", np.array([-1], "i1"))])
    directory = lambda name, code, count, offset: (
        name.ljust(16, b"\0") + bytes([code]) + bytes(7) + count.to_bytes(8, "little") + offset.to_bytes(8, "little"))
    assert raw == (b"NXC1\x02\x00\x00\x00\x02\x00\x00\x00\x00\x00\x00\x00"
                   + directory(b"x", 3, 3, 96) + directory(b"w", 2, 1, 104)
                   + b"\x01\x00\x02\x00\x03\x00\x00\x00" + b"\xff" + bytes(7))


def test_decode_rejects_misaligned_offset():
    raw = bytearray(P.encode_chunk(1, [("a", np.zeros(3, dtype="<u4"))]))
    raw[16 + 32] += 1
    with pytest.raises(ValueError, match="offset"):
        P.decode_chunk(bytes(raw))


@pytest.mark.parametrize("codec", ["none", "zstd"])
def test_tiny_pack_validates(tmp_path, codec):
    build(tmp_path, codec=codec)
    assert P.validate(tmp_path) == []


def test_manifest_must_be_canonical(tmp_path):
    build(tmp_path, codec="none")
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    (tmp_path / "manifest.json").write_text(json.dumps(manifest, indent=1))
    assert any("canonical" in e for e in P.validate(tmp_path))


def test_flipped_byte_is_caught(tmp_path):
    build(tmp_path, codec="zstd")
    segment = tmp_path / "seg" / "0000.bin"
    data = bytearray(segment.read_bytes())
    data[40] ^= 0xFF
    segment.write_bytes(bytes(data))
    assert any("chunk overview" in e and "sha256" in e for e in P.validate(tmp_path))


def test_segment_limit_splits(tmp_path):
    build(tmp_path, codec="none", seg_limit=4096)
    assert len(list((tmp_path / "seg").iterdir())) > 1
    assert P.validate(tmp_path) == []


def _set(column, index, value):
    def edit(cols):
        changed = cols[column].copy()
        changed[index] = value
        cols[column] = changed
    return edit


def _reverse(column):
    def edit(cols):
        cols[column] = cols[column][::-1]
    return edit


def _swap_link_rows(i, j):
    def edit(cols):
        for column in ("link_nid", "link_dir", "link_other", "link_w", "link_kind"):
            cols[column] = cols[column].copy()
            cols[column][[i, j]] = cols[column][[j, i]]
    return edit


def test_two_kinds_in_one_layer_share_one_map_chunk_key():
    descriptor = {"topology": {"layer_specs": [{"experts": 0}, {"experts": 0}]}, "addressing": {"ranges": [
        {"layer": 0, "group": 0, "count": 8, "id_base": 0}, {"layer": 0, "group": 0, "count": 3, "id_base": 8},
        {"layer": 1, "group": 0, "count": 8, "id_base": 11}]}}
    assert P.map_keys(descriptor) == {"L00": (0, 11), "L01": (11, 8)}


@pytest.mark.parametrize("change, expected", [
    (lambda m: m.update(default_lens=9), "default_lens 9"),
    (lambda m: m["descriptor"]["meta"].update(hash="0" * 64), "meta.hash is missing or does not match"),
    (lambda m: m["descriptor"]["meta"].pop("hash"), "meta.hash is missing"),
    (lambda m: m["stats"].reverse(), "stats are not in ascending"),
    (lambda m: m["lenses"].reverse(), "lenses are not in ascending"),
    (lambda m: m.update(min_reader=3), "below min_reader"),
    # A search would binary search a gap or a disorder into the wrong block.
    (lambda m: m["index"]["firsts"].pop(1), "do not match index.firsts"),
    (lambda m: m["index"]["firsts"].reverse(), "index.firsts must ascend"),
])
def test_validator_checks_manifest_members(tmp_path, change, expected):
    build(tmp_path, codec="none")
    manifest = json.loads((tmp_path / "manifest.json").read_bytes())
    change(manifest)
    (tmp_path / "manifest.json").write_bytes(P.canonical_json(manifest))
    errors = P.validate(tmp_path)
    assert any(expected in e for e in errors), errors


def test_validator_catches_a_header_kind_that_differs_from_the_manifest(tmp_path):
    build(tmp_path, codec="none")
    manifest = json.loads((tmp_path / "manifest.json").read_bytes())
    entry = next(c for c in manifest["chunks"] if c["key"] == "L00")
    entry["kind"] = "vocab_block"
    (tmp_path / "manifest.json").write_bytes(P.canonical_json(manifest))
    errors = P.validate(tmp_path)
    assert any("chunk L00: header kind 2 does not match" in e for e in errors), errors


# Each case is a mistake a packer can make while every hash stays correct.
@pytest.mark.parametrize("key, edit, expected", [
    ("L00", _set("lnk", 1 * 2 * 6 + 5, 16), "lnk: neuron id out of range"),
    ("L00", _set("lnk_w", 5, 3), "pad target"),
    ("L01", _set("tok", 0, 30), "local token id"),
    ("D0000000004", _reverse("lens_nid"), "out of order"),
    ("D0000000004", _set("ids", 1, 3), "outside the block"),
    ("V00000008", _set("global", 0, 1), "ascend across blocks"),
    ("T00000000", _set("post_off", -1, 0), "post_off"),
    ("T00000000", _reverse("post_nid"), "post_nid"),
    ("T00000000", _set("post_pole", 0, 255), "no lens row"),
    ("overview", _reverse("top_b"), "not ordered by brightness"),
    # Neuron 0's rows are 0: 0.75 to 1; 1 and 2: the two kinds of the 0.1 link to 8; 3: 0.1 to 9.
    ("D0000000000", _swap_link_rows(1, 2), "out of order"),
    ("D0000000000", _swap_link_rows(2, 3), "out of order"),
    # The last row is neuron 3's, so flipping it keeps the order and only the ids give it away.
    ("D0000000000", _set("link_dir", -1, 1), "direction contradicts"),
])
def test_validator_catches_bad_content(tmp_path, key, edit, expected):
    build(tmp_path, codec="none", edit=lambda k, cols: edit(cols) if k == key else None)
    errors = P.validate(tmp_path)
    assert any(expected in e for e in errors), errors


def _chunk(pack, key):
    manifest = json.loads((pack / "manifest.json").read_bytes())
    entry = next(c for c in manifest["chunks"] if c["key"] == key)
    return P.decode_chunk(P.read_chunk(pack, manifest, entry))[1]


def _links(cols, neuron):
    """(direction, other, rounded signed weight, kind) of one neuron's detail rows."""
    rows = zip(*(cols[c].tolist() for c in ("link_nid", "link_dir", "link_other", "link_w", "link_kind")))
    return [(direction, other, round(w, 3), kind) for nid, direction, other, w, kind in rows if nid == neuron]


def test_detail_blocks_hold_each_link_under_both_neurons(tmp_path):
    build(tmp_path, codec="none")
    # Neuron 8 is in layer 1 and only ever a target.
    assert _links(_chunk(tmp_path, "D0000000008"), 8) == [(1, 7, -0.8, 1), (1, 0, -0.1, 0), (1, 0, 0.1, 1)]
    # The same-layer link reaches neuron 1's detail rows as incoming.
    assert (1, 0, 0.75, 0) in _links(_chunk(tmp_path, "D0000000000"), 1)


def test_map_tier_derivation(tmp_path):
    build(tmp_path, codec="none")
    layer0, layer1 = _chunk(tmp_path, "L00"), _chunk(tmp_path, "L01")
    # The 0.75 link stays inside layer 0, so it is neither listed nor used as the scale.
    assert layer0["lnk"].reshape(8, 2, 6)[0, 0, :4].tolist() == [8, 8, 9, P.PAD_ID]
    assert float(layer0["lnk_scale"][0]) == float(np.float32(0.8))
    # Catalog membership comes from supported_BH alone: neuron 7 is steered and has no catalog row.
    assert layer0["flags"].tolist() == [7, 4, 5, 4, 7, 4, 5, 0]
    # Neuron 15 was never steered. Neuron 14 holds the p99 value.
    assert layer1["bright"].tolist()[-2:] == [255, 0]
    # Neuron 2's row with pole 255 names local token 0 and must not enter tok.
    assert layer0["tok"].reshape(8, 2, 6)[2, :, :4].tolist() == [[2, 3, 4, P.PAD_ID], [18, 19, 20, P.PAD_ID]]


def test_brightness_percentile_is_nearest_rank():
    # Linear interpolation would give 197.01 on the first.
    assert nearest_rank_p99(range(200)) == 197
    assert nearest_rank_p99(range(100)) == 98
    assert nearest_rank_p99([3.0]) == 3.0


def test_weight_quantization_rounds_halves_away_from_zero():
    assert quantize_weight(0.5, 127.0) == 1 and quantize_weight(-0.5, 127.0) == -1
    assert quantize_weight(2.5, 127.0) == 3
    assert quantize_weight(0.0, 0.0) == 0


@pytest.mark.parametrize("variant, expected", [
    ("min_reader_3", "min_reader"),
    ("truncated_manifest", "manifest parse"),
    ("flipped_chunk", "chunk L00: chunk: sha256"),
    ("unknown_dtype", "unknown dtype 11"),
])
def test_damaged_fixtures_are_reported(variant, expected):
    errors = P.validate(FIXTURES / "bad" / variant)
    assert any(expected in e for e in errors), errors


def test_committed_fixtures_are_current(tmp_path):
    for codec in ("none", "zstd"):
        build(tmp_path / f"tiny_{codec}", codec=codec)
    build_bad(tmp_path / "bad")
    built = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    committed = {p.relative_to(FIXTURES): p.read_bytes() for p in FIXTURES.rglob("*") if p.is_file()}
    assert sorted(built) == sorted(committed)
    assert [str(path) for path in built if built[path] != committed[path]] == []
