"""Reference writer, reader and validator for specs/pack-format.md. Kept independent of Blood on purpose."""
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import zstandard

from . import descriptor as desc
from .descriptor import canonical_json, descriptor_hash

# 2: index.firsts replaced index.block.
READER_VERSION = 2
MAGIC = b"NXC1"
KINDS = {"overview": 1, "map_layer": 2, "detail_block": 3, "vocab_block": 4, "token_index": 5}
# 6 is reserved for rollouts and 7 for contexts, so a v1 validator accepts any unknown kind from here up.
FIRST_RESERVED_KIND = 6
TIERS = {"overview": "overview", "map_layer": "map", "detail_block": "detail", "vocab_block": "detail", "token_index": "detail"}
DTYPES = {1: "|u1", 2: "|i1", 3: "<u2", 4: "<i2", 5: "<u4", 6: "<i4", 7: "<u8", 8: "<i8", 9: "<f4", 10: "<f8"}
CODE_OF = {dtype: code for code, dtype in DTYPES.items()}
COLUMN_NAME = re.compile(rb"([a-z0-9_]{1,16})\0*")
SEG_LIMIT = 25_165_824
PAD_ID = 0xFFFFFFFF
TOP_LIMIT = 512
POLES = (0, 1, 255)
# Codes ascend with the kind names, so ordering by code is ordering by name.
LINK_KIND_CODES = {"routing_weighted": 0, "weights_only": 1}


def _pad8(n):
    return (n + 7) & ~7


def encode_chunk(kind: int, cols) -> bytes:
    head = MAGIC + kind.to_bytes(2, "little") + bytes(2) + len(cols).to_bytes(4, "little") + bytes(4)
    at = _pad8(16 + 40 * len(cols))
    entries, body = [], []
    for name, arr in cols:
        a = np.ascontiguousarray(arr)
        code = CODE_OF.get(a.dtype.newbyteorder("<").str)
        if code is None or not COLUMN_NAME.fullmatch(name.encode()):
            raise ValueError(f"bad column {name!r} {a.dtype}")
        data = a.astype(DTYPES[code]).tobytes()
        entries.append(name.encode().ljust(16, b"\0") + bytes([code]) + bytes(7)
                       + a.size.to_bytes(8, "little") + at.to_bytes(8, "little"))
        body.append((at, data))
        at = _pad8(at + len(data))
    out = bytearray(head + b"".join(entries))
    for offset, data in body:
        out += bytes(offset - len(out)) + data
    out += bytes(_pad8(len(out)) - len(out))
    return bytes(out)


def decode_chunk(raw: bytes):
    if len(raw) < 16 or raw[:4] != MAGIC or len(raw) % 8:
        raise ValueError("chunk header: bad magic or length")
    kind = int.from_bytes(raw[4:6], "little")
    column_count = int.from_bytes(raw[8:12], "little")
    if 16 + 40 * column_count > len(raw):
        raise ValueError("chunk header: directory past end")
    cols, last_end = {}, 16 + 40 * column_count
    for i in range(column_count):
        entry = raw[16 + 40 * i:56 + 40 * i]
        match = COLUMN_NAME.fullmatch(entry[:16])
        if not match:
            raise ValueError(f"column {i}: bad name")
        name = match.group(1).decode()
        code = entry[16]
        count = int.from_bytes(entry[24:32], "little")
        offset = int.from_bytes(entry[32:40], "little")
        if code not in DTYPES:
            raise ValueError(f"column {name}: unknown dtype {code}")
        if offset % 8 or offset < last_end:
            raise ValueError(f"column {name}: offset not aligned or overlapping")
        dtype = np.dtype(DTYPES[code])
        end = offset + count * dtype.itemsize
        if end > len(raw):
            raise ValueError(f"column {name}: data past end")
        if name in cols:
            raise ValueError(f"column {name}: duplicate")
        cols[name] = np.frombuffer(raw, dtype=dtype, count=count, offset=offset)
        last_end = end
    if len(raw) != _pad8(last_end):
        raise ValueError("chunk length: bytes after the last column")
    return kind, cols


