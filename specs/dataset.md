# Canonical dataset, `nx.dataset/1`

The source of truth for one model and variant. The weight mapper and the sweep runner write it, and the packer reads it to build the app pack (design spec section 4.3). It is published on Hugging Face.

Tables are Arrow IPC files (Feather v2), dense arrays are safetensors files, and every table has a parquet mirror for the Hugging Face viewer and DuckDB. The packer and the app read the Arrow and safetensors files and never the parquet.

Reference code: `tools/py/nx_tools/dataset.py` (writer and validator). A tiny valid dataset is in `specs/fixtures/dataset/tiny/`, written by `nx_tools.make_tiny_dataset`.

```sh
uv run python -m nx_tools.validate_dataset <dir>   # prints each broken rule, exit 1 if any
```

## Layout

```
descriptor.json                        the model descriptor (specs/descriptor.md)
manifest.json                          the list of finished shards
tables/neurons/L{ll}.arrow
arrays/layout/L{ll}.safetensors
tables/lenses.arrow
tables/lens/L{ll}.arrow
tables/links/L{ll}.arrow
tables/stats/L{ll}.arrow
tables/vocab.arrow
mirror/parquet/...                     each table's path with .parquet, same rows
```

`ll` is the layer, zero-padded to at least two digits. `ggg`, used below for MoE, is the group, zero-padded to at least three digits.

## Sharding

`lenses` and `vocab` cover the whole model. The other tables and the layout arrays have one shard per (layer, group). A `links` shard holds the rows whose **source** neuron is in its (layer, group).

In a MoE model (any layer with `experts > 0`), the group is the expert id, and every per-group file is named `L{ll}G{ggg}`, group 0 and dense layers included: `tables/links/L03G017.arrow`. Links are therefore blocked by source expert. A dense model has no `G` suffix and every group is 0.

A shard is finished when the manifest lists it. A writer writes the file first and lists it afterwards, and a resumed sweep starts after the last listed shard. Files that are not listed are ignored.

A valid dataset lists `lenses`, `vocab`, and a `neurons` and a `layout` shard for every (layer, group) of the descriptor. `lens`, `links` and `stats` shards may be absent, so a half-swept model is valid.

## manifest.json

UTF-8 JSON. It is not hashed, so its formatting is free; the reference writer uses sorted keys and two-space indentation, with no timestamps.

| Member | Type | Meaning |
|---|---|---|
| `schema` | string | `"nx.dataset/1"` |
| `descriptor_hash` | string | hash of `descriptor.json` as specs/descriptor.md defines it |
| `params` | object | `link_window`: int >= 0, 4 for published models |
| `enums` | object | stat name to list of labels, see Stats |
| `shards` | array | finished shards |
| `sources` | array | `{"name", "revision", "licence"}` per input |

A shard entry:

| Member | Type | Meaning |
|---|---|---|
| `table` | string | `neurons`, `layout`, `lenses`, `lens`, `links`, `stats`, `vocab` |
| `layer`, `group` | int | both 0 for `lenses` and `vocab`, where they mean nothing |
| `path` | string | relative to the dataset directory, `/`-separated, no `..` |
| `rows` | int | table rows; for `layout`, the neuron count |
| `sha256` | string | 64 lowercase hex, of the Arrow or safetensors file (the mirror is not hashed) |
| `provenance` | object | see below |

Provenance, all members present, `null` where they do not apply:

| Member | Type | Meaning |
|---|---|---|
| `schema` | string | `"nx.dataset/1"` |
| `descriptor_hash` | string | equal to the manifest's |
| `producer` | string | program and version, for example `nx-importer@<git describe>` |
| `engine` | `{"name", "commit"}` or null | the engine a sweep drove |
| `dtype` | string | dtype of the weights or activations the numbers came from |
| `design` | string | sweep design, or the source revision for imported data |
| `prompt_set_hash` | string or null | |
| `seeds` | int array or null | |
| `conformance` | object or null | conformance kit result for the engine and variant |

## Tables

