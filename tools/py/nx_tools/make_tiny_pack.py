"""Builds the tiny pack fixtures from fixed arrays: python -m nx_tools.make_tiny_pack OUT_ROOT [--bad]

OUT_ROOT gets tiny_none/ and tiny_zstd/; with --bad it also gets bad/<variant>/.
"""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np

from . import pack_ref as P

DESCRIPTOR = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "descriptor" / "dense_min.json"
NEURONS, PER_RANGE = 16, 8
TOKENS_PER_POLE, LINKS_PER_DIRECTION, LOD_GRID, XY_SCALE = 6, 6, 24, 65535
VOCAB_BLOCK, INDEX_BLOCK, DETAIL_BLOCK = 8, 8, 4
TEXTS = [f"tok{i}" for i in range(12)]
TEXTS[3], TEXTS[4] = " cat", "\n"
GLOBAL_IDS = [2 * i + 2 for i in range(len(TEXTS))]
STATS = ["steer_kl", "supported_BH", "confidence_flag"]
STEER, DRIVERS = 0, 1


def _lens_rows():
    """(neuron, lens, pole, rank, local token, score), sorted by the first four."""
    rows = []
    for n in range(NEURONS):
        for pole in (0, 1):
            rows += [(n, STEER, pole, rank, (n + 3 * pole + rank) % 12, np.nan) for rank in range(3)]
        for pole in (0, 1):
            rows += [(n, DRIVERS, pole, rank, (2 * n + pole + 5 * rank) % 12, (rank + 1) / (n + 2)) for rank in range(2)]
    return sorted(rows, key=lambda r: r[:4])


def _link_rows():
    """(source, target, signed weight): two links from each layer 0 neuron into layer 1."""
    rows = []
    for i in range(PER_RANGE):
        weight = (i + 1) / 10
        rows.append((i, PER_RANGE + i, weight if i % 2 == 0 else -weight))
        rows.append((i, PER_RANGE + (i + 1) % PER_RANGE, -weight / 2))
    return sorted(rows, key=lambda r: (r[0], -abs(r[2]), r[1]))


def _stat_rows():
    """(neuron, stat id, pole, value)."""
    rows = []
    for n in range(NEURONS):
        rows += [(n, 0, pole, (n * 7 + pole * 3) % 16 / 4) for pole in (0, 1)]
        rows += [(n, 1, pole, float((n + pole) % 3 == 0)) for pole in (0, 1)]
        rows.append((n, 2, 255, float(n % 2)))
    return rows