class PackWriter:
    def __init__(self, out_dir, seg_limit=SEG_LIMIT):
        self.out, self.limit = Path(out_dir), seg_limit
        (self.out / "seg").mkdir(parents=True, exist_ok=True)
        self.segments, self.current, self.chunks = [], bytearray(), []

    def _flush(self):
        if not self.current:
            return
        path = f"seg/{len(self.segments):04d}.bin"
        (self.out / path).write_bytes(self.current)
        self.segments.append({"path": path, "size": len(self.current), "sha256": hashlib.sha256(self.current).hexdigest()})
        self.current = bytearray()

    def add(self, tier, kind_name, key, raw, codec="zstd"):
        if codec == "zstd":
            stored = zstandard.ZstdCompressor(level=9, write_content_size=True).compress(raw)
        elif codec == "none":
            stored = raw
        else:
            raise ValueError(f"unknown codec {codec!r}")
        if len(stored) > self.limit:
            raise ValueError(f"chunk {key} larger than the segment limit")
        if len(self.current) + len(stored) > self.limit:
            self._flush()
        entry = {"tier": tier, "kind": kind_name, "key": key, "seg": len(self.segments), "offset": len(self.current),
                 "length": len(stored), "raw_length": len(raw), "codec": codec, "sha256": hashlib.sha256(stored).hexdigest()}
        self.current += stored
        self.chunks.append(entry)
        return entry

    def finish(self, manifest_base: dict) -> dict:
        self._flush()
        manifest = dict(manifest_base, format="nx.pack", version=READER_VERSION, min_reader=READER_VERSION, segments=self.segments, chunks=self.chunks)
        manifest["descriptor_hash"] = descriptor_hash(manifest["descriptor"])
        (self.out / "manifest.json").write_bytes(canonical_json(manifest))
        return manifest


def read_chunk(pack_dir, manifest, entry) -> bytes:
    """Returns the raw chunk bytes after checking the stored bytes against the manifest entry."""
    segment = manifest["segments"][entry["seg"]]
    with open(Path(pack_dir) / segment["path"], "rb") as f:
        f.seek(entry["offset"])
        stored = f.read(entry["length"])
    if len(stored) != entry["length"] or hashlib.sha256(stored).hexdigest() != entry["sha256"]:
        raise ValueError(f"chunk {entry['key']}: sha256 mismatch")
    if entry["codec"] == "zstd":
        # Checked first: the decompressor allocates whatever size the frame header claims.
        if zstandard.frame_content_size(stored) != entry["raw_length"]:
            raise ValueError(f"chunk {entry['key']}: zstd content size differs from raw_length")
        raw = zstandard.ZstdDecompressor().decompress(stored)
    elif entry["codec"] == "none":
        raw = stored
    else:
        raise ValueError(f"chunk {entry['key']}: unknown codec {entry['codec']!r}")
    if len(raw) != entry["raw_length"]:
        raise ValueError(f"chunk {entry['key']}: raw_length mismatch")
    return raw


def validate(pack_dir) -> list[str]:
    """Returns one string per failure. Never raises on a damaged pack."""
    errors = []
    try:
        _validate(Path(pack_dir), errors)
    except Exception as e:
        errors.append(f"manifest.json: manifest: {type(e).__name__}: {e}")
    return errors


def _validate(pack_dir, errors):
    try:
        data = (pack_dir / "manifest.json").read_bytes()
        manifest = json.loads(data)
    except Exception as e:
        errors.append(f"manifest.json: manifest parse: {e}")
        return
    try:
        if canonical_json(manifest) != data:
            errors.append("manifest.json: bytes are not canonical JSON")
    except Exception as e:
        errors.append(f"manifest.json: canonical JSON: {e}")
    if manifest["format"] != "nx.pack":
        errors.append(f"manifest.json: format is {manifest['format']!r}, expected 'nx.pack'")
    if manifest["version"] != READER_VERSION:
        errors.append(f"manifest.json: unknown version {manifest['version']}")
    if manifest["version"] < manifest["min_reader"]:
        errors.append(f"manifest.json: version {manifest['version']} is below min_reader {manifest['min_reader']}")
    if manifest["min_reader"] > READER_VERSION:
        errors.append(f"manifest.json: min_reader {manifest['min_reader']} is above this reader ({READER_VERSION})")
    descriptor = manifest["descriptor"]
    try:
        desc.validate(descriptor)
        digest = descriptor_hash(descriptor)
        if manifest["descriptor_hash"] != digest:
            errors.append("manifest.json: descriptor_hash does not match the descriptor")
        if descriptor["meta"].get("hash") != digest:
            errors.append("manifest.json: meta.hash is missing or does not match the descriptor")
    except Exception as e:
        errors.append(f"manifest.json: descriptor: {e}")
    try:
        if manifest["default_lens"] not in {lens["id"] for lens in manifest["lenses"]}:
            errors.append(f"manifest.json: default_lens {manifest['default_lens']} is not in lenses")
    except Exception as e:
        errors.append(f"manifest.json: default_lens: {e}")
    try:
        lens_ids = [lens["id"] for lens in manifest["lenses"]]
        if lens_ids != sorted(set(lens_ids)):
            errors.append("manifest.json: lenses are not in ascending id order")
        # Python orders str by code point, which is UTF-8 byte order.
        if manifest["stats"] != sorted(set(manifest["stats"])):
            errors.append("manifest.json: stats are not in ascending byte order")
    except Exception as e:
        errors.append(f"manifest.json: lenses, stats: {e}")
    _check_segments(pack_dir, manifest["segments"], errors)
    _check_layout(manifest, errors)
    _check_chunks(pack_dir, manifest, errors)


