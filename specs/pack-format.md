# App pack format, `nx.pack` version 1

The app pack is the compact, quantized form of one canonical dataset, read natively from disk and streamed from a CDN on the web. The packer writes it, the app reads it, and `tools/py/nx_tools/pack_ref.py` is the reference writer, reader and validator. Where this document and that code disagree, this document is wrong or the code is wrong, and the disagreement must be resolved in both.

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

## Manifest

`manifest.json` is canonical JSON: UTF-8, object keys sorted by Unicode code point, no insignificant whitespace, integers only in 0..2^53-1, strings escaped as Python `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` does. The file's bytes equal the canonical serialisation of its own parse.

| Member | Type | Meaning |
|---|---|---|
| `format` | str | `"nx.pack"` |
| `version` | int | 1 |
| `min_reader` | int | lowest reader version that can read this pack |
| `descriptor` | object | the model descriptor, as in `specs/descriptor.md`, with its `meta.hash` |
| `descriptor_hash` | str | SHA-256 of the canonical JSON of the descriptor without `meta.hash` |
| `params` | object | ints `link_window`, `map_tokens_per_pole` (K), `map_links_per_direction` (M), `lod_grid`, `xy_scale`. M1 values: 4, 6, 6, 24, 65535 |
| `lenses` | array | `{"id": int, "name": str, "kind": str, "score": str}`. `score` names what `lens_score` holds, empty when the lens has no score |
| `default_lens` | int | lens id whose tokens fill the map tier |
| `stats` | array of str | stat names; the index is the stat id |
| `enums` | object | stat name to array of str; the stat's value is an index into the array |
| `vocab` | object | ints `local_count` and `block` |
| `index` | object | int `block` |
| `segments` | array | `{"path": str, "size": int, "sha256": str}`, in segment order |
| `chunks` | array | chunk entries, see below |
| `sources` | array | `{"name": str, "revision": str, "licence": str}` |
| `notices` | array of str | licence notices the app must be able to show |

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

A chunk is identified by the SHA-256 of its stored bytes, and caches are keyed by that hash. A re-pack keeps the hash of every unchanged chunk, so cached chunks survive it even when their segment or offset moved.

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

Symbols: R = number of blocks, n = neurons in the block of the chunk, K and M from `params`. The pad value for ids is `0xFFFFFFFF`. A reader requires the columns listed for a kind and ignores others.

Pole codes are those of the canonical dataset (`specs/dataset.md`): 0 positive, 1 negative, 255 not pole-specific. Lens ids are those of `lenses`, and stat ids index `stats`.

`x = floor(layout_x * xy_scale + 0.5)`, and `y` likewise.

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
| `flags` | u8 | n | bit 0 positive pole supported, bit 1 negative pole supported, bit 2 present in the catalog |
| `bright` | u8 | n | brightness |
| `tok` | u32 | n x 2 x K | local token ids of the default lens at `(i*2 + pole)*K + rank`, padded |
| `lnk` | u32 | n x 2 x M | linked neuron ids at `(i*2 + dir)*M + rank`, padded; see below |
| `lnk_w` | i8 | n x 2 x M | `round(127 * w / lnk_scale)`, signed, halves away from zero; 0 where `lnk` is the pad |
| `lnk_scale` | f32 | 1 | largest absolute weight among the links of the chunk, 0 if it has none |

For neuron n, take every link row where n is the source or the target, from shards within `link_window` layers. The other neuron is the target or the source. Direction 0 holds links whose other neuron is in a later layer, direction 1 those whose other neuron is in an earlier layer. Links inside n's layer are left out of the map tier. Within a direction, rank by absolute weight descending, then by the other neuron's id ascending, then by link kind name.

### `detail_block`

| Column | Dtype | Length | Meaning |
|---|---|---|---|
| `ids` | u32 | 2 | first neuron id, neuron count |
| `lens_nid` | u32 | r | neuron |
| `lens_id` | u8 | r | lens |
| `lens_pole` | u8 | r | pole |
| `lens_tok` | u32 | r | local token id |
| `lens_score` | f32 | r | score; the quiet NaN `0x7FC00000` when the row has none |
| `link_src` | u32 | l | neuron in this block |
| `link_dst` | u32 | l | linked neuron, any id |
| `link_w` | f32 | l | signed weight |
| `stat_nid` | u32 | s | neuron |
| `stat_pole` | u8 | s | pole |
| `stat_id` | u16 | s | stat id |
| `stat_v` | f32 | s | value |

