"""Builds the tiny pack fixtures from the tiny dataset: python -m nx_tools.make_tiny_pack OUT_ROOT [--bad]

OUT_ROOT gets tiny_none/ and tiny_zstd/; with --bad it also gets bad/<variant>/.
"""
import argparse
import hashlib
import shutil
from pathlib import Path

from . import pack_from_dataset
from . import pack_ref as P

DATASET = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "dataset" / "tiny"
# INDEX_BYTES is small enough that the tiny dataset needs several index blocks of unequal size.
VOCAB_BLOCK, INDEX_BYTES, DETAIL_BLOCK = 8, 160, 4


def build(out, codec, seg_limit=P.SEG_LIMIT, edit=None) -> dict:
    return pack_from_dataset.build(DATASET, out, codec=codec, seg_limit=seg_limit, edit=edit,
                                   vocab_block=VOCAB_BLOCK, index_bytes=INDEX_BYTES, detail_neurons=DETAIL_BLOCK)


def _rewrite_manifest(pack_dir, manifest):
    (pack_dir / "manifest.json").write_bytes(P.canonical_json(manifest))


def _flip_byte(pack_dir, entry, at):
    path = pack_dir / f"seg/{entry['seg']:04d}.bin"
    data = bytearray(path.read_bytes())
    data[entry["offset"] + at] ^= 0xFF
    path.write_bytes(data)


def build_bad(root):
    """Damaged copies of the uncompressed tiny pack, one defect each."""
    packs = {name: root / name for name in ("min_reader_3", "truncated_manifest", "flipped_chunk", "unknown_dtype")}
    manifests = {name: build(path, codec="none") for name, path in packs.items()}

    _rewrite_manifest(packs["min_reader_3"], dict(manifests["min_reader_3"], min_reader=3))

    manifest_path = packs["truncated_manifest"] / "manifest.json"
    data = manifest_path.read_bytes()
    manifest_path.write_bytes(data[:len(data) // 2])

    map_entry = next(c for c in manifests["flipped_chunk"]["chunks"] if c["kind"] == "map_layer")
    _flip_byte(packs["flipped_chunk"], map_entry, map_entry["length"] // 2)

    # Every hash is recomputed, so only the chunk decoder can notice the dtype.
    manifest = manifests["unknown_dtype"]
    entry = next(c for c in manifest["chunks"] if c["kind"] == "map_layer")
    segment = manifest["segments"][entry["seg"]]
    path = packs["unknown_dtype"] / segment["path"]
    data = bytearray(path.read_bytes())
    data[entry["offset"] + 16 + 16] = 11
    path.write_bytes(data)
    entry["sha256"] = hashlib.sha256(data[entry["offset"]:entry["offset"] + entry["length"]]).hexdigest()
    segment["sha256"] = hashlib.sha256(data).hexdigest()
    _rewrite_manifest(packs["unknown_dtype"], manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the tiny pack fixtures.")
    parser.add_argument("out_root", type=Path)
    parser.add_argument("--bad", action="store_true", help="also write the damaged variants under bad/")
    args = parser.parse_args(argv)
    for codec in ("none", "zstd"):
        out = args.out_root / f"tiny_{codec}"
        shutil.rmtree(out, ignore_errors=True)
        build(out, codec=codec)
    if args.bad:
        shutil.rmtree(args.out_root / "bad", ignore_errors=True)
        build_bad(args.out_root / "bad")


if __name__ == "__main__":
    main()