def _check_segments(pack_dir, segments, errors):
    for i, segment in enumerate(segments):
        path = f"seg/{i:04d}.bin"
        try:
            if segment["path"] != path:
                errors.append(f"{path}: segment path is {segment['path']!r}")
                continue
            data = (pack_dir / path).read_bytes()
            if len(data) != segment["size"]:
                errors.append(f"{path}: size is {len(data)}, manifest says {segment['size']}")
            if len(data) > SEG_LIMIT:
                errors.append(f"{path}: larger than the segment limit")
            if hashlib.sha256(data).hexdigest() != segment["sha256"]:
                errors.append(f"{path}: sha256 mismatch")
        except Exception as e:
            errors.append(f"{path}: segment: {e}")


def _check_layout(manifest, errors):
    def order(entry):
        rank = KINDS.get(entry["kind"], FIRST_RESERVED_KIND)
        return rank, "" if rank < FIRST_RESERVED_KIND else entry["kind"], entry["key"]

    chunks = manifest["chunks"]
    if [order(c) for c in chunks] != sorted(order(c) for c in chunks):
        errors.append("manifest.json: chunks are out of order")
    keys = [c["key"] for c in chunks]
    if len(set(keys)) != len(keys):
        errors.append("manifest.json: chunk keys are not unique")
    end_of_previous = {}
    for c in sorted(chunks, key=lambda c: (c["seg"], c["offset"])):
        if not 0 <= c["seg"] < len(manifest["segments"]):
            errors.append(f"chunk {c['key']}: no segment {c['seg']}")
            continue
        if c["offset"] < end_of_previous.get(c["seg"], 0):
            errors.append(f"chunk {c['key']}: overlaps the previous chunk")
        end_of_previous[c["seg"]] = c["offset"] + c["length"]
        if end_of_previous[c["seg"]] > manifest["segments"][c["seg"]]["size"]:
            errors.append(f"chunk {c['key']}: past the end of its segment")


def map_keys(descriptor) -> dict:
    """Map chunk key to (first neuron id, neuron count) of its block, in id order."""
    is_moe = any(spec["experts"] > 0 for spec in descriptor["topology"]["layer_specs"])
    blocks = {}
    for r in descriptor["addressing"]["ranges"]:
        key = f"L{r['layer']:02d}" + (f"G{r['group']:03d}" if is_moe else "")
        first, count = blocks.get(key, (r["id_base"], 0))
        blocks[key] = (first, count + r["count"])
    return blocks


