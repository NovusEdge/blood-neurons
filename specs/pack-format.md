# App pack format, `nx.pack` version 2

The app pack is the compact, quantized form of one canonical dataset, read natively from disk and streamed from a CDN on the web. The packer writes it and the app reads it. `tools/py/nx_tools/pack_ref.py` is the reference writer, reader and validator, and `tools/py/nx_tools/pack_from_dataset.py` the reference packer. Where this document and that code disagree, this document is wrong or the code is wrong, and the disagreement must be resolved in both.

All numbers are little-endian. No in-memory struct layout of any language is written to a file.

## Tiers

| Tier | Loaded | Chunk kinds |
|---|---|---|
| `overview` | eagerly | `overview` |
| `map` | per layer (per expert block for MoE), as the camera nears | `map_layer` |
| `detail` | on demand: per neuron block on selection, vocabulary and token index on search | `detail_block`, `vocab_block`, `token_index` |

## Layout

```
<pack>/
  manifest.json
  seg/0000.bin
  seg/0001.bin
  ...
```

Segment names are four decimal digits from `0000` with no gaps. A web pack is the same files under a URL prefix: the manifest is at `<url>/manifest.json` and a chunk is a byte range of `<url>/<segment path>`.

A published pack is immutable under its URL prefix: a re-pack is published under a new prefix and the registry points to it. Segment names are reused between packs, so overwriting in place would fail chunk hashes for a reader that holds the old manifest.

## Manifest

`manifest.json` is canonical JSON: UTF-8, object keys sorted by Unicode code point, no insignificant whitespace, integers only in 0..2^53-1, strings escaped as Python `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` does. The file's bytes equal the canonical serialisation of its own parse.

| Member | Type | Meaning |
|---|---|---|
| `format` | str | `"nx.pack"` |
| `version` | int | 2 |
| `min_reader` | int | lowest reader version that can read this pack |
| `descriptor` | object | the model descriptor, as in `specs/descriptor.md`, with its `meta.hash`, which is required |
| `descriptor_hash` | str | SHA-256 of the canonical JSON of the descriptor without `meta.hash` |
| `params` | object | ints `link_window`, `map_tokens_per_pole` (K), `map_links_per_direction` (M), `lod_grid`, `xy_scale`. M1 values: 4, 6, 6, 24, 65535 |
| `lenses` | array | `{"id": int, "name": str, "kind": str, "score": str}`, in ascending `id`. `score` names what `lens_score` holds, empty when the lens has no score |
| `default_lens` | int | lens id whose tokens fill the map tier |
| `stats` | array of str | stat names in ascending UTF-8 byte order; the index is the stat id. It lists every stat name in the dataset's `stats` shards |
| `enums` | object | stat name to array of str; the stat's value is an index into the array |
| `vocab` | object | ints `local_count` and `block` |
| `index` | object | array of int `firsts`: the first local id of each `token_index` block, ascending from 0 and below `vocab.local_count`; empty only when that is 0 |
| `segments` | array | `{"path": str, "size": int, "sha256": str}`, in segment order |
| `chunks` | array | chunk entries, see below |
| `sources` | array | `{"name": str, "revision": str, "licence": str}` |
| `notices` | array of str | licence notices the app must be able to show |
| `dataset` | object, optional | `{"repo": str, "revision": str}`, the dataset the pack was built from. Readers do not depend on it |

Hashes are SHA-256 as 64 lowercase hex characters.

## Segments and chunk entries

A segment is at most 25,165,824 bytes (24 MiB), below the Cloudflare Pages file limit. A chunk lies entirely inside one segment. Chunks in a segment do not overlap. Segments may contain bytes no chunk references; writers do not emit them.

A block is the neurons of one (layer, group), which are contiguous ids by the descriptor's ordering rule. A block with two component kinds holds both descriptor ranges.

| Member | Type | Meaning |
|---|---|---|
| `tier` | str | `overview`, `map` or `detail` |
| `kind` | str | `overview`, `map_layer`, `detail_block`, `vocab_block`, `token_index` |
| `key` | str | unique in the pack |
| `seg` | int | index into `segments` |
| `offset` | int | byte offset in the segment |
| `length` | int | stored length in bytes |
| `raw_length` | int | decoded length in bytes |
| `codec` | str | `none` or `zstd` |
| `sha256` | str | hash of the stored bytes |

`chunks` is ordered by kind in the order of the table below, then by key (byte order).

