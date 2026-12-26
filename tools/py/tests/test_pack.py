import json
from pathlib import Path

import numpy as np
import pytest

from nx_tools import pack_ref as P
from nx_tools.make_tiny_pack import build, build_bad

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


def _tie_first_two_links(cols):
    for column in ("link_dst", "link_w"):
        cols[column] = cols[column].copy()
    cols["link_w"][:2] = 0.5
    cols["link_dst"][:2] = sorted(cols["link_dst"][:2], reverse=True)


def test_two_kinds_in_one_layer_share_one_map_chunk_key():
    descriptor = {"topology": {"layer_specs": [{"experts": 0}, {"experts": 0}]}, "addressing": {"ranges": [
        {"layer": 0, "group": 0, "count": 8, "id_base": 0}, {"layer": 0, "group": 0, "count": 3, "id_base": 8},
        {"layer": 1, "group": 0, "count": 8, "id_base": 11}]}}
    assert P.map_keys(descriptor) == {"L00": (0, 11), "L01": (11, 8)}


@pytest.mark.parametrize("change, expected", [
    (lambda m: m.update(default_lens=9), "default_lens 9"),
    (lambda m: m["descriptor"]["meta"].update(hash="0" * 64), "meta.hash does not match"),
    (lambda m: m.update(min_reader=2), "below min_reader"),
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
    ("L01", _set("tok", 0, 12), "local token id"),
    ("D0000000004", _reverse("lens_nid"), "out of order"),
    ("D0000000004", _set("ids", 1, 3), "outside the block"),
    ("V00000008", _set("global", 0, 1), "ascend across blocks"),
    ("T00000000", _set("post_off", -1, 0), "post_off"),
    ("T00000000", _reverse("post_nid"), "post_nid"),
    ("overview", _reverse("top_id"), "not ordered by brightness"),
    # Neuron 0's two links, given equal weights and descending targets.
    ("D0000000000", _tie_first_two_links, "out of order"),
])
def test_validator_catches_bad_content(tmp_path, key, edit, expected):
    build(tmp_path, codec="none", edit=lambda k, cols: edit(cols) if k == key else None)
    errors = P.validate(tmp_path)
    assert any(expected in e for e in errors), errors


@pytest.mark.parametrize("variant, expected", [
    ("min_reader_2", "min_reader"),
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
