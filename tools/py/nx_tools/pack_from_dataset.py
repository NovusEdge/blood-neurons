"""Reference packer, nx.dataset/1 to nx.pack: python -m nx_tools.pack_from_dataset DATASET_DIR PACK_DIR

Follows "Derivation" in specs/pack-format.md and holds the whole dataset in memory, so it is for tiny datasets.
Python floats are binary64 and float32 columns arrive widened, which is the arithmetic the spec requires.
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.ipc as ipc
from safetensors.numpy import load_file

from . import dataset as DS
from . import pack_ref as P

TOKENS_PER_POLE, LINKS_PER_DIRECTION, LOD_GRID, XY_SCALE = 6, 6, 24, 65535
INDEX_BYTES = 512 * 1024
CANONICAL_NAN = np.frombuffer((0x7FC00000).to_bytes(4, "little"), "<f4")[0]


def nearest_rank_p99(values):
    ordered = sorted(values)
    return ordered[(99 * len(ordered) + 99) // 100 - 1] if ordered else 0.0


def quantize_position(value):
    return math.floor(value * XY_SCALE + 0.5)


def brightness(kl_max, p99):
    if kl_max is None or p99 <= 0:
        return 0
    return math.floor(255 * min(1.0, max(0.0, kl_max) / p99) + 0.5)


def quantize_weight(weight, scale):
    if scale == 0:
        return 0
    magnitude = math.floor(127 * abs(weight) / scale + 0.5)
    return -magnitude if weight < 0 else magnitude


def _u1(values):
    return np.array(values, dtype="u1")


def _u2(values):
    return np.array(values, dtype="<u2")


def _u4(values):
    return np.array(values, dtype="<u4")


def _f4(values):
    return np.array(values, dtype="<f4")


def _rows(root, shards, table):
    """Every row of one table, in the order of the shards' (layer, group), which is neuron id order."""
    rows = []
    for shard in sorted((s for s in shards if s["table"] == table), key=lambda s: (s["layer"], s["group"])):
        with pa.memory_map(str(root / shard["path"])) as source:
            rows += ipc.open_file(source).read_all().to_pylist()
    return rows


def _lens_rows(rows, pack_lens_id, local_id):
    """(neuron, lens, pole, rank, local token, score) sorted by the first four; rank is the row's position."""
    ordered = sorted(rows, key=lambda r: (r["neuron"], pack_lens_id[r["lens"]], r["pole"], r["rank"]))
    out, previous, rank = [], None, 0
    for r in ordered:
        group = r["neuron"], pack_lens_id[r["lens"]], r["pole"]
        rank = rank + 1 if group == previous else 0
        previous = group
        score = CANONICAL_NAN if r["score"] is None else r["score"]
        out.append((*group, rank, local_id[r["token"]], score))
    return out


def _link_rows(rows):
    """(neuron, direction, other, signed weight, kind code): each dataset row under both of its neurons."""
    out = []
    for r in rows:
        weight = r["sign"] * r["weight"] if r["weight"] else 0.0
        kind = P.LINK_KIND_CODES[r["kind"]]
        out.append((r["source"], 0, r["target"], weight, kind))
        out.append((r["target"], 1, r["source"], weight, kind))
    return sorted(out, key=lambda r: (r[0], r[1], -abs(r[3]), r[2], r[4]))


def _stat_rows(rows, stat_id):
    """(neuron, stat id, pole, value)."""
    out = []
    for r in rows:
        with np.errstate(over="ignore"):
            value = np.float32(r["value"])
        if not np.isfinite(value):
            raise ValueError(f"stat {r['stat']} of neuron {r['neuron']}: {r['value']} does not fit float32")
        out.append((r["neuron"], stat_id[r["stat"]], r["pole"], value))
    return sorted(out, key=lambda r: r[:3])