def _neurons():
    """Quantized position, flags and brightness per neuron."""
    i = np.arange(NEURONS) % PER_RANGE
    x = np.floor(((i % 4) + 0.5) / 4 * XY_SCALE + 0.5).astype("<u2")
    y = np.floor(((i // 4) + 0.5) / 2 * XY_SCALE + 0.5).astype("<u2")
    stats = {(n, stat, pole): v for n, stat, pole, v in _stat_rows()}
    kl_max = np.array([max(stats[n, 0, 0], stats[n, 0, 1]) for n in range(NEURONS)])
    p99 = np.percentile(kl_max, 99)
    bright = np.floor(255 * np.minimum(1, kl_max / p99) + 0.5).astype("u1")
    flags = np.array([int(stats[n, 1, 0]) | int(stats[n, 1, 1]) << 1 | 4 for n in range(NEURONS)], dtype="u1")
    return x, y, flags, bright


def _u1(values):
    return np.array(values, dtype="u1")


def _u4(values):
    return np.array(values, dtype="<u4")


def _rounded_mean(values):
    return (2 * sum(values) + len(values)) // (2 * len(values))


def _overview():
    x, y, flags, bright = _neurons()
    supported, mean_bright, cells = [], [], []
    for r in range(NEURONS // PER_RANGE):
        ids = range(r * PER_RANGE, (r + 1) * PER_RANGE)
        supported.append(sum(1 for n in ids if flags[n] & 3))
        mean_bright.append(_rounded_mean([int(bright[n]) for n in ids]))
        members = {}
        for n in ids:
            cell = int(y[n]) * LOD_GRID // (XY_SCALE + 1), int(x[n]) * LOD_GRID // (XY_SCALE + 1)
            members.setdefault(cell, []).append(int(bright[n]))
        for (cy, cx), values in sorted(members.items()):
            centre = lambda c: ((2 * c + 1) * XY_SCALE + LOD_GRID) // (2 * LOD_GRID)
            cells.append((r, centre(cx), centre(cy), len(values), _rounded_mean(values)))
    top = sorted(range(NEURONS), key=lambda n: (-int(bright[n]), n))[:P.TOP_LIMIT]
    lod_range, lod_x, lod_y, lod_n, lod_b = zip(*cells)
    return [("r_supported", _u4(supported)), ("r_bright", _u1(mean_bright)), ("lod_range", _u4(lod_range)),
            ("lod_x", np.array(lod_x, "<u2")), ("lod_y", np.array(lod_y, "<u2")), ("lod_n", _u4(lod_n)),
            ("lod_b", _u1(lod_b)), ("top_id", _u4(top)), ("top_b", _u1([bright[n] for n in top]))]


def _map_layer(layer):
    first = layer * PER_RANGE
    part = slice(first, first + PER_RANGE)
    x, y, flags, bright = (column[part] for column in _neurons())
    tok = np.full((PER_RANGE, 2, TOKENS_PER_POLE), P.PAD_ID, dtype="<u4")
    for n, lens, pole, rank, token, _ in _lens_rows():
        if lens == STEER and first <= n < first + PER_RANGE:
            tok[n - first, pole, rank] = token
    links = {}
    for source, target, weight in _link_rows():
        links.setdefault((source, 0), []).append((target, weight))
        links.setdefault((target, 1), []).append((source, weight))
    in_layer = {(n, d): sorted(rows, key=lambda r: (-abs(r[1]), r[0]))[:LINKS_PER_DIRECTION]
                for (n, d), rows in links.items() if first <= n < first + PER_RANGE}
    scale = max((abs(w) for rows in in_layer.values() for _, w in rows), default=0.0)
    lnk = np.full((PER_RANGE, 2, LINKS_PER_DIRECTION), P.PAD_ID, dtype="<u4")
    lnk_w = np.zeros((PER_RANGE, 2, LINKS_PER_DIRECTION), dtype="i1")
    for (n, direction), rows in in_layer.items():
        for rank, (other, weight) in enumerate(rows):
            lnk[n - first, direction, rank] = other
            lnk_w[n - first, direction, rank] = int(np.sign(weight) * np.floor(127 * abs(weight) / scale + 0.5))
    return [("x", x), ("y", y), ("flags", flags), ("bright", bright), ("tok", tok.ravel()), ("lnk", lnk.ravel()),
            ("lnk_w", lnk_w.ravel()), ("lnk_scale", np.array([scale], "<f4"))]


def _detail_block(first):
    in_block = lambda row: first <= row[0] < first + DETAIL_BLOCK
    lens = list(filter(in_block, _lens_rows()))
    links = list(filter(in_block, _link_rows()))
    stats = list(filter(in_block, _stat_rows()))
    return [("ids", _u4([first, DETAIL_BLOCK])),
            ("lens_nid", _u4([r[0] for r in lens])), ("lens_id", _u1([r[1] for r in lens])),
            ("lens_pole", _u1([r[2] for r in lens])), ("lens_tok", _u4([r[4] for r in lens])),
            ("lens_score", np.array([r[5] for r in lens], "<f4")),
            ("link_src", _u4([r[0] for r in links])), ("link_dst", _u4([r[1] for r in links])),
            ("link_w", np.array([r[2] for r in links], "<f4")),
            ("stat_nid", _u4([r[0] for r in stats])), ("stat_pole", _u1([r[2] for r in stats])),
            ("stat_id", np.array([r[1] for r in stats], "<u2")), ("stat_v", np.array([r[3] for r in stats], "<f4"))]


def _vocab_block(first):
    texts = [t.encode() for t in TEXTS[first:first + VOCAB_BLOCK]]
    offsets = np.cumsum([0] + [len(t) for t in texts])
    return [("ids", _u4([first, len(texts)])), ("global", _u4(GLOBAL_IDS[first:first + VOCAB_BLOCK])),
            ("txt_off", _u4(offsets)), ("txt", np.frombuffer(b"".join(texts), "u1"))]


def _token_index(first):
    count = min(INDEX_BLOCK, len(TEXTS) - first)
    offsets, postings = [0], []
    for token in range(first, first + count):
        rows = sorted((lens, rank, n, pole) for n, lens, pole, rank, t, _ in _lens_rows() if t == token)
        postings += rows
        offsets.append(len(postings))
    return [("ids", _u4([first, count])), ("post_off", _u4(offsets)), ("post_nid", _u4([p[2] for p in postings])),
            ("post_lens", _u1([p[0] for p in postings])), ("post_pole", _u1([p[3] for p in postings]))]


def _chunks():
    """(kind name, key, columns) in manifest order."""
    yield "overview", "overview", _overview()
    for layer in range(NEURONS // PER_RANGE):
        yield "map_layer", f"L{layer:02d}", _map_layer(layer)
    for first in range(0, NEURONS, DETAIL_BLOCK):
        yield "detail_block", f"D{first:010d}", _detail_block(first)
    for first in range(0, len(TEXTS), VOCAB_BLOCK):
        yield "vocab_block", f"V{first:08d}", _vocab_block(first)
    for first in range(0, len(TEXTS), INDEX_BLOCK):
        yield "token_index", f"T{first:08d}", _token_index(first)


def build(out, codec, seg_limit=P.SEG_LIMIT, edit=None) -> dict:
    """Writes the pack to `out`. `edit(key, cols)` may change a chunk's columns (dict) before it is written."""
    writer = P.PackWriter(out, seg_limit)
    for kind, key, cols in _chunks():
        cols = dict(cols)
        if edit:
            edit(key, cols)
        writer.add(P.TIERS[kind], kind, key, P.encode_chunk(P.KINDS[kind], list(cols.items())), codec)
    return writer.finish({
        "descriptor": json.loads(DESCRIPTOR.read_bytes()),
        "params": {"link_window": 4, "map_tokens_per_pole": TOKENS_PER_POLE,
                   "map_links_per_direction": LINKS_PER_DIRECTION, "lod_grid": LOD_GRID, "xy_scale": XY_SCALE},
        "lenses": [{"id": STEER, "name": "steer", "kind": "steer", "score": ""},
                   {"id": DRIVERS, "name": "measured_drivers", "kind": "measured_drivers", "score": "mean_signed_activation"}],
        "default_lens": STEER,
        "stats": STATS,
        "enums": {"confidence_flag": ["ok", "low"]},
        "vocab": {"local_count": len(TEXTS), "block": VOCAB_BLOCK},
        "index": {"block": INDEX_BLOCK},
        "sources": [{"name": "nx/dense-min", "revision": "0" * 40, "licence": "apache-2.0"}],
        "notices": ["Synthetic test data."],
    })


def _rewrite_manifest(pack_dir, manifest):
    (pack_dir / "manifest.json").write_bytes(P.canonical_json(manifest))


def _flip_byte(pack_dir, entry, at):
    path = pack_dir / f"seg/{entry['seg']:04d}.bin"
    data = bytearray(path.read_bytes())
    data[entry["offset"] + at] ^= 0xFF
    path.write_bytes(data)


def build_bad(root):
    """Damaged copies of the uncompressed tiny pack, one defect each."""
    packs = {name: root / name for name in ("min_reader_2", "truncated_manifest", "flipped_chunk", "unknown_dtype")}
    manifests = {name: build(path, codec="none") for name, path in packs.items()}

    _rewrite_manifest(packs["min_reader_2"], dict(manifests["min_reader_2"], min_reader=2))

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