def _check_chunks(pack_dir, manifest, errors):
    blocks_by_key = map_keys(manifest["descriptor"])
    ranks = _Ranks()  # filled by the detail blocks, which precede the token index
    spans = {"detail_block": [], "vocab_block": [], "token_index": []}
    seen = {name: set() for name in KINDS}
    for entry in manifest["chunks"]:
        key, kind = entry["key"], entry["kind"]
        rule = "chunk"
        # Counted before reading, so a damaged chunk is not also reported as missing.
        if kind in KINDS:
            seen[kind].add(key)
        try:
            raw = read_chunk(pack_dir, manifest, entry)
            header_kind, cols = decode_chunk(raw)
            if kind not in KINDS:
                if header_kind < FIRST_RESERVED_KIND:
                    errors.append(f"chunk {key}: unknown kind {kind!r} with header kind {header_kind}")
                continue
            if header_kind != KINDS[kind]:
                errors.append(f"chunk {key}: header kind {header_kind} does not match manifest kind {kind!r}")
                continue
            if entry["tier"] != TIERS[kind]:
                errors.append(f"chunk {key}: tier {entry['tier']!r}, expected {TIERS[kind]!r}")
            rule = kind
            if kind == "overview":
                if key != "overview":
                    errors.append(f"chunk {key}: overview key must be 'overview'")
                _check_overview(cols, manifest)
            elif kind == "map_layer":
                if key not in blocks_by_key:
                    errors.append(f"chunk {key}: no descriptor block for this key")
                    continue
                _check_map_layer(cols, manifest, blocks_by_key[key][1])
            else:
                first, count = _column(cols, "ids", "<u4", 2).tolist()
                prefix = {"detail_block": "D{:010d}", "vocab_block": "V{:08d}", "token_index": "T{:08d}"}[kind]
                if key != prefix.format(first):
                    errors.append(f"chunk {key}: key does not match first id {first}")
                spans[kind].append((first, count))
                if kind == "detail_block":
                    _check_detail(cols, manifest, first, count)
                    _collect_ranks(cols, ranks)
                elif kind == "vocab_block":
                    _check_vocab(cols, manifest, count)
                else:
                    _check_token_index(cols, manifest, first, count, ranks)
        except Exception as e:
            errors.append(f"chunk {key}: {rule}: {str(e).removeprefix(f'chunk {key}: ')}")

    if seen["overview"] != {"overview"}:
        errors.append("manifest.json: exactly one overview chunk is required")
    missing = sorted(set(blocks_by_key) - seen["map_layer"])
    if missing:
        errors.append(f"manifest.json: map chunks missing: {missing}")
    _check_coverage("detail blocks", spans["detail_block"], manifest["descriptor"]["addressing"]["neuron_count"], errors)
    _check_token_order(pack_dir, manifest, errors)
    local_count = manifest["vocab"]["local_count"]
    block = manifest["vocab"]["block"]
    # Readers find the vocab block of a local id by division, so its boundaries are fixed.
    if sorted(spans["vocab_block"]) != [(f, min(block, local_count - f)) for f in range(0, local_count, block)]:
        errors.append(f"manifest.json: vocab_block chunks must cover 0..{local_count} in blocks of {block}")
    # And the index block of one by binary search over these.
    firsts = manifest["index"]["firsts"]
    if firsts != sorted(set(firsts)) or firsts[:1] != [0][:local_count] or any(f >= local_count for f in firsts):
        errors.append(f"manifest.json: index.firsts must ascend from 0 and stay below {local_count}")
    elif sorted(spans["token_index"]) != [(a, b - a) for a, b in zip(firsts, firsts[1:] + [local_count])]:
        errors.append("manifest.json: token_index chunks do not match index.firsts")


def _check_coverage(what, spans, total, errors):
    next_id = 0
    for first, count in sorted(spans):
        if first != next_id or count <= 0:
            break
        next_id += count
    else:
        if next_id == total:
            return
    errors.append(f"manifest.json: {what} must cover 0..{total} exactly once")


def _check_token_order(pack_dir, manifest, errors):
    """Tokenizer ids must ascend across vocab blocks as well as inside each one."""
    previous = -1
    for entry in manifest["chunks"]:
        if entry["kind"] != "vocab_block":
            continue
        try:
            ids = decode_chunk(read_chunk(pack_dir, manifest, entry))[1]["global"]
        except Exception:
            return  # already reported by the per-chunk pass
        if len(ids) and int(ids[0]) <= previous:
            errors.append(f"chunk {entry['key']}: tokenizer ids do not ascend across blocks")
        if len(ids):
            previous = int(ids[-1])


def _column(cols, name, dtype, length=None):
    if name not in cols:
        raise ValueError(f"column {name} is missing")
    column = cols[name]
    if column.dtype.str != dtype:
        raise ValueError(f"column {name}: dtype {column.dtype.str}, expected {dtype}")
    if length is not None and len(column) != length:
        raise ValueError(f"column {name}: length {len(column)}, expected {length}")
    return column


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _check_neuron_ids(ids, manifest, name):
    _require(bool((ids < manifest["descriptor"]["addressing"]["neuron_count"]).all()), f"column {name}: neuron id out of range")