class _Derived:
    """The dataset turned into pack rows; each method returns the columns of one chunk."""

    def __init__(self, root: Path):
        errors = DS.validate(root)
        if errors:
            raise ValueError("invalid dataset: " + "; ".join(errors))
        self.descriptor = json.loads((root / "descriptor.json").read_bytes())
        self.manifest = json.loads((root / "manifest.json").read_bytes())
        shards = self.manifest["shards"]
        self.neuron_count = self.descriptor["addressing"]["neuron_count"]
        self.blocks = P.map_keys(self.descriptor)
        self.layer_of = [r["layer"] for r in self.descriptor["addressing"]["ranges"] for _ in range(r["count"])]

        lenses = sorted(_rows(root, shards, "lenses"), key=lambda r: r["lens"])
        if len(lenses) > 256:
            raise ValueError(f"{len(lenses)} lenses, a pack holds at most 256")
        keep_ids = all(r["lens"] < 256 for r in lenses)
        pack_lens_id = {r["lens"]: r["lens"] if keep_ids else i for i, r in enumerate(lenses)}
        self.lenses = [{"id": pack_lens_id[r["lens"]], "name": r["name"], "kind": r["kind"], "score": r["score"]}
                       for r in lenses]
        steer = [lens["id"] for lens in self.lenses if lens["kind"] == "steer"]
        self.default_lens = min(steer or [lens["id"] for lens in self.lenses])

        lens = _rows(root, shards, "lens")
        text = {r["token"]: r["text"] for r in _rows(root, shards, "vocab")}
        self.tokens = sorted({r["token"] for r in lens})
        self.texts = [text[t].encode() for t in self.tokens]
        self.lens = _lens_rows(lens, pack_lens_id, {t: i for i, t in enumerate(self.tokens)})

        stats = _rows(root, shards, "stats")
        self.stat_names = sorted({r["stat"] for r in stats})
        self.stats = _stat_rows(stats, {name: i for i, name in enumerate(self.stat_names)})
        self.links = _link_rows(_rows(root, shards, "links"))

        self._derive_neurons(root, shards, stats)

    def _derive_neurons(self, root, shards, stats):
        self.x, self.y = [0] * self.neuron_count, [0] * self.neuron_count
        first_id = {}
        for r in self.descriptor["addressing"]["ranges"]:
            first_id.setdefault((r["layer"], r["group"]), r["id_base"])
        for shard in (s for s in shards if s["table"] == "layout"):
            first = first_id[shard["layer"], shard["group"]]
            for i, (x, y) in enumerate(load_file(root / shard["path"])["xy"].tolist()):
                self.x[first + i], self.y[first + i] = quantize_position(x), quantize_position(y)

        self.flags = [0] * self.neuron_count
        kl_max = {}
        for r in stats:
            n = r["neuron"]
            if r["stat"] == "steer_kl":
                kl_max[n] = max(kl_max.get(n, r["value"]), r["value"])
            elif r["stat"] == "supported_BH":
                self.flags[n] |= 4
                if r["value"] == 1 and r["pole"] in (0, 1):
                    self.flags[n] |= 1 << r["pole"]
        p99 = nearest_rank_p99(kl_max.values())
        self.bright = [brightness(kl_max.get(n), p99) for n in range(self.neuron_count)]

    def overview(self):
        supported, mean_bright, cells = [], [], []
        mean = lambda values: (2 * sum(values) + len(values)) // (2 * len(values))
        centre = lambda c: ((2 * c + 1) * XY_SCALE + LOD_GRID) // (2 * LOD_GRID)
        for block, (first, count) in enumerate(self.blocks.values()):
            ids = range(first, first + count)
            supported.append(sum(1 for n in ids if self.flags[n] & 3))
            mean_bright.append(mean([self.bright[n] for n in ids]))
            members = {}
            for n in ids:
                cell = self.y[n] * LOD_GRID // (XY_SCALE + 1), self.x[n] * LOD_GRID // (XY_SCALE + 1)
                members.setdefault(cell, []).append(self.bright[n])
            for (cy, cx), values in sorted(members.items()):
                cells.append((block, centre(cx), centre(cy), len(values), mean(values)))
        top = sorted(range(self.neuron_count), key=lambda n: (-self.bright[n], n))[:P.TOP_LIMIT]
        lod_range, lod_x, lod_y, lod_n, lod_b = zip(*cells)
        return [("r_supported", _u4(supported)), ("r_bright", _u1(mean_bright)), ("lod_range", _u4(lod_range)),
                ("lod_x", _u2(lod_x)), ("lod_y", _u2(lod_y)), ("lod_n", _u4(lod_n)), ("lod_b", _u1(lod_b)),
                ("top_id", _u4(top)), ("top_b", _u1([self.bright[n] for n in top]))]

    def map_layer(self, first, count):
        ids = range(first, first + count)
        tok = np.full((count, 2, TOKENS_PER_POLE), P.PAD_ID, dtype="<u4")
        for n, lens, pole, rank, token, _ in self.lens:
            if lens == self.default_lens and n in ids and pole in (0, 1) and rank < TOKENS_PER_POLE:
                tok[n - first, pole, rank] = token
        ranked = {}  # (neuron, direction) to its links into other layers, already in rank order
        for n, direction, other, weight, _ in self.links:
            if n in ids and self.layer_of[other] != self.layer_of[n]:
                ranked.setdefault((n, direction), []).append((other, weight))
        kept = {key: rows[:LINKS_PER_DIRECTION] for key, rows in ranked.items()}
        scale = float(np.float32(max((abs(w) for rows in kept.values() for _, w in rows), default=0.0)))
        lnk = np.full((count, 2, LINKS_PER_DIRECTION), P.PAD_ID, dtype="<u4")
        lnk_w = np.zeros((count, 2, LINKS_PER_DIRECTION), dtype="i1")
        for (n, direction), rows in kept.items():
            for rank, (other, weight) in enumerate(rows):
                lnk[n - first, direction, rank] = other
                lnk_w[n - first, direction, rank] = quantize_weight(weight, scale)
        part = slice(first, first + count)
        return [("x", _u2(self.x[part])), ("y", _u2(self.y[part])), ("flags", _u1(self.flags[part])),
                ("bright", _u1(self.bright[part])), ("tok", tok.ravel()), ("lnk", lnk.ravel()),
                ("lnk_w", lnk_w.ravel()), ("lnk_scale", _f4([scale]))]

    def detail_block(self, first, count):
        in_block = lambda row: first <= row[0] < first + count
        lens = list(filter(in_block, self.lens))
        links = list(filter(in_block, self.links))
        stats = list(filter(in_block, self.stats))
        return [("ids", _u4([first, count])),
                ("lens_nid", _u4([r[0] for r in lens])), ("lens_id", _u1([r[1] for r in lens])),
                ("lens_pole", _u1([r[2] for r in lens])), ("lens_tok", _u4([r[4] for r in lens])),
                ("lens_score", _f4([r[5] for r in lens])),
                ("link_nid", _u4([r[0] for r in links])), ("link_dir", _u1([r[1] for r in links])),
                ("link_other", _u4([r[2] for r in links])), ("link_w", _f4([r[3] for r in links])),
                ("link_kind", _u1([r[4] for r in links])),
                ("stat_nid", _u4([r[0] for r in stats])), ("stat_pole", _u1([r[2] for r in stats])),
                ("stat_id", _u2([r[1] for r in stats])), ("stat_v", _f4([r[3] for r in stats]))]

    def vocab_block(self, first, block):
        texts = self.texts[first:first + block]
        offsets = np.cumsum([0] + [len(t) for t in texts])
        return [("ids", _u4([first, len(texts)])), ("global", _u4(self.tokens[first:first + block])),
                ("txt_off", _u4(offsets)), ("txt", np.frombuffer(b"".join(texts), "u1"))]

    def index_firsts(self, index_bytes):
        """First local id of each token index block (specs/pack-format.md, `token_index`)."""
        postings = [0] * len(self.tokens)
        for row in self.lens:
            postings[row[4]] += 1
        firsts, size = [], 0
        for token, count in enumerate(postings):
            cost = 6 * count + 4
            if not firsts or size + cost > index_bytes:
                firsts.append(token)
                size = 0
            size += cost
        return firsts

    def token_index(self, first, count):
        postings_of = {}
        for n, lens, pole, rank, token, _ in self.lens:
            if first <= token < first + count:
                postings_of.setdefault(token, []).append((lens, rank, n, pole))
        offsets, postings = [0], []
        for token in range(first, first + count):
            postings += sorted(postings_of.get(token, []))
            offsets.append(len(postings))
        return [("ids", _u4([first, count])), ("post_off", _u4(offsets)), ("post_nid", _u4([p[2] for p in postings])),
                ("post_lens", _u1([p[0] for p in postings])), ("post_pole", _u1([p[3] for p in postings]))]


