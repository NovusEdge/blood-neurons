# Engine API

Version 1. This document is the contract between the explorer app, the box agent, the sweep runner and the weight mapper on one side and an inference engine on the other. `tools/py/nx_tools/engine_msgs.py` is the reference encoder and validator, and `specs/fixtures/engine` holds sample recordings.

## 1. Scope

The engine-neutral operations of the design (section 4.2): the handshake `hello`, the operations `read` and `write`, generation with `generate`, and its flow control `cancel` and `ack`. Message definitions do not depend on the transport (section 7). Authentication and tunnelling happen before the first engine message and are not part of this protocol.

## 2. Encoding

Every message is one [MessagePack](https://github.com/msgpack/msgpack/blob/master/spec.md) value: a map with string keys.

MessagePack was picked because Blood ships `pkg/msgpack` with a zero-copy bounded reader and tensors travel as its `bin` type, and Python (`msgpack`) and Rust (`rmp`) have standard readers.

| Rejected | Reason |
|---|---|
| CBOR | Its typed arrays add nothing here, because tensors are raw `bin`. |
| protobuf | Needs schema compilation in three languages. |

### Types

| Name used below | MessagePack form |
|---|---|
| `uint` | any integer form with a value of 0 or more |
| `float` | float32 or float64, finite. An integer is not accepted. |
| `str` | str, UTF-8 |
| `bin` | bin |
| `bool`, `nil` | bool, nil |
| `[T]`, `map` | MessagePack array of T, map with string keys |
| `dtype [shape]`, for example `u32 [N]` | a tensor (section 4) with that dtype and shape |

Duplicate keys in a map are an error. Extension types are not used.

### Size limits

Every receiver accepts messages within these limits and may reject larger ones.

| Limit | Value |
|---|---|
| Message | 67,108,864 bytes |
| One `str` or `bin` | 16,777,216 bytes |
| MessagePack items in one message | 1,048,576 |

## 3. Envelope and errors

All fields listed for a request are required, including those whose value is `nil`, and there are no others. A receiver of a request with a missing or unknown field, at the top level or inside any map defined here, answers `bad_request`.

| Message | Shape |
|---|---|
| Request | `{"v": 1, "id": uint, "op": str, ...op fields}` |
| Response | `{"v": 1, "id": uint, "ok": true, "result": map}` |
| Error response | `{"v": 1, "id": uint, "ok": false, "error": {"code": str, "message": str}}` |
| Stream event | `{"v": 1, "id": uint, "event": str, "seq": uint, ...}` |

`id` is chosen by the client and is unique among its requests still in progress on the connection. Responses and events carry the `id` of their request. `ack` is the exception to both rules (section 5.6).

An engine may answer requests out of order. A message that is not a map with a usable `id` cannot be answered, so the receiver closes the connection.

| `code` | Meaning |
|---|---|
| `bad_request` | The request breaks this document: version, missing or unknown field, wrong type, index out of range. |
| `unsupported_site` | The site is not in the engine's `sites`. |
| `unsupported_op` | The op, reducer kind or intervention mode is not available on this engine. |
| `too_large` | The request exceeds `max_batch`, or its result would exceed `max_capture_bytes`. |
| `not_recorded` | A recorded engine has no matching request (section 9). |
| `cancelled` | A `generate` ended because of a `cancel`. |
| `internal` | Anything else. |

A client treats an unknown `code` as `internal`.

## 4. Tensors

```
{"dtype": str, "shape": [uint], "data": bin}
```

| `dtype` | Bytes per element |
|---|---|
| `f32` | 4 |
| `f16` | 2 |
| `bf16` | 2 |
| `u32` | 4 |
| `i32` | 4 |
| `u8` | 1 |

`data` is little-endian, in C order (the last dimension varies fastest), with `len(data) == prod(shape) * size(dtype)`. A receiver rejects any other length.

## 5. Operations

### 5.1 `hello`

The client sends `hello` first on every connection. It has no fields beyond the envelope.

| Result field | Type | Meaning |
|---|---|---|
| `descriptor` | map | The model descriptor of the loaded model (`specs/descriptor.md`), with `meta.hash`. |
| `descriptor_hash` | str | Its hash. The client computes the hash by `specs/descriptor.md` section 5 and requires both this field and `descriptor.meta.hash` to equal it. |
| `engine` | `{"name": str, "commit": str}` | Engine build. |
| `sites` | [str] | Sites this engine can read and write (section 6). |
| `ops` | [str] | Ops this engine accepts, from `hello`, `read`, `write`, `generate`, `cancel`, `ack`. |
| `reducers` | [str] | Reducer kinds this engine accepts. |
| `limits` | `{"max_batch": uint, "max_capture_bytes": uint}` | Largest number of prompts in one `generate`, and largest total of tensor `data` bytes in one result or one `reads` event. `max_capture_bytes` is at most 16,777,216. |

### 5.2 Selectors and reducers

A **selector** picks what to read or write. All four keys are present.

| Key | Type | Meaning |
|---|---|---|
| `layers` | [uint] or nil | Layer indices; nil is all layers. |
| `groups` | [uint] or nil | Expert ids, 0 for a dense model; nil is all. |
| `neurons` | [uint] or nil | Dense neuron ids from the descriptor; nil is all. Only for site `mlp_act`. |
| `positions` | `"all"`, `"last"` or [uint] | Token positions, 0-based, counted over prompt then generated tokens. |

`layers`, `groups` and `neurons` intersect. Selections are used in ascending order without duplicates, whatever order the request lists them in; `positions` follow the same rule.

A **reducer** is one of the maps below, with no other keys. `topk` and `above` rank neurons by signed value, so they are defined for site `mlp_act` only.

| Reducer | Reduces |
|---|---|
| `{"kind": "values"}` | nothing |
| `{"kind": "topk", "k": uint}` | at each position, the `k` largest of the selected neurons. `k` is at least 1 and at most the number selected. |
| `{"kind": "above", "t": float}` | at each position, the selected neurons with a value greater than `t` |
| `{"kind": "mean"}` | the mean over the selected positions |
| `{"kind": "max"}` | the maximum over the selected positions |

### 5.3 `read`

| Field | Type | Meaning |
|---|---|---|
| `site` | str | One site. |
| `selector` | map | Section 5.2. |
| `reducer` | map | Section 5.2. |
| `prompt` | `{"text": str}` or `{"tokens": [uint]}` | Exactly one of the two keys. |

Interventions installed by `write` apply.

Every result has `tokens` ([uint]): the ids of the tokens at the selected positions, in position order. P is its length. The other fields depend on the reducer. Value tensors of `values`, `mean` and `max` may be `f32`, `f16` or `bf16`; those of `topk` and `above` are `f32`.

| Reducer | Site | Other result fields |
|---|---|---|
| `values` | `mlp_act` | `neurons` u32 [N], the selected neuron ids ascending; `values` [P, N] |
| `values` | other | `layers` [uint] of length L; `values` with the shape below |
| `mean`, `max` | `mlp_act` | `neurons` u32 [N]; `values` [N] |
| `mean`, `max` | other | `layers`; `values` with the shape below, position axes removed |
| `topk` | `mlp_act` | `neurons` u32 [P, k]; `values` f32 [P, k]. Each row is ordered by descending value, ties by ascending id. |
| `above` | `mlp_act` | `counts` u32 [P]; `neurons` u32 [n]; `values` f32 [n], with n the sum of `counts`. Rows are concatenated in position order, each ordered as in `topk`. |

| Site | Shape of `values` |
|---|---|
| `resid_pre`, `resid_post`, `mlp_in`, `mlp_out` | [L, P, hidden] |
| `attn_pattern` | [L, heads, P, K], with K every position of the sequence |
| `router_logits` | [L, P, experts] |

For sites other than `mlp_act`, `groups` picks expert ids in `router_logits`, and must be nil elsewhere.

### 5.4 `write`

`write` installs an intervention for the rest of the connection. Every later `read` and `generate` on the connection has it applied, in the order written. Its result is `{}`.

| Field | Type | Meaning |
|---|---|---|
| `site` | str or nil | One site. |
| `selector` | map or nil | Section 5.2. |
| `mode` | str | `add`, `set`, `scale` or `clear`. The design calls this argument `op`; the envelope already uses that name. |
| `value` | float, tensor, `"mean"` or nil | See below. |
| `rows` | [uint] or nil | Batch rows the intervention applies to; nil is all rows. A `read` is row 0. |

| `mode` | Effect on each selected value `x` | Allowed `value` |
|---|---|---|
| `add` | `x + value` | float, tensor |
| `set` | `value` | float, tensor, `"mean"` |
| `scale` | `x * value` | float |
| `clear` | removes every intervention of the connection | nil; `site`, `selector` and `rows` are nil too |

A float applies to every selected value. A tensor is broadcast, by NumPy rules, to the shape that `values` would have for the same site and selector (section 5.3). `"mean"` is the unit's mean activation as the engine holds it; an engine without that statistic answers `unsupported_op`.

| Design use | Request |
|---|---|
| Steering | `add` of a vector or of a neuron delta |
| Ablation | `set` 0.0, or `set` `"mean"` |
| Forced routing | `set` on `router_logits` |
| Patching | `set` of a tensor captured earlier with a `values` read |

### 5.5 `generate`

| Field | Type | Meaning |
|---|---|---|
| `prompts` | [prompt] | One batch row per entry, at least one. A prompt is as in `read`. |
| `sampling` | `{"temperature": float, "top_p": float, "top_k": uint, "max_tokens": uint}` | Temperature 0.0 is greedy. `top_p` 1.0 and `top_k` 0 turn those filters off. |
| `seed` | uint | Same engine, model, request and seed give the same tokens. |
| `interventions` | [map] | Each has exactly the five `write` fields, with `mode` `add`, `set` or `scale`. They apply to this request only, after the connection's interventions. `rows` indexes `prompts`. |
| `reads` | [map] | Each is `{"site", "selector", "reducer"}` as in `read`, evaluated at every step. |
| `logprobs` | uint | Number of most likely tokens to report per step; 0 reports none. |
| `window` | uint | Largest number of unacknowledged events, at least 1. |

There is no initial response. The request ends with a `done` event, or with an error response, which may come before any event or after some.

At each step, `positions` in a read selector is matched against the positions of that step: the whole prompt at step 0, then the one token fed back. A step with no selected position still appears in `reads`, with P = 0.

| Event | Fields after `v`, `id`, `event`, `seq` |
|---|---|
| `token` | `row` uint, `step` uint, `token` uint, `text` str, `logprob` float, `top` `{"tokens": [uint], "logprobs": [float]}` |
| `reads` | `row` uint, `step` uint, `reads`: [map], the result maps of section 5.3 in request order |
| `done` | `reasons` [str], one per row: `stop` or `length` |

`seq` starts at 0 and rises by 1 with each event of the request. `text` is the UTF-8 text completed by this token and is empty while a character is still incomplete. A client ignores event names it does not know, but acknowledges them.

### 5.6 `ack`

Backpressure. The engine sends no event whose `seq` is greater than the last acknowledged `seq` plus `window`; before the first `ack`, it sends at most `window` events.

```
{"v": 1, "id": <id of the generate>, "op": "ack", "upto": uint}
```

`upto` is the highest `seq` the client has processed, and covers all lower ones. `ack` has no response. An `ack` for a finished or unknown request, or a malformed one, is dropped, because a response with that `id` would read as the end of the `generate`.

### 5.7 `cancel`

| Field | Type | Meaning |
|---|---|---|
| `target` | uint | `id` of the `generate` to stop. |

`cancel` has its own `id` and its result is `{}`, also when the target is unknown or already finished. A running target ends with an error response with code `cancelled`. Events sent before the engine processed the cancel may still arrive. Cancel does not wait for acknowledgements.

## 6. Sites

| Site | What it is |
|---|---|
| `resid_pre` | Residual stream entering a layer |
| `resid_post` | Residual stream leaving a layer |
| `mlp_in` | Input of the MLP block |
| `mlp_act` | MLP neuron activations, after the gate for gated MLPs; addressed by neuron id |
| `mlp_out` | Output of the MLP block |
| `attn_pattern` | Attention probabilities |
| `router_logits` | MoE router logits per expert |

Engines map these names to their own hook points. An engine reports a gap by leaving the site out of `sites` in `hello`, the op out of `ops`, or the reducer out of `reducers`. A request that needs a missing one is answered with `unsupported_site` or `unsupported_op`, and the client greys the feature out.

## 7. Transports

| Transport | Used by | Framing |
|---|---|---|
| WebSocket | App to box, through the box agent's token-authenticated tunnel | One message per binary WebSocket message |
| Local socket | Sweep runner and weight mapper on the box | `u32` little-endian byte length, then the message |

The engine listens on localhost only. `limits.max_capture_bytes` bounds tensor payloads on both transports; a client that needs more splits the selector.

## 8. Handshake check

The client compares `hello`'s `descriptor` with the pack's descriptor by the comparison rule of `specs/descriptor.md`, after computing the received descriptor's hash (`specs/descriptor.md` section 5) and requiring both `descriptor_hash` and `descriptor.meta.hash` to equal it.

| Comparison | Effect |
|---|---|
| exact | No mark. |
| marked (`repo`, `revision`, `dtype`, `tokenizer`) | Live results are visibly marked as from a different repository, revision or precision. |
| blocked (topology, addressing, base model) | Live features are blocked against that pack. |

## 9. Recordings

A `.nxr` file holds engine exchanges for replay without a GPU.

| Part | Bytes |
|---|---|
| Magic | `4E 58 52 31` (`NXR1`) |
| Record, repeated to the end of the file | `u8` direction, `u32` little-endian length, that many bytes of one message |

Direction 0 is a request; 1 is a response or event. Requests appear in the order sent. Responses and events follow the request they answer, in arrival order, and may interleave with later requests; `id` says which request each belongs to. A reader rejects a wrong magic, any other direction and a truncated record. `ack` and `cancel` requests, and responses to `cancel`, are not recorded.

A recorder that wants byte-stable files writes the keys of every map in sorted order.

### Recorded engine

On a request, the recorded engine finds the next unconsumed recorded request equal to it after removing `id` from both, answers with that request's recorded responses, `id` rewritten to the live request's `id`, and marks it consumed. Consumption is per connection, so a client that reconnects replays from the start. With no match it answers `{"ok": false, "error": {"code": "not_recorded", ...}}` in the normal envelope.

Equality: maps have the same key set, in any order, with equal values; arrays are equal element by element; integers compare by value whatever their wire width; floats compare by value after widening to float64; a float never equals an integer; an absent key never equals a `nil` one.

A recorded engine drops `ack`, and answers `cancel` with `{}` without matching it.

### The top-k read of the sample recording

`read_topk.nxr` holds a `hello` exchange and then exactly this request (`id` is ignored in matching):

```json
{"v": 1, "id": 2, "op": "read", "site": "mlp_act",
 "selector": {"layers": null, "groups": null, "neurons": null, "positions": "all"},
 "reducer": {"kind": "topk", "k": 16},
 "prompt": {"text": "The cat sat on the mat."}}
```

The sample recordings are synthetic: `engine.name` is `synthetic`, and any surface that shows their values labels them as a synthetic recording. `specs/fixtures/engine/README.json` describes each file.

## 10. Versioning

`v` is the major version. A change that an older peer would misread raises it, and a receiver rejects a request with another `v` as `bad_request`.

Unknown request fields are errors. Unknown response and event fields are ignored, so an engine may add result fields within version 1.
