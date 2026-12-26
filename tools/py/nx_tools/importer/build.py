"""Write the canonical dataset from the sources scripts/data/fetch-sources.sh downloaded.

    uv run python -m nx_tools.importer.build --src /data/src \
        --descriptor descriptors/qwen3.5-4b/bf16.json --out /data/datasets/qwen3.5-4b/bf16 --link-window 4

`--out` must be new: /data does not allow rewriting a file.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .. import dataset as DS
from ..descriptor import descriptor_hash, validate
from . import catalog, upstream

# The revisions scripts/data/fetch-sources.sh downloads.
CATALOG = {"name": "bubskee/qwen3.5-4b-neuron-catalog",
           "revision": "30257a4b4200d851bcabc74343076488e67c3aea", "licence": "apache-2.0"}
UPSTREAM = {"name": "lyramakesmusic/neuron-explorer",
            "revision": "7ec363d2d9686802a1b4aa7c6d8a2627b1759159", "licence": "mit"}
# Redistribution terms of both sources travel with the dataset.
NOTICES = ("catalog/LICENSE", "catalog/NOTICE", "upstream/LICENSE")
# Descriptor and catalog row counts that only the real Qwen3.5-4B sources satisfy.
QWEN_REPO = "Qwen/Qwen3.5-4B"
QWEN_ROWS = (589824, 41963)

# Lens ids are positions in this list: (name, npz file of the upstream token index, score meaning).
LENSES = (("steer", "steer_index", ""), ("logit", "lens_index", ""), ("s", "s_index", ""), ("r", "r_index", ""),
          ("jpp", "jpp_index", ""), ("catalog_s", None, ""), ("measured_drivers", None, "mean signed activation"))
CATALOG_S, DRIVERS = 5, 6


def _table(name: str, *columns) -> pa.Table:
    schema = DS.SCHEMAS[name]
    arrays = [c if isinstance(c, pa.Array) else pa.array(c, field.type) for field, c in zip(schema, columns)]
    return pa.Table.from_arrays(arrays, schema=schema)


def _producer() -> str:
    # The sandbox copy of the repo has no .git, so a run there passes the revision in the environment.
    described = os.environ.get("NX_GIT_DESCRIBE")
    if not described:
        git = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=Path(__file__).parent,
                             capture_output=True, text=True)
        described = git.stdout.strip() or "unknown"
    return f"nx-importer@{described}"


def _scan_catalog(src: Path, layers: int, expect_rows) -> list[str]:
    """Check the row counts before anything is written, and return the confidence_flag labels."""
    rows = supported = 0
    flags = set()
    for layer in range(layers):
        t = pq.read_table(catalog.shard(src, layer), columns=["supported_BH", "confidence_flag"])
        rows += t.num_rows
        supported += sum(t["supported_BH"].to_pylist())
        flags |= set(t["confidence_flag"].to_pylist())
    if expect_rows is not None:
        assert (rows, supported) == tuple(expect_rows), \
            f"catalog rows: {rows} with {supported} supported, expected {expect_rows[0]} with {expect_rows[1]}"
    return sorted(flags)


def _vocab(src: Path, vocab_size: int) -> list[str]:
    texts = json.loads((src / "upstream" / "cache" / "vocab.json").read_bytes())
    assert len(texts) <= vocab_size, f"vocab.json has {len(texts)} tokens, the tokenizer {vocab_size}"
    for token, text in json.loads((src / "catalog" / "vocabulary.json").read_bytes()).items():
        token = int(token)
        assert token < len(texts) and texts[token] == text, \
            f"token {token}: catalog says {text!r}, upstream {texts[token] if token < len(texts) else None!r}"
    return texts


def _lens_table(indexes: dict, rows: pa.Table, layer: int, ids: np.ndarray) -> pa.Table:
    chunks = []  # (lens, neuron, pole, rank, token, score, score is null)

    def add(lens, neuron, pole, rank, token, score=None):
        n = len(token)
        chunks.append((np.full(n, lens, np.uint32), neuron, pole, rank, token,
                       np.zeros(n, np.float32) if score is None else score, np.full(n, score is None)))

    for lens, index in indexes.items():
        for key, pole in upstream.POLE_KEYS:
            tokens = index[key][layer]
            width, k = tokens.shape
            add(lens, np.repeat(ids, k), np.full(width * k, pole, np.uint8), np.tile(np.arange(k), width),
                tokens.ravel())

    neuron = ids[rows["neuron"].to_numpy()]
    pole = catalog.poles(rows)
    row, rank, token = catalog.ranked_tokens(rows, "s_lens_top_token_ids")
    add(CATALOG_S, neuron[row], pole[row], rank, token)
    row, rank, token = catalog.ranked_tokens(rows, "measured_driver_token_ids")
    score_row, score_rank, score = catalog.ranked_tokens(rows, "measured_driver_mean_signed_activations")
    assert np.array_equal(row, score_row) and np.array_equal(rank, score_rank), \
        "measured drivers: token and activation lists differ in length"
    add(DRIVERS, neuron[row], pole[row], rank, token, score.astype(np.float32))

    lens, neuron, pole, rank, token, score, null = (np.concatenate(column) for column in zip(*chunks))
    order = np.lexsort((rank, pole, lens, neuron))
    return _table("lens", lens[order], neuron[order], pole[order], rank[order], token[order],
                  pa.array(score[order], pa.float32(), mask=null[order]))


def _stats_table(steer: dict, act_scale: dict, rows: pa.Table, flags: list[str], layer: int,
                 ids: np.ndarray) -> pa.Table:
    neuron = ids[rows["neuron"].to_numpy()]
    pole = catalog.poles(rows)
    # stat name -> [(neurons, poles, values)]
    stats: dict[str, list] = {}

    def per_neuron(name, pole_code, values):
        stats.setdefault(name, []).append((ids, np.full(len(ids), pole_code, np.uint8), values))

    per_neuron("steer_kl", 0, steer["up_kl"][layer])
    per_neuron("steer_kl", 1, steer["down_kl"][layer])
    # pos is each neuron's largest activation and neg its most negative one, so each belongs to a pole.
    per_neuron("act_scale", 0, act_scale["pos"][layer])
    per_neuron("act_scale", 1, act_scale["neg"][layer])
    for name in (*catalog.BOOLEAN_STATS, *catalog.NUMBER_STATS):
        stats[name] = [(neuron, pole, rows[name].to_numpy(zero_copy_only=False))]
    codes = {label: i for i, label in enumerate(flags)}
    stats["confidence_flag"] = [(neuron, pole, np.array([codes[f] for f in rows["confidence_flag"].to_pylist()]))]

    labels = sorted(stats)
    chunks = [(n, np.full(len(n), code, np.int32), p, np.asarray(v, np.float64))
              for code, name in enumerate(labels) for n, p, v in stats[name]]
    neuron, stat, pole, value = (np.concatenate(column) for column in zip(*chunks))
    order = np.lexsort((pole, stat, neuron))
    return _table("stats", neuron[order], pole[order],
                  pa.DictionaryArray.from_arrays(pa.array(stat[order], pa.int32()), pa.array(labels, pa.utf8())),
                  value[order])


def _links(data: dict, link_window: int, width: int) -> upstream.Links:
    """Both sides of connections.npz as one set of (source, target) rows, sorted."""
    down = upstream.connection_links(data, "down", link_window)
    up = upstream.connection_links(data, "up", link_window)
    down_keys, up_keys = down.key(width), up.key(width)
    both, in_down, in_up = np.intersect1d(down_keys, up_keys, assume_unique=True, return_indices=True)
    assert (down.sign[in_down] == up.sign[in_up]).all(), "a link has different signs in the down and up lists"
    # The two sides z-score |P| along different axes, so their weights differ; the down value is kept.
    print(f"links: {len(down_keys)} down, {len(up_keys)} up, {len(both)} in both, "
          f"{int((down.weight[in_down] != up.weight[in_up]).sum())} with different weights")
    only_up = np.ones(len(up_keys), bool)
    only_up[in_up] = False
    up = up.take(only_up)
    merged = upstream.Links(*(np.concatenate([getattr(down, f), getattr(up, f)])
                              for f in ("source", "target", "sign", "weight")))
    return merged.take(np.argsort(merged.key(width)))


def run(src, descriptor, out, link_window: int, expect_rows) -> None:
    src, descriptor, out = Path(src), Path(descriptor), Path(out)
    descriptor_bytes = descriptor.read_bytes()
    model = json.loads(descriptor_bytes)
    validate(model)
    digest = descriptor_hash(model)
    layers = model["topology"]["layers"]
    ranges = model["addressing"]["ranges"]
    width = ranges[0]["count"]
    # The upstream arrays are [layer, neuron, ...], so the descriptor has to be dense with one width.
    assert not DS.is_moe(model) and [(r["layer"], r["count"], r["id_base"]) for r in ranges] == \
        [(layer, width, layer * width) for layer in range(layers)], "upstream caches need a dense, even-width model"

    cells = upstream.load(src, "layout_writes")["cell"]
    assert cells.shape == (layers, width), f"layout_writes cell is {cells.shape}, the descriptor {(layers, width)}"
    indexes = {lens: upstream.load(src, file) for lens, (_, file, _) in enumerate(LENSES) if file}
    for lens, index in indexes.items():
        for key, _ in upstream.POLE_KEYS:
            assert index[key].shape[:2] == (layers, width), f"{LENSES[lens][1]} {key} is {index[key].shape}"
    act_scale = upstream.load(src, "act_scale")
    flags = _scan_catalog(src, layers, expect_rows)
    texts = _vocab(src, model["tokenizer"]["vocab_size"])

    out.mkdir(parents=True, exist_ok=True)
    (out / "descriptor.json").write_bytes(descriptor_bytes)
    for notice in NOTICES:
        target = out / "licences" / notice.replace("/", "-")
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(src / notice, target)

    producer = _producer()
    both = f"{CATALOG['name']}@{CATALOG['revision']} and {UPSTREAM['name']}@{UPSTREAM['revision']}"
    upstream_only = f"{UPSTREAM['name']}@{UPSTREAM['revision']}"
    shards = []

    def listed(table, layer, rows, sha256, design):
        provenance = {"schema": DS.SCHEMA, "descriptor_hash": digest, "producer": producer, "engine": None,
                      "dtype": model["precision"]["dtype"], "design": design, "prompt_set_hash": None,
                      "seeds": None, "conformance": None}
        shards.append({"table": table, "layer": layer, "group": 0, "path": DS.shard_path(table, layer),
                       "rows": rows, "sha256": sha256, "provenance": provenance})

    def write(name, layer, table, design):
        listed(name, layer, *DS.write_table(out, DS.shard_path(name, layer), table), design)

    count = len(LENSES)
    write("lenses", 0, _table("lenses", range(count), [name for name, _, _ in LENSES],
                              [name for name, _, _ in LENSES],
                              [UPSTREAM["name"] if file else CATALOG["name"] for _, file, _ in LENSES],
                              [score for _, _, score in LENSES]), both)
    write("vocab", 0, _table("vocab", range(len(texts)), texts), upstream_only)

    links = _links(upstream.load(src, "connections"), link_window, width)
    # build_layout.py fills a square grid row by row; map3d.js draws column / (side - 1) and row / (side - 1).
    side = math.isqrt(width - 1) + 1
    for layer in range(layers):
        ids = np.arange(layer * width, (layer + 1) * width, dtype=np.uint32)
        write("neurons", layer, _table("neurons", ids, np.full(width, layer), np.zeros(width), np.arange(width),
                                       pa.repeat(ranges[layer]["kind"], width)), both)
        cell = cells[layer].astype(np.int64)
        xy = np.stack([cell % side, cell // side], axis=1) / max(side - 1, 1)
        listed("layout", layer, *DS.write_layout(out, layer, xy, cell, f"{side}x{side}",
                                                 method="upstream layout_writes cells (down_proj UMAP on a grid)"),
               upstream_only)
        rows = catalog.read_layer(src, layer, width)
        write("lens", layer, _lens_table(indexes, rows, layer, ids), both)
        first, end = np.searchsorted(links.source, [layer * width, (layer + 1) * width])
        part = links.take(slice(first, end))
        write("links", layer, _table("links", part.source, part.target, part.sign, part.weight,
                                     pa.repeat("weights_only", end - first)), upstream_only)
        write("stats", layer, _stats_table(indexes[0], act_scale, rows, flags, layer, ids), both)
        print(f"layer {layer} written", flush=True)

    DS.write_manifest(out, {
        "schema": DS.SCHEMA,
        "descriptor_hash": digest,
        "params": {"link_window": link_window},
        "enums": {"confidence_flag": flags},
        "shards": shards,
        "sources": [CATALOG, UPSTREAM],
    })


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--descriptor", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--link-window", type=int, default=4)
    args = parser.parse_args()
    repo = json.loads(args.descriptor.read_bytes())["identity"]["repo"]
    run(args.src, args.descriptor, args.out, args.link_window, QWEN_ROWS if repo == QWEN_REPO else None)


if __name__ == "__main__":
    main()
