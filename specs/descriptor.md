# Model descriptor, `nx.descriptor/1`

## 1. Purpose

A descriptor states which model and variant a piece of data belongs to, and how its neurons are numbered. There is one descriptor file per model and variant, stored at `descriptors/<base_model>/<variant>.json`.

Canonical datasets, app packs and the engine `hello` reply each carry a copy of the descriptor or its hash. The dataset, pack and engine specs say where. Whenever two descriptors meet (pack and engine, overlay and pack), the comparison rule in section 6 applies.

## 2. File encoding

A descriptor file is a UTF-8 JSON object with no byte order mark. Object keys within one object must be unique. A reader may reject a file with duplicate keys; the reference implementation does not detect them. The file may use any whitespace and key order; only the canonical form is hashed.

### Numbers

Every number is an integer from 0 to 2^53 - 1 (9007199254740991). Negative numbers, fractions and exponents are invalid; `-0` is read as 0. The upper bound keeps values exact in JSON readers that use doubles.

### Canonical form

The canonical form of a value is the UTF-8 encoding of:

- Objects: `{`, the members sorted by key in Unicode code point order, separated by `,`, each written as the key string, `:`, the value, then `}`.
- Arrays: `[`, the elements in their stored order separated by `,`, then `]`.
- `true`, `false`, `null` as written.
- Integers in decimal with no sign and no leading zeros.
- Strings in double quotes, escaped as below.

There is no whitespace between tokens and no trailing newline.

| Character | Written as |
|---|---|
| `"` | `\"` |
| `\` | `\\` |
| U+0008, U+0009, U+000A, U+000C, U+000D | `\b`, `\t`, `\n`, `\f`, `\r` |
| other U+0000 to U+001F | `\u00xx` with lowercase hex digits |
| everything else, including `/`, U+007F, U+2028 and non-ASCII | itself, as UTF-8 |

Strings must be sequences of Unicode scalar values (no lone surrogates). No Unicode normalization is applied.

This matches Python's `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.

### Examples

Key order. Uppercase (U+0042) sorts before `_` (U+005F), which sorts before lowercase:

```
input      {"b": 1, "B": 2, "a": 3, "_": 4}
canonical  {"B":2,"_":4,"a":3,"b":1}
```

Keys above U+FFFF sort by code point, so U+FF01 comes before U+1F600. A UTF-16 code unit sort, the default string sort in JavaScript, gives the opposite order and is wrong here.

```
canonical  {"！":1,"😀":2}
bytes      7b 22 ef bc 81 22 3a 31 2c 22 f0 9f 98 80 22 3a 32 7d
```

String escaping. The value holds, separated by spaces: U+001F, `"`, `\`, `/`, newline, tab, U+007F, U+2028, `é`:

```
bytes      7b 22 73 22 3a 22
           5c 75 30 30 31 66 20 5c 22 20 5c 5c 20 2f 20 5c 6e 20 5c 74 20
           7f 20 e2 80 a8 20 c3 a9
           22 7d
