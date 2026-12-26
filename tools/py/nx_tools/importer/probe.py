"""Print the shapes and invariants of the fetched sources, to check the importer's assumptions against real data.

    uv run python -m nx_tools.importer.probe --src /data/src
"""
import argparse
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .catalog import COLUMNS
from .upstream import connection_links


def probe_npz(path: Path) -> None:
    with np.load(path, allow_pickle=False) as z:
        for key in z.files:
            a = z[key]
            extra = f" min {a.min()} max {a.max()}" if a.size else ""
            print(f"  {path.name} {key}: {a.dtype} {a.shape}{extra}")


def probe_catalog(src: Path) -> None:
    rows = supported = 0
    keys_unique = True
    flags: set[str] = set()
    nulls: dict[str, int] = {}
    list_lengths: dict[str, set[int]] = {}
    for path in sorted((src / "catalog" / "data" / "full").glob("L*.parquet")):
        t = pq.read_table(path, columns=COLUMNS)
        rows += t.num_rows
        supported += pc.sum(t["supported_BH"]).as_py()
        key = t["neuron"].to_numpy() * 2 + (t["sign"].to_numpy() < 0)
        keys_unique &= len(np.unique(key)) == t.num_rows and len(np.unique(t["layer"].to_numpy())) == 1
        flags |= set(pc.unique(t["confidence_flag"]).to_pylist())
        for name in COLUMNS:
            column = t[name].combine_chunks()
            nulls[name] = nulls.get(name, 0) + column.null_count
            if pa.types.is_list(column.type):
                list_lengths.setdefault(name, set()).update(pc.list_value_length(column).unique().to_pylist())
            elif pa.types.is_floating(column.type):
                nulls[name] += pc.sum(pc.is_nan(column)).as_py() or 0
    print(f"  rows {rows}, supported_BH {supported}, (layer, neuron, sign) unique {keys_unique}")
    print(f"  confidence_flag {sorted(flags, key=str)}")
    print(f"  null or NaN per column: {({k: v for k, v in nulls.items() if v})}")
    print(f"  list lengths: {({k: sorted(v, key=str) for k, v in list_lengths.items()})}")


def probe_cells(path: Path) -> None:
    with np.load(path, allow_pickle=False) as z:
        cell = z["cell"]
    ok = all((np.sort(row) == np.arange(cell.shape[1])).all() for row in cell)
    print(f"  every layer's cells are a permutation of 0..{cell.shape[1] - 1}: {ok}")


def probe_connections(path: Path) -> None:
    with np.load(path, allow_pickle=False) as z:
        data = {key: z[key] for key in z.files}
    layers, width = data["down_z"].shape[:2]
    for side in ("down", "up"):
        pad = data[f"{side}_sign"] == 0
        print(f"  {side}: padding entries {pad.sum()}, padding z {np.unique(data[f'{side}_z'][pad])[:4]}, "
              f"negative z outside padding {(data[f'{side}_z'][~pad] < 0).sum()}")
        own = np.arange(layers)[:, None, None]
        gap = data[f"{side}_layer"].astype(int) - own
        real = gap[~pad]
        print(f"  {side}: other layer minus own layer, min {real.min()} max {real.max()}")
    down = connection_links(data, "down", window=layers)
    up = connection_links(data, "up", window=layers)
    both, i, j = np.intersect1d(down.key(width), up.key(width), assume_unique=True, return_indices=True)
    print(f"  pairs: down {len(down.source)}, up {len(up.source)}, in both {len(both)}, "
          f"sign differs {(down.sign[i] != up.sign[j]).sum()}, weight differs {(down.weight[i] != up.weight[j]).sum()}")
    for window in (1, 4):
        d, u = connection_links(data, "down", window), connection_links(data, "up", window)
        print(f"  window {window}: down {len(d.source)}, up {len(u.source)}, "
              f"union {len(np.union1d(d.key(width), u.key(width)))}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", type=Path, required=True)
    src = parser.parse_args().src
    cache = src / "upstream" / "cache"
    print("npz")
    for path in sorted(cache.glob("*.npz")):
        probe_npz(path)
    print("catalog")
    probe_catalog(src)
    print("layout")
    probe_cells(cache / "layout_writes.npz")
    print("connections")
    probe_connections(cache / "connections.npz")


if __name__ == "__main__":
    main()