| Kind | Code | Tier | Key | Count |
|---|---|---|---|---|
| `overview` | 1 | `overview` | `overview` | exactly one |
| `map_layer` | 2 | `map` | `L{layer:02}`, or `L{layer:02}G{group:03}` for MoE | one per block |
| `detail_block` | 3 | `detail` | `D{first:010}` | covers every neuron id exactly once |
| `vocab_block` | 4 | `detail` | `V{first:08}` | covers local ids exactly once |
| `token_index` | 5 | `detail` | `T{first:08}` | covers local ids exactly once |

A descriptor is MoE for this purpose when any `topology.layer_specs` entry has `experts > 0`; then every map key carries the group.

Chunk kind codes 6 (rollouts) and 7 (contexts) are reserved, and 8 and above are unassigned. They are additive: a new kind does not raise `version` or `min_reader`. Entries of such kinds come after `token_index`, ordered by kind name and then key.

### Content addressing

A chunk is identified by the SHA-256 of its stored bytes, and caches are keyed by that hash. A re-pack keeps the hash of every unchanged chunk, so cached chunks survive it even when their segment or offset moved. For `zstd` chunks this holds only when both packs were compressed by the same zstd version at the same level.

### Codecs

- `none`: the stored bytes are the raw chunk, `length == raw_length`.
- `zstd`: a single zstd frame whose header records the content size, which equals `raw_length`. A reader never allocates more than `raw_length` for a chunk.

## Raw chunk layout

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | magic `NXC1` |
| 4 | 2 | u16 kind code |
| 6 | 2 | u16 reserved, 0 |
| 8 | 4 | u32 column count C |
| 12 | 4 | u32 reserved, 0 |
| 16 | 40 x C | column directory |

Each directory entry, offsets relative to the entry:

| Offset | Size | Field |
|---|---|---|
| 0 | 16 | name, `[a-z0-9_]{1,16}`, NUL padded, unique in the chunk |
| 16 | 1 | u8 dtype |
| 17 | 7 | reserved, 0 |
| 24 | 8 | u64 element count |
| 32 | 8 | u64 byte offset of the data from the chunk start, a multiple of 8 |

Dtype codes: 1 u8, 2 i8, 3 u16, 4 i16, 5 u32, 6 i32, 7 u64, 8 i64, 9 f32, 10 f64.

Column data follows the directory in directory order, at ascending, non-overlapping offsets, with zero padding to 8. The chunk length is the end of the last column rounded up to 8. Writers zero the reserved fields; readers ignore them.

## Columns

Symbols: R = number of blocks, n = neurons in the block of the chunk, K and M from `params`. The pad value for ids is `0xFFFFFFFF`. A reader requires the columns listed for a kind and ignores others. It finds each column by its name in the column directory, never by its position.

Pole codes are those of the canonical dataset (`specs/dataset.md`): 0 positive, 1 negative, 255 not pole-specific. Lens ids are those of `lenses`, and stat ids index `stats`. Link kind codes are 0 `routing_weighted` and 1 `weights_only`; they ascend with the names.

`x = floor(layout_x * xy_scale + 0.5)` in binary64, and `y` likewise.

### `overview`

| Column | Dtype | Length | Meaning |
|---|---|---|---|
| `r_supported` | u32 | R | neurons of the block with flag bit 0 or 1 set |
| `r_bright` | u8 | R | mean `bright` of the block |
| `lod_range` | u32 | Q | block index of the cell, counting blocks in id order |
| `lod_x`, `lod_y` | u16 | Q | cell centre, scaled by `xy_scale` |
| `lod_n` | u32 | Q | neurons in the cell |
| `lod_b` | u8 | Q | mean `bright` of the cell |
| `top_id` | u32 | B | the B = min(512, neuron count) brightest neurons, by brightness descending then id |
| `top_b` | u8 | B | their brightness |

The level of detail is a `lod_grid` x `lod_grid` grid per block. Only non-empty cells are stored, sorted by block, then y, then x. With G = `lod_grid` and S = `xy_scale`, in integer arithmetic: a neuron is in cell `cx = x * G // (S + 1)` (likewise `cy`), and the centre of cell `c` is `((2c + 1) * S + G) // (2G)`. A mean of n values is `(2 * sum + n) // (2n)`.

### `map_layer`

Row `i` is the neuron `first id of the block + i`.

