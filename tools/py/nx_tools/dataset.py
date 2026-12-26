"""Reference writer and validator for specs/dataset.md (nx.dataset/1)."""
import hashlib
import json
import struct
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.ipc as ipc
import pyarrow.parquet as pq

from . import descriptor as D

SCHEMA = "nx.dataset/1"
POLES = (0, 1, 255)
LINK_KINDS = ("weights_only", "routing_weighted")
BOOLEAN_STATS = ("supported_BH", "supported_BY", "sampling_stable")


def _schema(*columns, nullable=()):
    return pa.schema([pa.field(name, kind, nullable=name in nullable) for name, kind in columns])


SCHEMAS: dict[str, pa.Schema] = {
    "neurons": _schema(("neuron", pa.uint32()), ("layer", pa.uint32()), ("group", pa.uint32()),
                       ("index", pa.uint32()), ("kind", pa.utf8())),
    "lenses": _schema(("lens", pa.uint32()), ("name", pa.utf8()), ("kind", pa.utf8()),
                      ("source", pa.utf8()), ("score", pa.utf8())),
    "lens": _schema(("lens", pa.uint32()), ("neuron", pa.uint32()), ("pole", pa.uint8()),
                    ("rank", pa.uint16()), ("token", pa.uint32()), ("score", pa.float32()), nullable=("score",)),
    "links": _schema(("source", pa.uint32()), ("target", pa.uint32()), ("sign", pa.int8()),
                     ("weight", pa.float32()), ("kind", pa.utf8())),
    "stats": _schema(("neuron", pa.uint32()), ("pole", pa.uint8()),
                     ("stat", pa.dictionary(pa.int32(), pa.utf8())), ("value", pa.float64())),
    "vocab": _schema(("token", pa.uint32()), ("text", pa.utf8())),
}

# Full sort key of each table; rows are strictly increasing on it.
SORT_KEYS = {
    "neurons": ("neuron",),
    "lenses": ("lens",),
    "lens": ("neuron", "lens", "pole", "rank"),
    "links": ("source", "target", "kind"),
    "stats": ("neuron", "stat", "pole"),
    "vocab": ("token",),
}

MODEL_TABLES = ("lenses", "vocab")
SHARD_KEYS = ("table", "layer", "group", "path", "rows", "sha256", "provenance")
PROVENANCE_KEYS = ("schema", "descriptor_hash", "producer", "engine", "dtype", "design",
                   "prompt_set_hash", "seeds", "conformance")


def is_moe(descriptor: dict) -> bool:
    return any(spec.get("experts", 0) > 0 for spec in descriptor["topology"]["layer_specs"])


def shard_path(table: str, layer: int = 0, group: int | None = None) -> str:
    """Relative path of a shard. `group` is None for every table of a dense model."""
    if table in MODEL_TABLES:
        return f"tables/{table}.arrow"
    name = f"L{layer:02d}" + ("" if group is None else f"G{group:03d}")
    if table == "layout":
        return f"arrays/layout/{name}.safetensors"
    return f"tables/{table}/{name}.arrow"


def _sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_table(root, rel_path: str, table: pa.Table) -> tuple[int, str]:
    """Write the Arrow file and its parquet mirror; returns (rows, sha256) of the Arrow file."""
    path = Path(root) / rel_path
    mirror = (Path(root) / "mirror" / "parquet" / rel_path).with_suffix(".parquet")
    path.parent.mkdir(parents=True, exist_ok=True)
    mirror.parent.mkdir(parents=True, exist_ok=True)
    # One record batch, so a dictionary column has exactly one dictionary.
    table = table.combine_chunks()
    with pa.OSFile(str(path), "wb") as sink:
        with ipc.new_file(sink, table.schema, options=ipc.IpcWriteOptions(compression=None)) as writer:
            writer.write_table(table)
    pq.write_table(table, mirror)
    return table.num_rows, _sha256(path)