def _check_overview(cols, manifest):
    block_count = len(map_keys(manifest["descriptor"]))
    _column(cols, "r_supported", "<u4", block_count)
    _column(cols, "r_bright", "|u1", block_count)
    lod_range = _column(cols, "lod_range", "<u4")
    cell_count = len(lod_range)
    lod_x = _column(cols, "lod_x", "<u2", cell_count)
    lod_y = _column(cols, "lod_y", "<u2", cell_count)
    _column(cols, "lod_n", "<u4", cell_count)
    _column(cols, "lod_b", "|u1", cell_count)
    _require(bool((lod_range < block_count).all()), "column lod_range: no such block")
    cells = list(zip(lod_range.tolist(), lod_y.tolist(), lod_x.tolist()))
    _require(cells == sorted(set(cells)), "lod cells must be unique and sorted by block, y, x")
    top_id = _column(cols, "top_id", "<u4")
    top_b = _column(cols, "top_b", "|u1", len(top_id))
    top_count = min(TOP_LIMIT, manifest["descriptor"]["addressing"]["neuron_count"])
    _require(len(top_id) == top_count, f"column top_id: {len(top_id)} rows, expected {top_count}")
    _check_neuron_ids(top_id, manifest, "top_id")
    ranking = [(-brightness, nid) for brightness, nid in zip(top_b.tolist(), top_id.tolist())]
    _require(ranking == sorted(set(ranking)), "column top_id: not ordered by brightness, then id")


def _check_map_layer(cols, manifest, n):
    tokens_per_pole = manifest["params"]["map_tokens_per_pole"]
    links_per_direction = manifest["params"]["map_links_per_direction"]
    for name, dtype in (("x", "<u2"), ("y", "<u2"), ("flags", "|u1"), ("bright", "|u1")):
        _column(cols, name, dtype, n)
    tok = _column(cols, "tok", "<u4", n * 2 * tokens_per_pole)
    lnk = _column(cols, "lnk", "<u4", n * 2 * links_per_direction)
    weights = _column(cols, "lnk_w", "|i1", n * 2 * links_per_direction)
    _column(cols, "lnk_scale", "<f4", 1)
    _require(bool(((tok == PAD_ID) | (tok < manifest["vocab"]["local_count"])).all()), "column tok: local token id out of range")
    _check_neuron_ids(lnk[lnk != PAD_ID], manifest, "lnk")
    _require(bool((weights[lnk == PAD_ID] == 0).all()), "column lnk_w: a pad target has a non-zero weight")


def _check_block_rows(ids, first, count, name, order_keys):
    _require(bool(((ids >= first) & (ids < first + count)).all()), f"column {name}: neuron outside the block")
    rows = list(zip(*order_keys))
    _require(rows == sorted(rows), f"column {name}: rows are out of order")


def _check_detail(cols, manifest, first, count):
    _require(first + count <= manifest["descriptor"]["addressing"]["neuron_count"], "column ids: past neuron_count")

    lens_nid = _column(cols, "lens_nid", "<u4")
    rows = len(lens_nid)
    lens_id = _column(cols, "lens_id", "|u1", rows)
    lens_pole = _column(cols, "lens_pole", "|u1", rows)
    lens_tok = _column(cols, "lens_tok", "<u4", rows)
    _column(cols, "lens_score", "<f4", rows)
    _check_block_rows(lens_nid, first, count, "lens_nid", (lens_nid.tolist(), lens_id.tolist(), lens_pole.tolist()))
    _require(set(lens_id.tolist()) <= {lens["id"] for lens in manifest["lenses"]}, "column lens_id: unknown lens")
    _require(set(lens_pole.tolist()) <= set(POLES), "column lens_pole: unknown pole code")
    _require(bool((lens_tok < manifest["vocab"]["local_count"]).all()), "column lens_tok: local token id out of range")

    link_nid = _column(cols, "link_nid", "<u4")
    link_dir = _column(cols, "link_dir", "|u1", len(link_nid))
    link_other = _column(cols, "link_other", "<u4", len(link_nid))
    link_w = _column(cols, "link_w", "<f4", len(link_nid))
    link_kind = _column(cols, "link_kind", "|u1", len(link_nid))
    _require(bool((link_dir <= 1).all()), "column link_dir: must be 0 or 1")
    _require(set(link_kind.tolist()) <= set(LINK_KIND_CODES.values()), "column link_kind: unknown kind code")
    _check_block_rows(link_nid, first, count, "link_nid",
                      (link_nid.tolist(), link_dir.tolist(), (-np.abs(link_w)).tolist(), link_other.tolist(),
                       link_kind.tolist()))
    _check_neuron_ids(link_other, manifest, "link_other")
    # A link's source has the lower id, which pins the direction of every row.
    _require(bool(np.where(link_dir == 0, link_other > link_nid, link_other < link_nid).all()),
             "column link_dir: direction contradicts the ids")

    stat_nid = _column(cols, "stat_nid", "<u4")
    stat_pole = _column(cols, "stat_pole", "|u1", len(stat_nid))
    stat_id = _column(cols, "stat_id", "<u2", len(stat_nid))
    _column(cols, "stat_v", "<f4", len(stat_nid))
    _check_block_rows(stat_nid, first, count, "stat_nid", (stat_nid.tolist(), stat_id.tolist(), stat_pole.tolist()))
    _require(set(stat_pole.tolist()) <= set(POLES), "column stat_pole: unknown pole code")
    _require(bool((stat_id < len(manifest["stats"])).all()), "column stat_id: no such stat")


