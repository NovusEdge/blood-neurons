"""A miniature source tree for specs/fixtures/descriptor/dense_min.json (2 layers x 8 neurons), in the layout
scripts/data/fetch-sources.sh writes and with the key names and dtypes the probe found."""
import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

LAYERS, WIDTH, VOCAB, K = 2, 8, 32, 3
FLAGS = ["read_and_driver_supported_BH", "sampling_unstable"]


def _tokens(layer, neuron, pole):
    first = (layer * WIDTH + neuron + pole * 16) % (VOCAB - K) + 1
    return [first + rank for rank in range(K)]


def _catalog_shard(path, layer):
    rows = [(neuron, sign) for neuron in range(WIDTH) for sign in (1, -1)]
    n = len(rows)
    poles = [0 if sign == 1 else 1 for _, sign in rows]
    pq.write_table(pa.table({
        "layer": pa.array([layer] * n, pa.int64()),
        "neuron": pa.array([neuron for neuron, _ in rows], pa.int64()),
        "sign": pa.array([sign for _, sign in rows], pa.int64()),
        "supported_BH": [neuron % 2 == 0 for neuron, _ in rows],
        "supported_BY": [neuron % 4 == 0 for neuron, _ in rows],
        "sampling_stable": [True] * n,
        "joint_q_BH": [0.01] * n,
        "joint_q_BY": [0.02] * n,
        "driver_q_BH": [0.03] * n,
        "heldout_read_q_BH": [0.04] * n,
        "sampling_cosine": [0.9] * n,
        "confidence_flag": [FLAGS[pole] for pole in poles],
        "s_lens_top_token_ids": pa.array([_tokens(layer, neuron, pole) for (neuron, _), pole in zip(rows, poles)],
                                         pa.list_(pa.int64())),
        "measured_driver_token_ids": pa.array([[7, 8]] * n, pa.list_(pa.int64())),
        "measured_driver_mean_signed_activations": pa.array([[0.5, 0.25]] * n, pa.list_(pa.float64())),
    }), path)


def _token_index():
    up = np.array([[_tokens(layer, n, 0) for n in range(WIDTH)] for layer in range(LAYERS)], np.int32)
    down = np.array([[_tokens(layer, n, 1) for n in range(WIDTH)] for layer in range(LAYERS)], np.int32)
    return up, down


def _connections(far_link):
    """Layer 0 neuron n writes into layer 1 neuron n. Both lists hold neuron 0's pair, with their own z."""
    shape = (LAYERS, WIDTH, 2)
    data = {}
    for side in ("down", "up"):
        data[f"{side}_z"] = np.full(shape, -60000.0, np.float16)
        data[f"{side}_layer"] = np.zeros(shape, np.int8)
        data[f"{side}_n"] = np.zeros(shape, np.int16)
        data[f"{side}_sign"] = np.zeros(shape, np.int8)

    def put(side, layer, neuron, slot, other_layer, other, sign, z):
        for key, value in (("layer", other_layer), ("n", other), ("sign", sign), ("z", z)):
            data[f"{side}_{key}"][layer, neuron, slot] = value

    for n in range(WIDTH):
        put("down", 0, n, 0, 1, n, -1 if n % 2 else 1, n + 1)
    put("up", 1, 0, 0, 0, 0, 1, 9.0)  # the pair (0, 8) again, with another weight
    put("up", 1, 1, 0, 0, 2, -1, 4.5)  # (2, 9), only in the up list
    if far_link:
        put("down", 0, 0, 1, 3, 0, 1, 5.0)  # three layers up
    data["k"] = np.array(2)
    return data


def write_fake_sources(root, far_link: bool = False):
    cache = root / "upstream" / "cache"
    shards = root / "catalog" / "data" / "full"
    cache.mkdir(parents=True)
    shards.mkdir(parents=True)
    for layer in range(LAYERS):
        _catalog_shard(shards / f"L{layer:02d}.parquet", layer)
    texts = [f"tok{t}" for t in range(VOCAB)]
    (cache / "vocab.json").write_text(json.dumps(texts))
    (root / "catalog" / "vocabulary.json").write_text(json.dumps({str(t): texts[t] for t in (1, 7, 8)}))
    for notice in ("catalog/LICENSE", "catalog/NOTICE", "upstream/LICENSE"):
        (root / notice).write_text(f"text of {notice}\n")

    # A 4 x 2 sheet, each layer in another order.
    cells = np.array([np.roll(np.arange(WIDTH), layer) for layer in range(LAYERS)], np.int16)
    np.savez(cache / "layout_writes.npz", cell=cells)
    up, down = _token_index()
    up[0, 0] = [1, 2, 3]
    kl = np.arange(LAYERS * WIDTH, dtype=np.float32).reshape(LAYERS, WIDTH)
    np.savez(cache / "steer_index.npz", up=up, down=down, up_kl=kl + 1, down_kl=kl + 2, dose=np.array(0.8))
    for name in ("lens_index", "s_index", "r_index", "jpp_index"):
        other_up, other_down = _token_index()
        np.savez(cache / f"{name}.npz", up=other_up, down=other_down)
    np.savez(cache / "act_scale.npz", pos=kl, neg=-2 * kl, tokens=np.array(10240))
    np.savez_compressed(cache / "connections.npz", **_connections(far_link))
    return root