def write_layout(root, layer: int, xy, cell=None, grid: str | None = None, *, method: str,
                 group: int | None = None) -> tuple[int, str]:
    """Write one layout shard; returns (rows, sha256). `grid` is "WxH" and goes with `cell`."""
    if (cell is None) != (grid is None):
        raise ValueError("cell and grid are given together or not at all")
    arrays = [("xy", "F32", np.ascontiguousarray(xy, dtype="<f4"))]
    metadata = {"method": method}
    if cell is not None:
        arrays.append(("cell", "U32", np.ascontiguousarray(cell, dtype="<u4")))
        metadata["grid"] = grid
    header = {"__metadata__": dict(sorted(metadata.items()))}
    offset = 0
    for name, dtype, array in arrays:
        header[name] = {"dtype": dtype, "shape": list(array.shape), "data_offsets": [offset, offset + array.nbytes]}
        offset += array.nbytes
    text = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    text += b" " * (-len(text) % 8)
    # safetensors.numpy.save_file orders __metadata__ keys randomly per process, which breaks byte stability.
    data = struct.pack("<Q", len(text)) + text + b"".join(array.tobytes() for _, _, array in arrays)
    path = Path(root) / shard_path("layout", layer, group)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return len(arrays[0][2]), hashlib.sha256(data).hexdigest()


def write_manifest(root, manifest: dict) -> None:
    text = json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    (Path(root) / "manifest.json").write_bytes(text.encode("utf-8"))


class _Model:
    """What the descriptor says each shard may contain."""

    def __init__(self, descriptor: dict):
        self.moe = is_moe(descriptor)
        self.neuron_count = descriptor["addressing"]["neuron_count"]
        self.vocab_size = descriptor["tokenizer"]["vocab_size"]
        self.ranges: dict[tuple[int, int], list[dict]] = {}
        for r in descriptor["addressing"]["ranges"]:
            self.ranges.setdefault((r["layer"], r["group"]), []).append(r)
        self.layer_of = np.concatenate(
            [np.full(r["count"], r["layer"], dtype=np.int64) for r in descriptor["addressing"]["ranges"]])

    def ids(self, key) -> tuple[int, int]:
        """[first, end) of the neuron ids of one (layer, group); ranges are contiguous."""
        ranges = self.ranges[key]
        return ranges[0]["id_base"], ranges[-1]["id_base"] + ranges[-1]["count"]


def _column(table: pa.Table, name: str) -> np.ndarray:
    return table[name].combine_chunks().to_numpy(zero_copy_only=False)


def _sort_column(table: pa.Table, name: str) -> np.ndarray:
    """A numeric column that orders like the named one, strings and dictionaries included."""
    column = table[name].combine_chunks()
    if pa.types.is_dictionary(column.type):
        column = column.cast(pa.utf8())
    if pa.types.is_string(column.type):
        values = pc.unique(column).sort()
        return pc.index_in(column, value_set=values).to_numpy(zero_copy_only=False)
    return column.to_numpy(zero_copy_only=False)


def _is_strictly_sorted(columns: list[np.ndarray]) -> bool:
    if len(columns[0]) < 2:
        return True
    greater = np.zeros(len(columns[0]) - 1, dtype=bool)
    tied = np.ones(len(columns[0]) - 1, dtype=bool)
    for c in columns:
        greater |= tied & (c[1:] > c[:-1])
        tied &= c[1:] == c[:-1]
    return bool(greater.all())


def _check_shard_ids(ids: np.ndarray, column: str, model: _Model, key) -> list[str]:
    first, end = model.ids(key)
    if ((ids < first) | (ids >= end)).any():
        return [f"{column}: outside the shard's neuron ids [{first}, {end})"]
    return []