Row order, so that a reader can find a neuron's rows by binary search:

- lens rows by neuron, lens, pole, rank (rank is the row's position among the rows with the same first three);
- link rows by source, then absolute weight descending, then `link_dst` ascending, then link kind name;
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

Block boundaries follow the rule of `vocab_block`, with `index.block`.

| Column | Dtype | Length | Meaning |
|---|---|---|---|
| `ids` | u32 | 2 | first local id, count |
| `post_off` | u32 | count + 1 | posting range of each token; the first is 0, the last p |
| `post_nid` | u32 | p | neuron |
| `post_lens` | u8 | p | lens |
| `post_pole` | u8 | p | pole |

There is one posting per lens row. The postings of a token are sorted by lens, then the token's rank in that neuron's list, then neuron id, then pole.

## Derivation from `nx.dataset/1`

A packer derives the pack from a canonical dataset (`specs/dataset.md`) by these rules.

- **Default lens:** the lens named `steer`, else the lowest lens id.
- **`tok`:** the default lens's rows of poles 0 and 1, the first K by rank. Rows of pole 255 are left out of the map tier.
- **Flags:** bit 0 is set when the neuron's `supported_BH` value for pole 0 equals 1, bit 1 likewise for pole 1, and bit 2 when the neuron has any stat row other than `steer_kl`.
- **Lens ids:** a packer refuses a dataset with more than 256 lenses. It copies lens ids unchanged when all are below 256. Otherwise it numbers the lenses 0, 1, 2 and so on in ascending order of dataset id, and `lenses` lists each under its pack id.
- **Detail rows:** a detail block holds the lens rows and stat rows of its neurons, and the link rows whose source is one of its neurons.
- **Map links:** the `lnk` rule under `map_layer`.
- **Sources:** `sources` copies the dataset manifest's `sources`.

### Brightness

`bright = floor(255 * min(1, steer_kl_max / p99) + 0.5)`, where `steer_kl_max` is the largest of the neuron's `steer_kl` values and `p99` is the 99th percentile (linear interpolation) of `steer_kl_max` over the neurons that have at least one `steer_kl` row. It is 0 for a neuron without a `steer_kl` row, and for every neuron when `p99` is 0.

## Loading

1. `manifest.json`, whole.
2. The overview chunk.
3. Map chunks, nearest to the camera first.
4. Detail blocks, when a neuron is selected.
5. Vocabulary and token index blocks, when tokens must be shown or searched.

## Reader rules

- Refuse a pack whose `format` is not `nx.pack`, or whose `min_reader` is above the reader's version (1), and show nothing of it.
- Refuse a manifest that does not parse, or whose `descriptor_hash` does not match its descriptor.
- Ignore unknown manifest members.
- Refuse an unknown chunk kind only when the app asks for such a chunk.
- Verify every chunk before use: stored SHA-256, codec, `raw_length`, header, kind code, column dtypes and lengths.
- On a failed chunk, fetch it once more from the source, not the cache. If it fails again, mark it failed and keep drawing what is loaded.

## Validator

```
cd tools/py && uv run python -m nx_tools.validate_pack <pack dir>
```

It prints one line per failure and exits 1, or prints a size table per tier and exits 0. It checks the manifest's canonical form and version members, `default_lens`, the descriptor and its hashes, every segment's size and hash, chunk order and placement, every chunk's hash, codec, header and kind, the columns, dtypes and lengths above, id ranges, block coverage, pad weights, the number and order of `top_id`, the order of LOD cells and detail rows, and the order of each token's postings. It does not recompute derived values (brightness, level of detail, quantized weights) from a dataset.

`specs/fixtures/pack/` holds `tiny_none` and `tiny_zstd`, built from the `dense_min` descriptor, and `bad/`, one defect each:

| Variant | Defect | Validator output contains |
|---|---|---|
| `min_reader_2` | `min_reader` is 2 | `min_reader` |
| `truncated_manifest` | manifest cut at half its length | `manifest` |
| `flipped_chunk` | one byte flipped in the first map chunk | `sha256` |
| `unknown_dtype` | a column with dtype 11, all hashes recomputed | `dtype` |

## Versioning

Readers decide by `min_reader` alone; `version` records the writer's format version and is at least `min_reader`. An incompatible change bumps `version` and `min_reader` together. An additive change keeps `min_reader`, and the old app ignores what it does not know.