```

The first seven bytes after the opening quote of the value spell `\u001f` followed by a space.

## 3. Members

All members listed are required, except `meta.hash` in an input file.

| Member | Type | Meaning and allowed values |
|---|---|---|
| `schema` | string | `"nx.descriptor/1"` or a minor of it, `"nx.descriptor/1.<minor>"` (section 7) |
| `identity.repo` | string | Model repository id, for example `Qwen/Qwen3.5-4B` |
| `identity.revision` | string | Repository commit, 40 lowercase hex characters |
| `identity.base_model` | string | Key of the base model. Layout is keyed to it. A path component: `[a-z0-9][a-z0-9._-]{0,63}` |
| `identity.variant` | string | Variant id. A path component, same pattern |
| `precision.dtype` | string | `bf16`, `f16`, `f32`, or the name of a quantization format: the weights the engine multiplies with |
| `tokenizer.hash` | string | SHA-256 of the bytes of `tokenizer.json` at the revision, 64 lowercase hex characters |
| `tokenizer.vocab_size` | integer | The model's vocabulary size (`vocab_size` in its config), which can exceed the number of tokens in `tokenizer.json` |
| `topology.layers` | integer | Number of layers |
| `topology.hidden` | integer | Hidden size |
| `topology.layer_specs` | array | Exactly `layers` objects, in layer order |
| `topology.layer_specs[].kinds` | array of strings | Component kinds in the layer, for example `["linear_attention", "mlp"]` |
| `topology.layer_specs[].mlp_width` | integer | Neurons of a dense MLP; 0 when the layer has none |
| `topology.layer_specs[].experts` | integer | Expert count; 0 for dense layers |
| `topology.layer_specs[].expert_width` | integer | Neurons per expert; 0 for dense layers |
| `topology.layer_specs[].activation` | string | Activation function, for example `silu_gated` |
| `addressing.neuron_count` | integer | Total neurons, below 2^32 |
| `addressing.ranges` | array | Neuron id ranges, see section 4 |
| `addressing.ranges[].kind` | string | Component kind of the neurons; `mlp` for dense MLPs and for experts |
| `addressing.ranges[].layer` | integer | 0 to `layers - 1` |
| `addressing.ranges[].group` | integer | Expert id; 0 for dense |
| `addressing.ranges[].count` | integer | Neurons in the range, at least 1 |
| `addressing.ranges[].id_base` | integer | Id of the first neuron in the range |
| `sites` | array of strings | Hook sites the model exposes, from `resid_pre`, `resid_post`, `mlp_in`, `mlp_act`, `mlp_out`, `attn_pattern`, `router_logits` |
| `meta.licence` | string | Licence of the model |
| `meta.hash` | string | Optional; when present it must equal the descriptor hash (section 5), 64 lowercase hex characters. Descriptor files under `descriptors/`, dataset `descriptor.json` and pack manifests always carry it |

### What the reference validator checks

For any JSON value, `validate` either accepts it or raises one error, a `ValueError` in the reference implementation, whose message starts with the path of the bad field followed by `:`. The root is `$`. Errors found by the value checks in the first item have paths starting with `$.`; the others omit that prefix (`addressing.ranges[0].kind`). It rejects:

- anywhere in the value: a non-integer number, an integer outside 0 to 2^53 - 1, a string or key with an unpaired surrogate, or a value inside more than 64 nested arrays or objects;
- a root that is not an object;
- a `schema` that is not `nx.descriptor/1` or `nx.descriptor/1.<minor>`;
- a missing or wrongly typed member from the table above, `meta.hash` excepted; `true` and `false` are not integers;
- a member that is not in the table, in any object except `meta`;
- a `revision`, `tokenizer.hash` or present `meta.hash` that is not lowercase hex of the stated length;
- a `base_model` or `variant` that does not match its pattern (section 3);
- a `layer_specs` length other than `layers`;
- ranges that are not contiguous from 0, have a count below 1, a layer out of range, or are out of (layer, group) order;
- a `neuron_count` that differs from the sum of the counts, or is 2^32 or more;
- an unknown site name.

It does not compare `meta.hash` with the computed hash, and does not check the values of `kinds`, `ranges[].kind` or `activation`, that (kind, layer, group) is unique, or that range counts agree with the layer widths. Writers must still get these right. A caller that needs `meta.hash` verified compares it with the computed hash.

## 4. Neuron addressing

A neuron's address is (kind, layer, group, index) within one model. Its dense id is a u32, unique within the model.

Each range covers ids `id_base` to `id_base + count - 1`, and `index` 0 to `count - 1`. Ranges are listed in `id_base` order, the first at 0, each starting where the previous one ends, so they cover `0 .. neuron_count - 1` with no gap or overlap. They are also sorted by `layer`, then `group`; ranges with equal layer and group (two component kinds in one layer) may follow each other in either order. (kind, layer, group) must be unique.

- Address to id: find the range with the same kind, layer and group; the id is `id_base + index`. It is an error if there is no such range or `index >= count`.
- Id to address: binary search for the range with `id_base <= id < id_base + count`; `index` is `id - id_base`. An id at or above `neuron_count` is an error.

A dense model has one `mlp` range per layer with group 0. A mixture-of-experts model has one `mlp` range per layer and expert, with `group` = expert id:

| kind | layer | group | count | id_base | ids |
|---|---|---|---|---|---|
| mlp | 0 | 0 | 4 | 0 | 0 to 3 |
| mlp | 0 | 1 | 4 | 4 | 4 to 7 |
| mlp | 1 | 0 | 4 | 8 | 8 to 11 |
| mlp | 1 | 1 | 4 | 12 | 12 to 15 |

`neuron_count` is below 2^32. Ids are never bit-packed from addresses and never narrowed to fewer than 32 bits.

## 5. Hash

`meta.hash` is the SHA-256 of the canonical form of the descriptor with the member `meta.hash` removed, written as 64 lowercase hex characters. `meta` itself and its other members stay in the hashed bytes. `meta.hash` is excluded so that the file can carry its own hash.

Every other member is hashed, including `identity.variant`, `sites` and `meta.licence`, so two descriptors can compare as `exact` (section 6) and have different hashes.

## 6. Comparison

`compare(a, b)` returns `{"result": ..., "fields": [...]}`. The rules apply in this order; the first that matches decides.

| Difference | result | fields | Effect on live features |
|---|---|---|---|
| `identity.base_model` | `blocked` | `["identity"]` | Blocked against that pack |
| `topology` and/or `addressing` | `blocked` | those that differ, in the order `topology`, `addressing` | Blocked against that pack |
| `identity.repo`, `identity.revision`, `precision`, `tokenizer` | `marked` | any of `dtype`, `repo`, `revision`, `tokenizer`, sorted alphabetically | Live overlays are visibly marked as from a different repository, revision or precision |
| none of the above | `exact` | `[]` | No restriction from the comparison |

A precision difference is reported as `dtype`. A quantized variant is usually published under its own repository id, so `repo` only marks: topology and addressing are what make neuron ids comparable. `topology`, `addressing`, `precision` and `tokenizer` are compared as whole JSON values, with array order significant.

`identity.variant`, `sites` and `meta` are not compared. Sites are checked separately at `hello`: the app greys out what the engine does not offer. `compare` assumes both inputs have passed `validate`.

## 7. Versioning

`schema` is `nx.descriptor/<major>` or `nx.descriptor/<major>.<minor>`, where `<minor>` is a decimal number with no leading zero. A reader accepts every minor of a major it implements and refuses other majors and any other string. A version 1 reader therefore accepts `nx.descriptor/1`, `1.1` and `1.7`, and refuses `nx.descriptor/2`, `nx.descriptor/1.01` and `nx.descriptor/10`.

A minor version may add members inside `meta` only. Readers ignore the members of `meta` they do not know, and those members are part of the hashed bytes. An unknown member anywhere else is an error in every minor. Any other change needs a new major.

## 8. Fixtures and reference implementation

The reference implementation is `tools/py/nx_tools/descriptor.py`. The fixtures are in `specs/fixtures/descriptor/`:

| File | Content |
|---|---|
| `dense_min.json` | Dense model, 2 layers, 16 neurons |
| `moe_min.json` | Mixture of experts, 2 layers of 2 experts, 16 neurons |
| `hashes.json` | Expected descriptor hash of each of the two files |
| `compare_cases.json` | Pairs `a`, `b` with the expected comparison result `want` |
| `canonical_cases.json` | Values `input` with the expected canonical bytes `canonical_hex`, for key order and string escaping |

Any other implementation must reproduce every hash in `hashes.json`, every result in `compare_cases.json` and every byte string in `canonical_cases.json`. These files are frozen: a change to them is a change to the format.