def _check_neurons(table, model, key, _ctx):
    first, end = model.ids(key)
    got = [_column(table, c) for c in ("neuron", "layer", "group", "index", "kind")]
    want = [(r["id_base"] + i, r["layer"], r["group"], i, r["kind"])
            for r in model.ranges[key] for i in range(r["count"])]
    if len(got[0]) != end - first or any((g != np.array(w, dtype=g.dtype)).any() for g, w in zip(got, zip(*want))):
        return [f"neurons: rows do not match the descriptor ranges for ids [{first}, {end})"]
    return []


def _check_lenses(table, _model, _key, ctx):
    ctx["lens_ids"] = _column(table, "lens")
    return []


def _check_vocab(table, model, _key, ctx):
    ctx["tokens"] = _column(table, "token")
    if (ctx["tokens"] >= model.vocab_size).any():
        return [f"token: not below vocab_size {model.vocab_size}"]
    return []


def _check_lens(table, model, key, ctx):
    errs = _check_shard_ids(_column(table, "neuron"), "neuron", model, key)
    if not np.isin(_column(table, "pole"), POLES).all():
        errs.append("pole: must be 0, 1 or 255")
    tokens = _column(table, "token")
    if (tokens >= model.vocab_size).any():
        errs.append(f"token: not below vocab_size {model.vocab_size}")
    elif "tokens" in ctx and not np.isin(tokens, ctx["tokens"]).all():
        errs.append("token: no row in tables/vocab.arrow")
    if "lens_ids" in ctx and not np.isin(_column(table, "lens"), ctx["lens_ids"]).all():
        errs.append("lens: no row in tables/lenses.arrow")
    # Asked of Arrow, because numpy turns a null score into a NaN.
    if pc.all(pc.is_finite(table["score"])).as_py() is False:
        errs.append("score: must be finite or null")
    return errs


def _check_links(table, model, key, ctx):
    source = _column(table, "source").astype(np.int64)
    target = _column(table, "target").astype(np.int64)
    for name in LINK_KINDS:
        of_kind = _column(table, "kind") == name
        low, high = np.minimum(source, target)[of_kind], np.maximum(source, target)[of_kind]
        # A reversed pair usually sits in another shard, so the pairs are compared after all shards.
        ctx["link_pairs"].setdefault(name, []).append((low.astype(np.uint64) << np.uint64(32)) | high.astype(np.uint64))
    weight = _column(table, "weight")
    kind = _column(table, "kind")
    errs = _check_shard_ids(source, "source", model, key)
    if not np.isin(_column(table, "sign"), (-1, 1)).all():
        errs.append("sign: must be -1 or 1")
    if not (np.isfinite(weight) & (weight >= 0)).all():
        errs.append("weight: must be a finite magnitude >= 0")
    if not np.isin(kind, LINK_KINDS).all():
        errs.append(f"kind: must be one of {list(LINK_KINDS)}")
    if ((source >= model.neuron_count) | (target >= model.neuron_count)).any():
        return errs + [f"target or source: not below neuron_count {model.neuron_count}"]
    gap = np.abs(model.layer_of[target] - model.layer_of[source])
    far = np.flatnonzero(gap > ctx["link_window"])
    if far.size:
        i = far[0]
        errs.append(f"link_window: source layer {model.layer_of[source[i]]} target layer "
                    f"{model.layer_of[target[i]]} exceeds {ctx['link_window']}")
    if ((gap == 0) & (kind == "weights_only")).any():
        errs.append("link_window: a weights_only link stays inside one layer")
    return errs


def _check_stats(table, model, key, ctx):
    errs = _check_shard_ids(_column(table, "neuron"), "neuron", model, key)
    if not np.isin(_column(table, "pole"), POLES).all():
        errs.append("pole: must be 0, 1 or 255")
    stat = table["stat"].combine_chunks().cast(pa.utf8()).to_numpy(zero_copy_only=False)
    value = _column(table, "value")
    if not np.isfinite(value).all():
        errs.append("value: must be finite")
    for name in BOOLEAN_STATS:
        if not np.isin(value[stat == name], (0, 1)).all():
            errs.append(f"value: stat {name} must be 0 or 1")
    for name, labels in ctx["enums"].items():
        codes = value[stat == name]
        if not ((codes >= 0) & (codes < len(labels)) & (codes == np.floor(codes))).all():
            errs.append(f"value: stat {name} must index into its {len(labels)} enum labels")
    return errs


