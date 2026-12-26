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
                token = (neuron + pole * 16 + rank + (1 if lens == STEER else 9)) % VOCAB
                score = None if lens == STEER else (1 if pole == 0 else -1) * (per_pole - rank) / 4
                yield (lens, neuron, pole, rank, token, score)


def _link_rows(neuron):
    targets = [(WIDTH + neuron, 1), (WIDTH + (neuron + 1) % WIDTH, -1)]
    for target, sign in sorted(targets):
        yield (neuron, target, sign, (neuron + 1) / 10, "weights_only")


def _stat_rows(neuron):
    yield (neuron, 0, "steer_kl", (neuron + 1) / 16)
    yield (neuron, 1, "steer_kl", (neuron + 1) / 32)
    yield (neuron, 0, "supported_BH", float(neuron % 2 == 0))
    yield (neuron, 1, "supported_BH", float(neuron % 4 == 0))


def build(root, bad_link: bool = False) -> None:
    """Write the dataset into `root`. `bad_link` sets link_window to 0, so every link breaks it."""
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
        table("lens", layer, [row for n in neurons for row in _lens_rows(n)])
        table("links", layer, [row for n in neurons if layer + 1 < LAYERS for row in _link_rows(n)])
        table("stats", layer, [row for n in neurons for row in _stat_rows(n)])

    DS.write_manifest(root, {
        "schema": DS.SCHEMA,
        "descriptor_hash": digest,
        "params": {"link_window": 0 if bad_link else 1},
        "enums": {},
        "shards": shards,
        "sources": [{"name": "nx-tiny", "revision": "1", "licence": "apache-2.0"}],
    })


if __name__ == "__main__":
    build(sys.argv[1])
