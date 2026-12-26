"""The tiny dataset for specs/fixtures/descriptor/dense_min.json (2 layers x 8 neurons). Byte-stable."""
import json
import sys
from pathlib import Path

import numpy as np
import pyarrow as pa

from . import dataset as DS
from .descriptor import descriptor_hash

DESCRIPTOR = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "descriptor" / "dense_min.json"
LAYERS, WIDTH, VOCAB = 2, 8, 32
STEER, DRIVERS = 0, 1
# Tokens 0 and 2 are never referenced, so a pack's local token ids differ from the tokenizer ids.
USED_TOKENS = [t for t in range(VOCAB) if t not in (0, 2)]
ENUMS = {"confidence_flag": ["ok", "low"]}
SPECIAL_TOKENS = {5: " cat", 6: "\n"}


def _table(name, rows):
    schema = DS.SCHEMAS[name]
    columns = [list(c) for c in zip(*rows)] if rows else [[] for _ in schema]
    arrays = []
    for field, values in zip(schema, columns):
        if pa.types.is_dictionary(field.type):
            labels = sorted(set(values))
            indices = pa.array([labels.index(v) for v in values], field.type.index_type)
            arrays.append(pa.DictionaryArray.from_arrays(indices, pa.array(labels, field.type.value_type)))
        else:
            arrays.append(pa.array(values, field.type))
    return pa.Table.from_arrays(arrays, schema=schema)


def _lens_rows(neuron):
    for lens, per_pole in ((STEER, 3), (DRIVERS, 2)):
        for pole in (0, 1):
            for rank in range(per_pole):
                index = neuron + pole * 16 + rank + (0 if lens == STEER else 8)
                score = None if lens == STEER else (1 if pole == 0 else -1) * (per_pole - rank) / 4
                yield (lens, neuron, pole, rank, USED_TOKENS[index % len(USED_TOKENS)], score)
        if lens == STEER and neuron == 2:  # a row without a pole: in the detail tier, never in the map tier
            yield (lens, neuron, 255, 0, 1, None)


def _link_rows(neuron):
    """Layer 0 links: two into layer 1 with equal weights; neuron 0 also has ties and a same-layer link."""
    weight = (neuron + 1) / 10
    rows = [(neuron, target, sign, weight, "weights_only")
            for target, sign in ((WIDTH + neuron, 1), (WIDTH + (neuron + 1) % WIDTH, -1))]
    if neuron == 0:
        rows.append((0, 1, 1, 0.75, "routing_weighted"))
        rows.append((0, WIDTH, -1, weight, "routing_weighted"))
    yield from sorted(rows, key=lambda r: (r[1], r[4]))


def _stat_rows(neuron):
    """The last neuron of each layer is not in the catalog, and neuron 15 was never steered."""
    yield (neuron, 255, "act_scale", (neuron + 1) / 4)
    in_catalog = neuron % WIDTH != WIDTH - 1
    if in_catalog:
        yield (neuron, 0, "confidence_flag", float(neuron % 2))
        yield (neuron, 1, "confidence_flag", 0.0)
    if neuron != LAYERS * WIDTH - 1:
        yield (neuron, 0, "steer_kl", (neuron + 1) / 16)
        yield (neuron, 1, "steer_kl", (neuron + 1) / 32)
    if in_catalog:
        yield (neuron, 0, "supported_BH", float(neuron % 2 == 0))
        yield (neuron, 1, "supported_BH", float(neuron % 4 == 0))


def build(root, bad_link: bool = False, unsorted: bool = False) -> None:
    """Write the dataset into `root`. `bad_link` sets link_window to 0, so links into layer 1 break it;
    `unsorted` swaps the first two lens rows of layer 0, with the manifest hash matching the file."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    descriptor_bytes = DESCRIPTOR.read_bytes()
    (root / "descriptor.json").write_bytes(descriptor_bytes)
    digest = descriptor_hash(json.loads(descriptor_bytes))
    provenance = {"schema": DS.SCHEMA, "descriptor_hash": digest, "producer": "nx-tiny@1", "engine": None,
                  "dtype": "f32", "design": "tiny-formulas", "prompt_set_hash": None, "seeds": None,
                  "conformance": None}
    shards = []

    def listed(table, layer, rows, sha256):
        shards.append({"table": table, "layer": layer, "group": 0, "path": DS.shard_path(table, layer),
                       "rows": rows, "sha256": sha256, "provenance": provenance})

    def table(name, layer, rows):
        listed(name, layer, *DS.write_table(root, DS.shard_path(name, layer), _table(name, rows)))

    table("lenses", 0, [(STEER, "steer", "steer", "nx-tiny", ""),
                        (DRIVERS, "measured_drivers", "measured_drivers", "nx-tiny", "mean signed activation")])
    table("vocab", 0, [(t, SPECIAL_TOKENS.get(t, f"tok{t}")) for t in range(VOCAB)])
    for layer in range(LAYERS):
        neurons = range(layer * WIDTH, (layer + 1) * WIDTH)
        table("neurons", layer, [(n, layer, 0, n % WIDTH, "mlp") for n in neurons])
        xy = np.array([((i % 4 + 0.5) / 4, (i // 4 + 0.5) / 2) for i in range(WIDTH)], dtype="<f4")
        listed("layout", layer, *DS.write_layout(root, layer, xy, np.arange(WIDTH), "4x2", method="tiny-grid"))
        lens = sorted((row for n in neurons for row in _lens_rows(n)), key=lambda r: (r[1], r[0], r[2], r[3]))
        if unsorted and layer == 0:
            lens[0], lens[1] = lens[1], lens[0]
        table("lens", layer, lens)
        table("links", layer, [row for n in neurons if layer + 1 < LAYERS for row in _link_rows(n)])
        table("stats", layer, [row for n in neurons for row in _stat_rows(n)])

    DS.write_manifest(root, {
        "schema": DS.SCHEMA,
        "descriptor_hash": digest,
        "params": {"link_window": 0 if bad_link else 1},
        "enums": ENUMS,
        "shards": shards,
        "sources": [{"name": "nx-tiny", "revision": "1", "licence": "apache-2.0"}],
    })


if __name__ == "__main__":
    build(sys.argv[1], unsorted="--unsorted" in sys.argv[2:])