_TABLE_CHECKS = {"neurons": _check_neurons, "lenses": _check_lenses, "lens": _check_lens,
                 "links": _check_links, "stats": _check_stats, "vocab": _check_vocab}


def _schema_differences(got: pa.Schema, want: pa.Schema) -> list[str]:
    if got.names != want.names:
        return [f"schema: expected columns {want.names}, got {got.names}"]
    errs = []
    for have, expected in zip(got, want):
        if have.type != expected.type:
            errs.append(f"schema: column {expected.name}: type is {have.type}, expected {expected.type}")
        if have.nullable != expected.nullable:
            errs.append(f"schema: column {expected.name}: nullable is {have.nullable}, expected {expected.nullable}")
    return errs


def _repeated_pairs(link_pairs: dict) -> list[str]:
    errs = []
    for kind, chunks in link_pairs.items():
        pairs = np.sort(np.concatenate(chunks))
        repeated = pairs[1:][pairs[1:] == pairs[:-1]]
        if repeated.size:
            low, high = divmod(int(repeated[0]), 2**32)
            errs.append(f"tables/links: pair: neurons {low} and {high} appear more than once with kind {kind}")
    return errs


def _validate_table(path: Path, shard: dict, model: _Model, key, ctx) -> list[str]:
    name = shard["table"]
    with pa.memory_map(str(path)) as source:
        table = ipc.open_file(source).read_all()
    table.validate(full=True)
    if not table.schema.equals(SCHEMAS[name], check_metadata=False):
        return _schema_differences(table.schema, SCHEMAS[name])
    errs = []
    if table.num_rows != shard["rows"]:
        errs.append(f"rows: manifest says {shard['rows']}, file has {table.num_rows}")
    nulls = [f.name for f in SCHEMAS[name] if not f.nullable and table[f.name].null_count]
    if nulls:
        return errs + [f"nulls: not allowed in {nulls}"]
    if not _is_strictly_sorted([_sort_column(table, c) for c in SORT_KEYS[name]]):
        errs.append(f"sort: rows are not strictly increasing by {list(SORT_KEYS[name])}")
    return errs + _TABLE_CHECKS[name](table, model, key, ctx)


def _validate_layout(path: Path, shard: dict, model: _Model, key) -> list[str]:
    data = path.read_bytes()
    (header_len,) = struct.unpack_from("<Q", data)
    header = json.loads(data[8:8 + header_len])
    metadata = header.pop("__metadata__")
    body = data[8 + header_len:]
    errs = []
    if not isinstance(metadata.get("method"), str):
        errs.append("metadata: method is missing")
    first, end = model.ids(key)
    n = end - first
    if shard["rows"] != n:
        errs.append(f"rows: manifest says {shard['rows']}, the descriptor has {n} neurons here")

    def tensor(name, dtype, shape, numpy_dtype):
        entry = header[name]
        begin, stop = entry["data_offsets"]
        if entry["dtype"] != dtype or entry["shape"] != shape:
            raise ValueError(f"{name} must be {dtype} {shape}, got {entry['dtype']} {entry['shape']}")
        return np.frombuffer(body[begin:stop], dtype=numpy_dtype).reshape(shape)

    xy = tensor("xy", "F32", [n, 2], "<f4")
    if not ((xy >= 0) & (xy <= 1)).all():
        errs.append("xy: must lie in [0, 1]")
    if "cell" in header:
        width, height = (int(v) for v in metadata["grid"].split("x"))
        if (tensor("cell", "U32", [n], "<u4") >= width * height).any():
            errs.append(f"cell: outside the {metadata['grid']} grid")
    return errs


