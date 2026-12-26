"""The upstream explorer caches (lyramakesmusic/neuron-explorer, explorer/cache/*.npz).

In the token indexes `up` and `down` are the two steering poles. In connections.npz they are directions: `down` lists
a neuron's targets in later layers, `up` its sources in earlier ones.
"""
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# Array name in the token indexes -> pole code.
POLE_KEYS = (("up", 0), ("down", 1))


def load(src: Path, name: str) -> dict[str, np.ndarray]:
    with np.load(src / "upstream" / "cache" / f"{name}.npz", allow_pickle=False) as z:
        return {key: z[key] for key in z.files}


@dataclass
class Links:
    """Parallel arrays, one entry per link; ids are layer * width + neuron."""
    source: np.ndarray
    target: np.ndarray
    sign: np.ndarray
    weight: np.ndarray

    def key(self, width: int) -> np.ndarray:
        """Orders like (source, target); neuron ids are u32."""
        return (self.source << 32) | self.target

    def take(self, index) -> "Links":
        return Links(self.source[index], self.target[index], self.sign[index], self.weight[index])


def connection_links(data: dict[str, np.ndarray], side: str, window: int) -> Links:
    """The links of one side of connections.npz with 0 < layer gap <= window.

    build_connections.py leaves unfilled top-k slots with sign 0 (and z at -1e9), which is how padding is told apart.
    """
    sign = data[f"{side}_sign"]
    layers, width, _ = sign.shape
    own = np.arange(layers, dtype=np.int64)[:, None, None]
    other = data[f"{side}_layer"].astype(np.int64)
    gap = other - own if side == "down" else own - other
    layer, neuron, slot = np.nonzero((sign != 0) & (gap > 0) & (gap <= window))
    own_id = layer * width + neuron
    other_id = other[layer, neuron, slot] * width + data[f"{side}_n"][layer, neuron, slot]
    source, target = (own_id, other_id) if side == "down" else (other_id, own_id)
    return Links(source, target, sign[layer, neuron, slot].astype(np.int8),
                 data[f"{side}_z"][layer, neuron, slot].astype(np.float32))