| Column | Dtype | Length | Meaning |
|---|---|---|---|
| `x`, `y` | u16 | n | layout position |
| `flags` | u8 | n | bit 0 positive pole supported, bit 1 negative pole supported, bit 2 support was tested (the neuron is in the catalog) |
| `bright` | u8 | n | brightness |
| `tok` | u32 | n x 2 x K | local token ids of the default lens at `(i*2 + pole)*K + rank`, padded |
| `lnk` | u32 | n x 2 x M | linked neuron ids at `(i*2 + dir)*M + rank`, padded; see below |
| `lnk_w` | i8 | n x 2 x M | quantized signed weight, see below; 0 where `lnk` is the pad |
| `lnk_scale` | f32 | 1 | largest absolute weight among the links stored in `lnk`, 0 if it has none |

For neuron n, take every link row where n is the source or the target. The other neuron is the target or the source. Direction 0 holds links whose other neuron is in a later layer (n is the source), direction 1 those whose other neuron is in an earlier layer (n is the target). Links inside n's layer are left out of the map tier. Within a direction, rank by absolute weight descending, then by the other neuron's id ascending, then by link kind code, and keep the first M.

With w the signed weight and `lnk_scale` the float32 value stored in the chunk, `q = floor(127 * |w| / lnk_scale + 0.5)` in binary64, negated when w is negative. q is 0 when `lnk_scale` is 0.

### `detail_block`

| Column | Dtype | Length | Meaning |
|---|---|---|---|
| `ids` | u32 | 2 | first neuron id, neuron count |
| `lens_nid` | u32 | r | neuron |
| `lens_id` | u8 | r | lens |
| `lens_pole` | u8 | r | pole |
| `lens_tok` | u32 | r | local token id |
| `lens_score` | f32 | r | score; the quiet NaN `0x7FC00000` when the row has none |
| `link_nid` | u32 | l | neuron in this block |
| `link_dir` | u8 | l | 0: `link_nid` is the row's source (the other neuron reads from it). 1: `link_nid` is the row's target |
| `link_other` | u32 | l | the other neuron, any id |
| `link_w` | f32 | l | signed weight |
| `link_kind` | u8 | l | link kind code |
| `stat_nid` | u32 | s | neuron |
| `stat_pole` | u8 | s | pole |
| `stat_id` | u16 | s | stat id |
| `stat_v` | f32 | s | value |

Row order, so that a reader can find a neuron's rows by binary search:

- lens rows by neuron, lens, pole, rank (rank is the row's position among the rows with the same first three);
- link rows by `link_nid`, `link_dir`, absolute weight descending, `link_other` ascending, `link_kind` ascending;
- stat rows by neuron, stat id, pole.

Blocks are contiguous neuron id ranges. Their size is the packer's choice (the target is 64-256 KB raw), so it is not in `params`: a reader finds the block of a neuron by binary search over the `D` keys, taking the last key whose first id is not above the neuron id.

### `vocab_block`

The local vocabulary is every token id referenced by any lens row, sorted by tokenizer id. A token's local id is its position in that list. Block `i` holds local ids `i * vocab.block` up to `local_count`, at most `vocab.block` of them.

| Column | Dtype | Length | Meaning |
|---|---|---|---|
| `ids` | u32 | 2 | first local id, count |
| `global` | u32 | count | tokenizer ids, ascending, also across blocks |
| `txt_off` | u32 | count + 1 | start of each string in `txt`; the first is 0, the last the length of `txt` |
| `txt` | u8 | any | the strings, each valid UTF-8 |

### `token_index`

Posting lists are very uneven, so blocks are closed by size, not by token count. A packer walks the local ids in order and counts 6 bytes a posting and 4 a token; a token that would take the block past the target starts a new one, and a block always takes at least one token. The target is the packer's choice (512 KiB by default). `index.firsts` lists each block's first local id, and a reader finds the block of a token as the last one whose first id is not above it.

| Column | Dtype | Length | Meaning |
|---|---|---|---|
| `ids` | u32 | 2 | first local id, count |
| `post_off` | u32 | count + 1 | posting range of each token; the first is 0, the last p |
| `post_nid` | u32 | p | neuron |
| `post_lens` | u8 | p | lens |
| `post_pole` | u8 | p | pole |

There is one posting per lens row. The postings of a token are sorted by lens, then the token's rank in that neuron's list, then neuron id, then pole.

## Derivation from `nx.dataset/1`

A packer derives the pack from a canonical dataset (`specs/dataset.md`) by these rules. All real arithmetic is IEEE 754 binary64 with the operations in the order written. Inputs stored as float32 are widened first. Two conforming packers therefore produce the same raw chunk bytes from one dataset when they choose the same block sizes and index target.

- **Default lens:** the lowest-id lens whose `kind` is `steer`, else the lowest lens id.
- **`tok`:** the default lens's rows of poles 0 and 1, the first K by rank. Rows of pole 255 are left out of the map tier.
- **Flags:** bit 0 is set when the neuron's `supported_BH` value for pole 0 equals 1, bit 1 likewise for pole 1, and bit 2 when the neuron has at least one `supported_BH` row.
- **Lens ids:** a packer refuses a dataset with more than 256 lenses. It copies lens ids unchanged when all are below 256. Otherwise it numbers the lenses 0, 1, 2 and so on in ascending order of dataset id, and `lenses` lists each under its pack id.
- **Detail rows:** a detail block holds the lens rows and stat rows of its neurons, and one link row for every dataset link row that has one of its neurons as source (dir 0) or as target (dir 1). A link whose two neurons are in one block appears twice.
- **`link_w`:** `sign * weight`; a zero weight is written as `+0.0`.
- **`stat_v`:** the float64 value rounded to the nearest float32; a packer refuses a value that rounds to infinity. A display prints no more digits than float32 holds.
- **Map links:** the `lnk` rule under `map_layer`.
- **`stats` and `enums`:** `stats` is every stat name of the dataset, sorted; `enums` copies the dataset manifest's `enums`.
- **`link_window`:** `params.link_window` copies the dataset manifest's.
- **Sources:** `sources` copies the dataset manifest's `sources`. `notices` holds one string per source, `<name> <revision>: <licence>`, and a packer may add licence texts it is given.

### Brightness

`bright = floor(255 * min(1, max(0, steer_kl_max) / p99) + 0.5)`, where `steer_kl_max` is the largest of the neuron's `steer_kl` values. `p99` is the nearest-rank 99th percentile: sort `steer_kl_max` ascending over the n neurons that have at least one `steer_kl` row and take the element at index `(99 * n + 99) // 100 - 1`, counting from 0, with no interpolation. `bright` is 0 for a neuron without a `steer_kl` row, and for every neuron when `p99` is not above 0.

## Loading

1. `manifest.json`, whole.
2. The overview chunk.
3. Map chunks, nearest to the camera first.
4. Detail blocks, when a neuron is selected.
5. Vocabulary and token index blocks, when tokens must be shown or searched.

## Reader rules

- Refuse a pack whose `format` is not `nx.pack`, or whose `min_reader` is above the reader's version (2), and show nothing of it. A version 1 pack has no `index.firsts` and is refused as damaged.
- Refuse a manifest that does not parse, or whose `descriptor_hash` does not match its descriptor.
- Ignore unknown manifest members.
- Refuse an unknown chunk kind only when the app asks for such a chunk.
- Verify every chunk before use: stored SHA-256, codec, `raw_length`, header, kind code, column dtypes and lengths.
- On a failed chunk, fetch it once more from the source, not the cache. If it fails again, mark it failed and keep drawing what is loaded.

## Validator

```
cd tools/py && uv run python -m nx_tools.validate_pack <pack dir>
```

It prints one line per failure and exits 1, or prints a size table per tier and exits 0. It checks the manifest's canonical form and version members, `default_lens`, the order of `lenses` and `stats`, the descriptor and its hashes, every segment's size and hash, chunk order and placement, every chunk's hash, codec, header and kind, the columns, dtypes and lengths above, id ranges, block coverage, pad weights, the number and order of `top_id`, the order of LOD cells and detail rows, link direction against neuron ids, and the order of each token's postings. It does not recompute derived values (brightness, level of detail, quantized weights) from a dataset.

`specs/fixtures/pack/` holds `tiny_none` and `tiny_zstd`, built by the reference packer from `specs/fixtures/dataset/tiny` with `vocab.block` 8, an index target of 160 bytes and 4 neurons per detail block, and `bad/`, one defect each. A packer under test compares raw chunks (codec `none`), because zstd output differs between implementations.

| Variant | Defect | Validator output contains |
|---|---|---|
| `min_reader_3` | `min_reader` is 3 | `min_reader` |
| `truncated_manifest` | manifest cut at half its length | `manifest` |
| `flipped_chunk` | one byte flipped in the first map chunk | `sha256` |
| `unknown_dtype` | a column with dtype 11, all hashes recomputed | `dtype` |

## Versioning

Readers decide by `min_reader` alone; `version` records the writer's format version and is at least `min_reader`. An incompatible change bumps `version` and `min_reader` together. An additive change keeps `min_reader`, and the old app ignores what it does not know.