def build(dataset_dir, out, *, vocab_block, index_bytes, detail_neurons, codec="zstd", seg_limit=P.SEG_LIMIT,
          edit=None) -> dict:
    """Writes the pack to `out` and returns its manifest.

    `edit(key, cols)` may change a chunk's columns (dict) before it is written; tests use it to damage a pack.
    """
    d = _Derived(Path(dataset_dir))
    local_count = len(d.tokens)
    chunks = [("overview", "overview", d.overview())]  # in manifest order
    chunks += [("map_layer", key, d.map_layer(*span)) for key, span in sorted(d.blocks.items())]
    chunks += [("detail_block", f"D{first:010d}", d.detail_block(first, min(detail_neurons, d.neuron_count - first)))
               for first in range(0, d.neuron_count, detail_neurons)]
    chunks += [("vocab_block", f"V{first:08d}", d.vocab_block(first, vocab_block))
               for first in range(0, local_count, vocab_block)]
    firsts = d.index_firsts(index_bytes)
    chunks += [("token_index", f"T{first:08d}", d.token_index(first, end - first))
               for first, end in zip(firsts, firsts[1:] + [local_count])]

    writer = P.PackWriter(out, seg_limit)
    for kind, key, cols in chunks:
        cols = dict(cols)
        if edit:
            edit(key, cols)
        writer.add(P.TIERS[kind], kind, key, P.encode_chunk(P.KINDS[kind], list(cols.items())), codec)
    return writer.finish({
        "descriptor": d.descriptor,
        "params": {"link_window": d.manifest["params"]["link_window"], "map_tokens_per_pole": TOKENS_PER_POLE,
                   "map_links_per_direction": LINKS_PER_DIRECTION, "lod_grid": LOD_GRID, "xy_scale": XY_SCALE},
        "lenses": sorted(d.lenses, key=lambda lens: lens["id"]),
        "default_lens": d.default_lens,
        "stats": d.stat_names,
        "enums": d.manifest["enums"],
        "vocab": {"local_count": local_count, "block": vocab_block},
        "index": {"firsts": firsts},
        "sources": d.manifest["sources"],
        "notices": [f"{s['name']} {s['revision']}: {s['licence']}" for s in d.manifest["sources"]],
    })


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build an app pack from a small canonical dataset.")
    parser.add_argument("dataset_dir", type=Path)
    parser.add_argument("pack_dir", type=Path)
    parser.add_argument("--codec", choices=("zstd", "none"), default="zstd")
    parser.add_argument("--vocab-block", type=int, default=8192)
    parser.add_argument("--index-bytes", type=int, default=INDEX_BYTES)
    parser.add_argument("--detail-neurons", type=int, default=64, help="neurons per detail block")
    args = parser.parse_args(argv)
    build(args.dataset_dir, args.pack_dir, codec=args.codec, vocab_block=args.vocab_block,
          index_bytes=args.index_bytes, detail_neurons=args.detail_neurons)


if __name__ == "__main__":
    main()