Each file is uncompressed Arrow IPC file format with no dictionary deltas. The reference writer emits one record batch (none when the table is empty); readers accept any number. Columns appear in the order below, with these types, and hold no nulls except where marked. A column not marked nullable has its Arrow field `nullable` flag false; `lens.score` has it true. A dictionary column's index type is int32 and its `ordered` flag false. Rows are **strictly increasing** on the sort key, so the key is also unique. Strings sort by UTF-8 bytes.

Neuron ids are the descriptor's dense u32 ids.

### neurons

Sort: `neuron`. A shard holds exactly the neurons of its (layer, group).

| Column | Type | Meaning |
|---|---|---|
| `neuron` | uint32 | id |
| `layer` | uint32 | |
| `group` | uint32 | expert id, 0 for dense |
| `index` | uint32 | position within its range |
| `kind` | utf8 | component kind, `mlp` |

Example: `(9, 1, 0, 1, "mlp")`.

### lenses

Sort: `lens`. One row per lens.

| Column | Type | Meaning |
|---|---|---|
| `lens` | uint32 | lens id, local to the dataset |
| `name` | utf8 | what the app shows |
| `kind` | utf8 | see below |
| `source` | utf8 | who produced it |
| `score` | utf8 | what `lens.score` means, empty if the lens has none |

| Kind | Meaning |
|---|---|
| `steer` | tokens whose probability steering the neuron changes most |
| `logit` | logit lens of the neuron's output weights |
| `s` | upstream `s_index` lens |
| `r` | upstream `r_index` lens |
| `jpp` | upstream `jpp_index` lens |
| `catalog_s` | the neuron catalog's S-lens tokens |
| `measured_drivers` | the catalog's tokens measured to drive the neuron |

A new kind is an additive change; readers show a kind they do not know by its `name`.

Example: `(1, "measured_drivers", "measured_drivers", "nx-tiny", "mean signed activation")`.

### lens

Sort: `neuron, lens, pole, rank`.

| Column | Type | Meaning |
|---|---|---|
| `lens` | uint32 | a row of `lenses` |
| `neuron` | uint32 | in the shard's (layer, group) |
| `pole` | uint8 | see Poles |
| `rank` | uint16 | 0 is the strongest |
| `token` | uint32 | below `tokenizer.vocab_size`, with a row in `vocab` |
| `score` | float32, nullable | finite when not null |

Example: `(0, 0, 0, 0, 1, null)`: lens 0, neuron 0, positive pole, top token 1, no score.

### links

Sort: `source, target, kind`.

| Column | Type | Meaning |
|---|---|---|
| `source` | uint32 | in the shard's (layer, group) |
| `target` | uint32 | below `neuron_count` |
| `sign` | int8 | -1 or 1 |
| `weight` | float32 | finite magnitude, >= 0; the signed weight is `sign * weight` |
| `kind` | utf8 | `weights_only` or `routing_weighted` |

`source` is the neuron in the earlier layer and `target` the neuron in the later layer: the earlier neuron writes what the later one reads. When both are in one layer, `source` is the lower id. Because ids ascend with the layer, `source < target` in every row, and a (source, target) pair appears at most once per `kind`.

The window rule: `0 <= layer(target) - layer(source) <= link_window` for every row, and a `weights_only` link never stays inside its layer. Long-range links are not part of a dataset; the app computes them on demand into the overlay store.

Example: `(0, 9, -1, 0.1, "weights_only")`.

### stats

Sort: `neuron, stat, pole`, with `stat` sorted by its string value, not its dictionary index.

| Column | Type | Meaning |
|---|---|---|
| `neuron` | uint32 | in the shard's (layer, group) |
| `pole` | uint8 | see Poles |
| `stat` | dictionary<int32, utf8> | stat name |
| `value` | float64 | finite |

Booleans are 0 or 1. A stat whose name is a key of `manifest.enums` holds an integer index into that list of labels.

| Stat | Meaning |
|---|---|
| `steer_kl` | KL divergence caused by steering toward this pole |
| `supported_BH`, `supported_BY` | catalog support after Benjamini-Hochberg or Benjamini-Yekutieli correction (boolean) |
| `sampling_stable` | catalog stability flag (boolean) |
| `joint_q_BH`, `joint_q_BY`, `driver_q_BH`, `heldout_read_q_BH` | catalog q values |
| `sampling_cosine` | catalog sampling cosine |
| `confidence_flag` | catalog confidence category (enum) |