def _validate_shard(root: Path, shard: dict, model: _Model, ctx) -> list[str]:
    name, rel = shard["table"], shard["path"]
    path = root / rel
    # Damaged bytes are not worth parsing, and a parse error would hide the reason.
    if _sha256(path) != shard["sha256"]:
        return ["sha256: file does not match the manifest"]
    errs = []
    if name != "layout" and name not in SCHEMAS:
        return errs
    provenance = shard["provenance"]
    missing = [k for k in PROVENANCE_KEYS if k not in provenance]
    if missing:
        errs.append(f"provenance: missing {missing}")
    elif (provenance["schema"], provenance["descriptor_hash"]) != (SCHEMA, ctx["descriptor_hash"]):
        errs.append("provenance: schema or descriptor_hash differs from the dataset's")
    key = (shard["layer"], shard["group"])
    if name not in MODEL_TABLES and key not in model.ranges:
        return errs + [f"layer, group: {key} is not in the descriptor"]
    want = shard_path(name, shard["layer"], shard["group"] if model.moe else None)
    if rel != want:
        errs.append(f"path: expected {want}")
    if name == "layout":
        return errs + _validate_layout(path, shard, model, key)
    return errs + _validate_table(path, shard, model, key, ctx)


def validate(root) -> list[str]:
    """Return one string per broken rule; an empty list means the dataset is valid. Never raises."""
    root = Path(root)
    try:
        descriptor = json.loads((root / "descriptor.json").read_bytes())
        D.validate(descriptor)
        digest = D.descriptor_hash(descriptor)
        if descriptor["meta"].get("hash", digest) != digest:
            return ["descriptor.json: hash: meta.hash does not match the content"]
        model = _Model(descriptor)
    except Exception as e:
        return [f"descriptor.json: descriptor: {e}"]
    try:
        manifest = json.loads((root / "manifest.json").read_bytes())
        if manifest["schema"] != SCHEMA:
            return [f"manifest.json: schema: expected {SCHEMA}, got {manifest['schema']!r}"]
        ctx = {"descriptor_hash": digest, "link_window": manifest["params"]["link_window"],
               "enums": manifest["enums"], "link_pairs": {}}
        if not isinstance(ctx["link_window"], int) or ctx["link_window"] < 0:
            return ["manifest.json: link_window: expected an int >= 0"]
        if not all(isinstance(v, list) for v in ctx["enums"].values()):
            return ["manifest.json: enums: each entry is a list of labels"]
        if not isinstance(manifest["sources"], list):
            return ["manifest.json: sources: expected a list"]
        shards = list(manifest["shards"])
        errs = []
        if manifest["descriptor_hash"] != digest:
            errs.append("manifest.json: descriptor_hash: does not match descriptor.json")
    except Exception as e:
        return [f"manifest.json: manifest: {e!r}"]

    listed = set()
    # Lens and token references need lenses and vocab loaded first.
    for shard in sorted(shards, key=lambda s: not (isinstance(s, dict) and s.get("table") in MODEL_TABLES)):
        rel = "manifest.json"
        try:
            missing = [k for k in SHARD_KEYS if k not in shard]
            if missing:
                errs.append(f"manifest.json: shard: missing {missing}")
                continue
            rel = shard["path"]
            if Path(rel).is_absolute() or ".." in Path(rel).parts:
                errs.append(f"{rel}: path: must be relative and stay inside the dataset")
                continue
            listed.add((shard["table"], shard["layer"], shard["group"]))
            errs += [f"{rel}: {e}" for e in _validate_shard(root, shard, model, ctx)]
        except Exception as e:
            errs.append(f"{rel}: unreadable: {e!r}")

    errs += _repeated_pairs(ctx["link_pairs"])
    required = [(t, 0, 0) for t in MODEL_TABLES]
    required += [(t, *key) for key in model.ranges for t in ("neurons", "layout")]
    errs += [f"manifest.json: missing shard: table {t}, layer {layer}, group {group}"
             for t, layer, group in required if (t, layer, group) not in listed]
    return errs