def _check_vocab(cols, manifest, count):
    global_ids = _column(cols, "global", "<u4", count).tolist()
    offsets = _column(cols, "txt_off", "<u4", count + 1).tolist()
    text = _column(cols, "txt", "|u1").tobytes()
    _require(global_ids == sorted(set(global_ids)), "column global: tokenizer ids must ascend")
    _require(all(i < manifest["descriptor"]["tokenizer"]["vocab_size"] for i in global_ids), "column global: id above vocab_size")
    _require(offsets == sorted(offsets) and offsets[0] == 0 and offsets[-1] == len(text), "column txt_off: offsets must run from 0 to the text length")
    for start, end in zip(offsets, offsets[1:]):
        text[start:end].decode("utf-8")


def _posting_keys(token, nid, lens, pole):
    """One sortable u64 per (local token, neuron, lens, pole). Token and neuron ids are below 2^24."""
    return ((token.astype(np.uint64) << np.uint64(40)) | (nid.astype(np.uint64) << np.uint64(16))
            | (lens.astype(np.uint64) << np.uint64(8)) | pole.astype(np.uint64))


class _Ranks:
    """The rank of every lens row in numpy arrays: as a dict, the real pack's 45 million rows exceed 8 GB."""

    def __init__(self):
        self.keys, self.values = [], []
        self.table = None

    def sorted(self):
        if self.table is None:
            keys = np.concatenate([np.empty(0, np.uint64), *self.keys])
            values = np.concatenate([np.empty(0, np.uint32), *self.values])
            self.keys, self.values = [], []
            # Stable, so a repeated token is found at its first rank.
            order = np.argsort(keys, kind="stable")
            self.table = keys[order], values[order]
        return self.table


def _collect_ranks(cols, ranks):
    """A row's rank is its position among the rows with the same neuron, lens and pole."""
    nid, lens, pole, token = (cols[c] for c in ("lens_nid", "lens_id", "lens_pole", "lens_tok"))
    starts_run = np.ones(len(nid), bool)
    starts_run[1:] = (nid[1:] != nid[:-1]) | (lens[1:] != lens[:-1]) | (pole[1:] != pole[:-1])
    starts = np.flatnonzero(starts_run)
    rank = np.arange(len(nid)) - np.repeat(starts, np.diff(starts, append=len(nid)))
    ranks.keys.append(_posting_keys(token, nid, lens, pole))
    ranks.values.append(rank.astype(np.uint32))


def _check_token_index(cols, manifest, first, count, ranks):
    offsets = _column(cols, "post_off", "<u4", count + 1).tolist()
    post_nid = _column(cols, "post_nid", "<u4")
    post_lens = _column(cols, "post_lens", "|u1", len(post_nid))
    post_pole = _column(cols, "post_pole", "|u1", len(post_nid))
    _require(offsets == sorted(offsets) and offsets[0] == 0 and offsets[-1] == len(post_nid), "column post_off: offsets must run from 0 to the posting count")
    _check_neuron_ids(post_nid, manifest, "post_nid")
    lens_ids = post_lens.tolist()
    _require(set(lens_ids) <= {lens["id"] for lens in manifest["lenses"]}, "column post_lens: unknown lens")
    _require(set(post_pole.tolist()) <= set(POLES), "column post_pole: unknown pole code")
    token = np.repeat(np.arange(first, first + count), np.diff(offsets))
    keys = _posting_keys(token, post_nid, post_lens, post_pole)
    table_keys, table_ranks = ranks.sorted()
    at = np.searchsorted(table_keys, keys)
    found = at < len(table_keys)
    found[found] = table_keys[at[found]] == keys[found]
    if not found.all():
        raise ValueError(f"column post_nid: no lens row for the posting of neuron {post_nid[~found][0]}")
    order = np.lexsort((post_pole, post_nid, table_ranks[at], post_lens, token))
    _require(bool((order == np.arange(len(order))).all()),
             "column post_nid: postings of a token must be sorted by lens, rank, neuron, pole")
