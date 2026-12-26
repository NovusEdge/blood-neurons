"""The neuron catalog (bubskee/qwen3.5-4b-neuron-catalog): one parquet shard per layer, one row per (neuron, sign)."""
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

BOOLEAN_STATS = ("supported_BH", "supported_BY", "sampling_stable")
NUMBER_STATS = ("joint_q_BH", "joint_q_BY", "driver_q_BH", "heldout_read_q_BH", "sampling_cosine")
COLUMNS = ["layer", "neuron", "sign", *BOOLEAN_STATS, *NUMBER_STATS, "confidence_flag", "s_lens_top_token_ids",
           "measured_driver_token_ids", "measured_driver_mean_signed_activations"]


def shard(src: Path, layer: int) -> Path:
    return src / "catalog" / "data" / "full" / f"L{layer:02d}.parquet"


def poles(table: pa.Table) -> np.ndarray:
    """Pole code of each row: sign +1 is pole 0 (positive), -1 is pole 1."""
    sign = table["sign"].to_numpy()
    assert np.isin(sign, (1, -1)).all(), "catalog sign must be 1 or -1"
    return np.where(sign == 1, 0, 1).astype(np.uint8)


def read_layer(src: Path, layer: int, width: int) -> pa.Table:
    table = pq.read_table(shard(src, layer), columns=COLUMNS).combine_chunks()
    assert (table["layer"].to_numpy() == layer).all(), f"catalog rows of another layer in L{layer:02d}"
    neuron = table["neuron"].to_numpy()
    assert ((neuron >= 0) & (neuron < width)).all(), f"catalog neuron outside 0..{width - 1} in L{layer:02d}"
    keys = neuron * 2 + poles(table)
    assert len(np.unique(keys)) == len(keys), f"catalog (layer, neuron, sign) is not unique in L{layer:02d}"
    return table


def ranked_tokens(table: pa.Table, column: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Flatten a list column: (row, rank within the row, value). A null list has no entries."""
    lists = table[column].combine_chunks()
    row = pc.list_parent_indices(lists).to_numpy()
    lengths = pc.fill_null(pc.list_value_length(lists), 0).to_numpy()
    starts = np.cumsum(lengths) - lengths
    rank = np.arange(len(row)) - starts[row]
    values = pc.list_flatten(lists).to_numpy(zero_copy_only=False)
    return row, rank, values