New names are additive.

Example: `(0, 1, "supported_BH", 1.0)`.

### vocab

Sort: `token`.

| Column | Type | Meaning |
|---|---|---|
| `token` | uint32 | below `tokenizer.vocab_size` |
| `text` | utf8 | decoded text, leading spaces and control characters kept |

It must cover every token a `lens` shard names; it need not cover the whole vocabulary. A token that is not valid UTF-8 on its own is stored with U+FFFD replacements.

Example: `(5, " cat")`.

## Poles

| Code | Meaning |
|---|---|
| 0 | positive |
| 1 | negative |
| 255 | not pole-specific |

## Layout arrays

A safetensors file is:

1. 8 bytes: header length N, u64 little-endian.
2. N bytes: a JSON object, one member per tensor `{"dtype", "shape", "data_offsets": [begin, end]}`, plus `__metadata__`, an object of strings. Trailing spaces pad it.
3. The data. Offsets count from the end of the header; values are little-endian and row-major.

The dtypes a dataset uses are `F32`, `U32`, `F16` and `BF16`; layout files use the first two.

| Tensor | Type | Shape | Required | Meaning |
|---|---|---|---|---|
| `xy` | F32 | [n, 2] | yes | position of each neuron in the layer sheet, in [0, 1] |
| `cell` | U32 | [n] | no | grid cell, below W * H |

`n` is the shard's neuron count, and row `i` is the neuron with the shard's `i`-th id.

| Metadata | Required | Meaning |
|---|---|---|
| `method` | yes | how the positions were made |
| `grid` | with `cell` | `"WxH"` |

The reference writer orders the tensors `xy`, `cell`, sorts the metadata keys and pads the header to a multiple of 8, so the same input gives the same bytes. `safetensors.numpy.save_file` does not: it orders metadata keys differently from run to run.

Layout is keyed to the base model, so every variant of a model ships the same positions.

## Reserved tables

These names are reserved. They are not produced before M2 or M3, and their schema is fixed when first produced; the columns here are provisional. Validators check only the hash of a shard whose table they do not know.

| Table | Rows | Provisional columns |
|---|---|---|
| `rollouts` | steered generations per neuron | `neuron` uint32, `prompt_id` uint32, `dose` float32, `seed` uint64, `token_ids` list<uint32>, `logprobs` list<float32> |
| `contexts` | top activating contexts per neuron | `neuron` uint32, `rank` uint16, `token_ids` list<uint32>, `position` uint32, `activation` float32 |
| `agreement` | a variant against its base model | `neuron` uint32, `table` utf8 (`lens` or `links`), `k` uint16, `overlap` float32 |

## MoE

- The group id is the expert id, taken from the descriptor's ranges.
- Every per-group file carries the `G{ggg}` suffix.
- Weight-only links are `weights_only`; links weighted by routing frequency come from sweeps and are `routing_weighted`. Both may hold the same (source, target).
- Routing frequency is a `stats` row; its name is fixed with the first MoE sweep.

## Versioning

The schema string is `nx.dataset/<major>`. A reader refuses any major it does not know. New tables, lens kinds, stat names and enum entries are additive and keep the major. Changing a column, a sort key or a rule above takes a new major.

## What the validator checks

- `descriptor.json` is a valid descriptor and carries a `meta.hash` that matches it.
- Manifest schema, `descriptor_hash`, `link_window`, the required shards, no shard listed twice.
- Per shard: SHA-256 first (a mismatched file is not parsed), provenance, canonical path, then schema, row count, nulls and sort order.
- Ids within the shard and below `neuron_count`; `neurons` rows equal to the descriptor's ranges.
- Poles, token ids, vocab and lens references, link direction, sign, weight, kind and window, enum and boolean values, finite floats.
- Layout dtypes, shapes, `xy` range and cell range.

It returns one string per broken rule, `<file>: <rule>: <detail>`, and never raises on a damaged file. It does not compare the parquet mirror, and it does not detect compressed bodies or dictionary deltas: the packer's Arrow reader has to refuse them.
