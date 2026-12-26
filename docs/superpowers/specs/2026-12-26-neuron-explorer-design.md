# Neuron explorer in Blood: design

Status: owner-approved design, written up 2026-12-26 from `docs/brainstorm-decisions.md`, which stays the binding record. Nothing here is built or measured. Figures marked *est.* are estimates and name their source; unmarked figures were read from the cited source.

Supersedes `docs/spec.md`, which is kept as research input. Its v1 scope and non-goals no longer apply.

## 1. End goal

A neuron explorer for open language models, written in Blood, that is both the definitive Blood showcase and a research tool people use. The showcase comes first.

The explorer does four things for any model in its range:

1. A 3D map of every MLP neuron, with lenses (what a neuron reads and writes in token space) and links between neurons.
2. Steered rollouts and steered chat.
3. Live inference on the user's own text, with ablation.
4. An AI agent panel that drives the explorer through the app's own commands.

Work starts with the basics and expands in the order of section 11. Efficiency is a hard requirement throughout.

### Success criteria

| # | Criterion | Shown at |
|---|---|---|
| S1 | A user picks a published model and its map appears, with lenses, links and search, with no GPU and no weights on their machine. | M1 (one model), M4 (30-50 models) |
| S2 | The same Blood app runs natively and in a browser; the UI is Blood on both. | M1 |
| S3 | With a GPU box the user brings (rented or their own), the app runs live inference with ablation, steered chat and steered rollouts, and draws results on the map. | M3 |
| S4 | Every model marked supported has passed the conformance kit for its engine and variant. | M2 onward |
| S5 | Any open model within the caps gets a map without a sweep (weights only), and a sweep on request. | M4, M5 |
| S6 | Quantized variants are first-class: each has its own published data and shows how far it drifts from the base. | M5 |
| S7 | MoE models have an expert-aware map, routing statistics and expert-blocked links. | M6 |
| S8 | An agent with a user-supplied API key can read neurons, steer, ablate and move the map, within a budget. | M7 |
| S9 | No box runs unattended: an idle box kills itself, and the app always shows a running box and its cost. | M3 |
| S10 | Video takes are reproducible: replaying a camera script renders identical frames. | M1 |

## 2. Constraints

| Constraint | Rule | Source |
|---|---|---|
| Model size cap | 10-20B parameters, counted on active parameters. MoE models are in. | decisions |
| Neuron cap | About 7-9M neurons, alongside the parameter cap. The exact default is open (section 12). | decisions |
| Caps are configurable | Caps and similar limits (spend, time, agent budget) live in a config file. A request over a cap is rejected up front with the numbers shown, unless the cap is raised in config. Config format and options are a separate research item. | decisions |
| Quantization | Allowed. Quantized models are first-class variants with their own published data. The model descriptor carries the dtype. | decisions |
| GPU | Bring your own GPU is the main path for live features. A hosted option is not ruled out. | decisions |
| Data default | Published data for popular models is the default. On-demand sweeps for other models are opt-in. | decisions |
| Efficiency | Hard requirement: reductions happen on the GPU box, packs stream only what the view needs, boxes do not idle. | decisions |
| Platforms | Native app and web. | decisions |
| UI | All Blood: `pkg/ui` natively, `ui.web` in the browser. No React and no React fallback, because an all-Blood UI on both platforms is the showcase claim. An early `ui.web` spike surfaces toolkit gaps. Doop is for designing screens; Doop output and the owner's existing React components are design references, rewritten in Blood. JS exists only as the host bridge for I/O that wasm cannot import. | decisions |
| Languages | Blood, plus Rust where it helps. Python runs only on boxes (GPU boxes, and Daytona or E2B sandboxes for development, CI and small models). The app is all Blood. | decisions |
| Engine | No engine of our own. An existing engine with capture, steer and ablate hooks sits behind one engine API. A Blood-native engine is off the roadmap: Qwen3.5 alone needs Gated DeltaNet kernels, recurrent state and MoE, and `pkg/gpu` is not a compute API (`rust-engine.md`). | decisions |
| Weight mapping | One implementation, box side. No local Blood weight mapper for now: a Blood layout (PCA plus grid snap) would not match the canonical PCA-plus-UMAP layout, it gives positions with no lens, and published weight-only maps serve the "pick a model, see its map" moment better. A labelled layout preview for small models could come after the box job exists, tested against it. | decisions, `review-fable-weight-mapper.md` |

### Blood facts that shape the design

Checked by Fable on 2026-12-26 against the Blood tree (`review-fable-section1.md`):

- `pkg/parquet` cannot materialise columns, lists, float32 or booleans, and has no writer. So parquet cannot be the packer's input.
- `pkg/arrow` reads and writes Arrow IPC with lists, float32, booleans and ZSTD.
- Blood has no safetensors package. The format is an 8-byte length, a JSON header and raw little-endian tensors, so a reader is small.
- `ui.web` refuses wasm modules with imports. Fetch, WebSocket, storage and timers all need our own JS bridge.
- `ui.web`'s `render.js` does not paint the image plane, so the 3D map on web needs our own canvas.
- On Linux, external textures are stubbed in `pkg/ui`, so `replace_image` (a CPU upload) is the only native path for a 3D view.
- `pkg/http`'s WebSocket and TLS are pre-alpha and unaudited by their own README, and do not run in wasm.
- Blood is pre-1.0 with no backward compatibility, so all long-lived formats are specified at byte level, independent of Blood.

## 3. Architecture

```
Explorer app (Blood, native and web)
  panels: map renderer, neuron panel, lens search, steered chat, live activations, agent panel
  command layer: every action; used by the UI, replay and test scripts, and the agent
  platform layer: native provider, or web provider (one generic JS bridge)
      blob source (byte ranges) | engine link | store and cache | secrets | LLM HTTP
  overlay store (local)
        |                                   |
        | registry, packs (HTTP ranges)     | engine API over token-authenticated tunnel
        v                                   v
CDN / Hugging Face                   GPU box (the user's, or ours for publishing)
  registry, canonical datasets,        box agent: token, jobs, idle watchdog
  app packs                            engine (third party, hooked), bound to localhost
        ^                              jobs: weight mapper, sweep runner, packer
        |                                   |
        +----------- publish ---------------+
```

### Components

| Component | Language | Runs on | Does | Reads | Writes |
|---|---|---|---|---|---|
| 1. Explorer app | Blood | user's machine, browser | 3D map, neuron panel, lens search, steered chat, live activations, agent panel | registry, app packs, overlay store, engine API results | overlay store |
| 2. Engine | existing engine (vLLM steering fork or mistral.rs fork; benchmark picks) | GPU box, localhost only | capture, steer and ablate hooks behind the engine API | model weights | engine API responses |
| 3. Sweep runner | Python, box side | GPU box | drives the engine in large batches for one model: activation stats, steering rollouts, steer lens. Serves both our publishing and on-demand sweeps. | engine API (in process or local socket) | canonical dataset shards on the box |
| 4. Weight mapper | Python with torch, box side; runs on CPU as well as GPU | GPU box or CPU sandbox | inference-free data: layout, logit lens, windowed links, per-variant agreement record | safetensors weights via the engine's own loader | canonical dataset shards |
| 5. Packer | Blood CLI | box or sandbox (never a wasm tab: datasets are multi-GB) | canonical dataset to compact, quantized, three-tier app pack | canonical Arrow IPC / safetensors | app pack |
| 6. Box launcher | Blood in the native app; a CLI | user's machine | takes a Verda or RunPod key, or the user's own machine; starts the box, connects, shuts down when done; shows the running box and its cost | provider API | box session (URL, token) |
| 7. Agent panel | Blood | in the app | an LLM agent whose tools are the app's commands; model from a user-supplied API key | command results | commands |
| Box agent | box side (Python; Rust where it helps) | GPU box | owns the engine API endpoint, per-session bearer token, job queue (mapper, sweep, pack), dataset writing, idle watchdog that kills the box | requests over the tunnel | job outputs, shutdown |
| Registry | data (one index file) | CDN / Hugging Face | index of model descriptors and their variants, with links to datasets and packs | | |
| Model descriptor | data (one small versioned file per model) | repo, copied into every dataset, pack and engine handshake | identity and topology of a model and variant (section 4.1) | | |
| Platform layer | Blood effects; web provider is one generic JS message bridge | in the app | byte-range blob source, engine link, store and cache (size cap, eviction), secrets, LLM HTTP | | |
| Command layer | Blood | in the app | every app action is one typed command with a result. UI, replay and test scripts, and the agent all send commands; the agent's tool list is generated from it. | | |
| Conformance kit | Python, box side | GPU box | checks an engine and variant against Hugging Face transformers within tolerances; passing marks a model supported | reference captures | conformance record (in provenance and registry) |
| Recorded engine | Blood (an engine-link provider) | in the app, tests, public demo | replays saved engine API request and response pairs | recordings | |
| Overlay store | Blood | user's machine (disk natively, browser storage on web) | holds live results under the canonical schema, merged over the pack when drawn; publishable later | live results | overlay rows |

The renderer is a Blood CPU splat shown through `replace_image` natively (the only native Linux path, above) and through our own canvas on web. The earlier spec's splat design and frame budget (section 4 of `spec.md`: 16.5 ms per frame at 1280 x 720 on the i7-1165G7 laptop, *est.*, `replace_image` upload untested) is the starting point. MoE models need their own map design (M6).

## 4. Long-lived contracts

Three contracts outlive every component: the model descriptor, the engine API and the data formats. Milestone 0 writes each as a standalone spec at byte level (encoding, field types, versioning). This section fixes what those specs must contain.

### 4.1 Model descriptor

One small versioned file per model and variant. Datasets, packs and the engine handshake each carry a copy or its hash.

| Field group | Fields |
|---|---|
| Identity | repo id, revision hash, base model key (layout is keyed to it), variant id |
| Precision | dtype or quantization format of the weights the engine multiplies with |
| Tokenizer | tokenizer hash, vocabulary size |
| Topology | layer count, hidden size, per layer: component kinds, MLP width, expert count and expert width (MoE), activation function |
| Neuron addressing | address = (model, component kind, layer, group, index), where group is the expert id and 0 for dense models; a dense u32 neuron id per model with the mapping from addresses. No i16 indices or bit-packed ids anywhere (upstream uses int16 and the earlier spec 19-bit ids). |
| Hook sites | the neutral site names (section 4.2) this model exposes |
| Meta | licence, descriptor schema version, descriptor hash |

Comparison rule, applied whenever two descriptors meet (pack vs engine, overlay vs pack):

| Difference | Effect |
|---|---|
| none | exact match |
| revision, dtype or tokenizer | live overlays are visibly marked as from a different revision or precision |
| topology | live features are blocked against that pack |

Layout is keyed to the base model so that a neuron sits at the same place in every variant. Logit lens and links are keyed to the variant.

### 4.2 Engine API

Two engine-neutral operations plus generation, and a handshake. Message definitions are separate from the transport.

| Operation | Arguments | Notes |
|---|---|---|
| `hello` | | Returns the engine's descriptor, supported sites, ops and reducers, and limits (max batch, max capture bytes). The app checks the descriptor against the pack (4.1) and greys out what the engine cannot do. |
| `read` | site, selector, reducer | Selector picks layers, groups, neurons and token positions. Reducer is `values`, `topk(k)`, `above(t)`, `mean` or `max`. Reductions run on the box: all neurons of Qwen3.5-4B are about 590 KB per token at 16 bits (`rust-engine.md`). |
| `write` | site, selector, op, value, rows | Op is `add`, `set` or `scale`. `rows` applies an intervention to chosen batch rows, so a three-column steered chat is one batch. Steering is `add` of a vector or neuron delta; ablation is `set 0` or `set mean`; forced routing is `set` on `router_logits`; patching is `set` from a stored capture. |
| `generate` | prompts, sampling, seed, per-row interventions, reads | Streaming, logprobs and top-k per step, request ids, cancel, backpressure. |

Initial site vocabulary (from the Fable review): `resid_pre`, `resid_post`, `mlp_in`, `mlp_act`, `mlp_out`, `attn_pattern`, `router_logits`. Engines map these to their own hook points; an engine that lacks a site reports it in `hello`. Known gaps: the vLLM fork has no capture site for the gated activation and allowlists neuron clamps to Qwen3 only; mistral.rs has no hooks (`rust-engine.md`).

Transport:

- App to box: WebSocket with binary frames, through the box agent's token-authenticated tunnel.
- Sweep runner and weight mapper: the same operations in process or over a local socket on the box, writing results to disk there, never through the app's socket.
- Encoding: one of Blood's `msgpack`, `cbor` or `proto` that Python and Rust also read, with raw little-endian tensor payloads. The pick is part of the M0 engine API spec.

### 4.3 Canonical dataset

One per model and variant, on Hugging Face, written by the weight mapper and sweep runner. It is the source of truth and the packer's input.

Formats: tables in Arrow IPC, dense numeric arrays in safetensors. A parquet mirror is written in the same pass for the Hugging Face viewer and DuckDB users; Blood never reads it.

Tables are narrow and generic, so a new lens or model family adds rows, not columns. Every table keys neurons by the u32 neuron id and carries expert ids as u32.

| Table | Rows | Producer |
|---|---|---|
| `neurons` | static per-neuron data from weights: address, layout position or cell | weight mapper |
| `lenses` | one row per lens kind (logit lens, steer lens, and any fitted lens) with its metadata | mapper, sweep runner |
| `lens` | lens id, neuron, pole, rank, token id, score | mapper (logit lens), sweep runner (steer lens) |
| `links` | source, target, sign, weight, kind (`weights only` or routing-weighted) | mapper (windowed exact links), app on demand (long-range, via overlay), sweep runner (routing-weighted, MoE) |
| `stats` | activation statistics; for MoE also routing frequency | sweep runner |
| `rollouts` | neuron, prompt id, dose, seed, token ids, logprobs | sweep runner |
| `contexts` | top activating contexts per neuron | sweep runner |
| `agreement` | per variant against base: top-k overlap for lens and links | mapper |

Sharding and provenance:

- Shards are per layer (per expert block for MoE), with a manifest that lists finished shards. A sweep resumes from the last finished shard; the app can show a half-swept model.
- Every shard records: schema version, descriptor hash, engine name and commit, dtype, sweep design, prompt-set hash, seeds, conformance result.

Links: exact links within a layer window (the decisions give "up to 4 layers ahead" as the example; the window is a parameter) are precomputed and ship in published data. Long-range links for a neuron are computed on first open when a box is connected, then cached in the overlay store. All-pairs links do not fit the cap: at 9M neurons the matmuls alone are about 8.6 h on a 4090, and one layer-pair matrix at 4.7M neurons (98,304 squared) is about 39 GB as f32 (*est.*, `review-fable-weight-mapper.md`), so MoE links are blocked by expert. MoE weight-only links are labelled `weights only`; routing-weighted links come from sweeps.

Variants: layout from base weights, shared by all variants. Logit lens and links per variant, from dequantized effective weights loaded through the engine's own loader, so no dequantizer is ours.

Size reference: the catalog's full table is 274 MB for 589,824 poles, about 460 bytes a pole; the same table at 4.7M neurons is about 4.4 GB (*est.*, `review-fable-section1.md`).

### 4.4 App pack

Derived from the canonical dataset by the Blood packer: compact, quantized, chunked, byte-range fetchable. Read natively from disk and streamed from a CDN on web.

| Tier | Loaded | Contents |
|---|---|---|
| Overview | eagerly, a few MB | descriptor, per-layer and per-expert aggregates, layer outlines, brightest neurons, coarse level of detail for the map |
| Map | lazily per layer or expert block, as the camera nears | positions or layout cells, per-neuron summary values, top lens tokens, windowed links |
| Detail | lazily per neuron block of 64-256 KB through an offset index | rollouts, contexts, full link lists; plus an inverted index from token to neuron list for search |

The byte-level spec (written in M0) must define:

- A manifest with format version, minimum reader version, descriptor hash, and a chunk list (tier, key, byte offset, length, content hash).
- Chunks addressed by content hash, so caches are keyed by hash and old chunks survive a re-pack. Every chunk is verified on load.
- Little-endian, explicitly typed arrays; no Blood struct layouts; token strings as offsets plus UTF-8 bytes.
- Enough detail that a small non-Blood reader can validate any pack.

Cache: a directory natively; browser storage through the JS bridge on web, with a size cap and eviction. Data copied into wasm memory is freed (wasm32 tops out at 4 GB).

### 4.5 Overlay store

Local to the user. Holds rows produced live (long-range links, new rollouts, on-demand sweep output) under the canonical schema, keyed by descriptor hash and request. The app merges overlay rows over the pack when drawing. Rows made against a mismatched engine carry the mismatch mark from 4.1. Overlay rows can be published later.

## 5. Data flow

### A. Publishing (us, offline)

1. Registry entry: descriptor plus variants.
2. The box agent runs the weight-mapper job: layout, logit lens, windowed links, per variant.
3. Optionally, the sweep runner drives the engine: activation stats, steering rollouts, steer lens, into resumable per-layer shards.
4. Canonical dataset to Hugging Face (Arrow IPC and safetensors, plus the parquet mirror).
5. The Blood packer builds the three-tier app pack and it goes to the CDN.
6. The watchdog kills the box.

We publish weight-only maps for the 30-50 most used open models, so "pick a model, see its map" is a registry lookup plus a pack fetch. A weight-only map costs seconds to minutes of GPU per model under 1.5M neurons, a few GPU-hours for 30-50 models (*est.*, `review-fable-weight-mapper.md`).

### B. Browsing (no GPU)

1. The app loads the registry.
2. The overview tier gives a map in seconds.
3. Map-tier chunks stream per layer as the camera flies closer.
4. Clicking a neuron byte-range fetches its detail chunk. Search uses the token index.
5. Chunks are cached on disk natively, through JS bridge fetch and cache on web.

### C. Live (BYO GPU)

1. The native app or CLI starts a box, or the user connects by URL and token.
2. The engine handshake returns descriptor and capabilities, checked against the pack; a mismatch shows a warning (4.1).
3. Text, steering, ablations and agent tool calls go as engine API messages. The box returns reduced results (top-k activations, logprobs, text), drawn on the map.
4. Live results (long-range links, new rollouts, on-demand sweep output) go to the overlay store, publishable later.

## 6. Failure handling

| Failure | Behaviour |
|---|---|
| Model mismatch | Revision, dtype or tokenizer differences mark live overlays visibly. Topology differences block live features against that pack. |
| Box dies or connection drops | Fall back to browse-only, keep the overlay, reconnect with the same token. Sweeps resume from the last finished per-layer shard. |
| Runaway spend | Idle watchdog on the box kills it. Configurable spend and time caps per session and per sweep (config file). Separate agent budget. The app always shows a running box and its cost. |
| Unsupported model | The capability handshake greys out features. Only the conformance kit marks a model supported. |
| Over the caps | Rejected up front with the numbers shown, unless caps are raised in config. |
| Bad or partial data | Content-hashed chunks are verified on load and re-fetched if corrupt. The app can open with only the overview tier. |

## 7. Security

- The engine binds to localhost on the box. It is reached only through the box agent's token-authenticated tunnel; no engine port is exposed.
- Each session has its own bearer token, held by the box agent.
- The watchdog runs on the box, so shutdown does not depend on the app being alive.
- The agent panel has no shell and no file tools, only the app's command layer, with its own budget.
- Cloud provider keys and LLM API keys go through the platform layer's secrets effect.

## 8. Testing

| Area | Test | Runs on |
|---|---|---|
| Blood code | `blood test` with property tests, including pack write then read is byte-identical; golden-frame renderer tests on a deterministic integer splat | Daytona / E2B |
| Pack format | a small non-Blood reader validates packs against the byte-level spec | CPU sandbox |
| Engine API | the recorded engine replays saved responses for GPU-less app and agent tests and the public demo | CPU sandbox |
| Conformance kit | per engine and variant: captures, steering effects and logprobs against HF transformers within tolerances (metrics: activation cosine, max relative error, top-k neuron overlap, next-token KL, steering effect). Passing marks a model supported. Threshold values are set in M2. | GPU box |
| Box agent | watchdog and token tests on a CPU sandbox; one real Verda lifecycle check (start, connect, idle kill) before release | CPU sandbox, Verda |
| Weight mapper | runs on CPU for tiny test models, so CI covers it with no GPU | CPU sandbox |
| Sweeps | smoke on real Qwen3.5-4B rows before any paid full sweep | GPU box |
| Video | camera replay renders the same take twice; frames must match | CPU sandbox |

## 9. Reference figures

| Figure | Value | Source |
|---|---|---|
| Qwen3.5-4B neurons | 294,912 (32 x 9,216; d 2,560) | model config, `rust-engine.md` |
| Weight-only links, 4B | 430 TFLOP, about 20 s matmul on a 4090; upstream reports about 5 min end to end | *est.* and upstream docstring, `review-fable-weight-mapper.md` |
| Weight-only links at 9M neurons | about 650,000 TFLOP, 8.6 h on a 4090 | *est.*, same |
| Full rollout sweep, 4B | about 190M tokens, about 14 h at 3.8k tok/s (the rate is unverified) | *est.*, `review-fable-section1.md` |
| Steering overhead, vLLM fork | +2.7% end to end at 16 distinct configs; dense capture taps +11 to +14% on decode | fork docs, `rust-engine.md` |
| mistral.rs vs vLLM, MoE prefill | about 9.5x slower (v0.8.2 table, H100, BF16) | `rust-engine.md` |
| Native frame budget | 16.5 ms at 1280 x 720 on the laptop's i7-1165G7 | *est.*, `spec.md` section 4 |

## 10. Agent panel

The agent is a client of the command layer, not a component with its own tools. Its tool list is generated from the commands (select neuron, move camera, set lens, steer, ablate, read activations, run rollouts). The LLM client sits behind the platform layer; the user supplies the provider and key. It has a separate budget, and no shell or file tools.

## 11. Roadmap

Ordering only. Every milestone moves toward the full end goal in section 1; none removes anything from it.

| # | Milestone | Work | Exit: what can be demonstrated | Depends on |
|---|---|---|---|---|
| 0 | Foundations | Pin the Blood compiler; `ui.web` spike (map canvas plus JS bridge); byte-level specs for the pack format, model descriptor and engine API. | A `ui.web` page draws a point canvas and fetches a byte range through the bridge. The three specs are written and reviewed. | none |
| 1 | The map | Qwen3.5-4B from the bubskee catalog to canonical Arrow to three-tier pack; 3D map, lenses, neuron panel, search, windowed links, native and web; recorded engine. | Fly through all 294,912 neurons natively and in a browser, hover lens tokens, open a neuron, search a token, see its links. A replayed take renders identical frames. First video possible. | M0 |
| 2 | Engine benchmark | One Verda session on Qwen3.5-4B: vLLM steering fork vs mistral.rs fork, each with capture, steer and ablate hooks, same sweep and live-chat workload. Compare throughput, latency, hook effort, and conformance-kit results (replacing "exact activation match"). | A written comparison and a winner. The winner goes first; the other stays a fallback behind the same API. Conformance thresholds set. | M0 (engine API spec) |
| 3 | Live | Box agent, tunnel, native and CLI launcher; live inference with ablation, steered chat, long-range links on first open, overlay store. | From the native app: start a box, connect, type text and watch activations on the map, ablate, run a steered chat, open long-range links; close the app and see the watchdog kill the box. Second video. | M1, M2; web scope decision before the web side |
| 4 | Any dense model | Weight-mapper job, registry, weight-only maps for the 30-50 most used open models. | Pick any of those models in the app and its map appears from a registry lookup and a pack fetch. A model outside the registry gets a map from a mapper job on a box. | M3 (box agent) |
| 5 | Sweeps | Sweep runner (rollouts, activation stats, steer lens), publishing, on-demand sweeps, quantized variants. | A published sweep for Qwen3.5-4B with rollouts in the panel; an on-demand sweep from the app that resumes after a killed box; a quantized variant with its agreement record shown. | M2 (engine, quantization formats), M3, M4 |
| 6 | MoE | Expert-aware tables, routing stats, links blocked by expert, MoE map design. | An MoE model within the caps browsable by expert, with routing frequency and links labelled `weights only` or routing-weighted. | M4 (bounded links), M5 (routing stats) |
| 7 | Agent panel | LLM agent on the command layer, with a budget. | An agent with the user's key reads neurons, steers, ablates and moves the map, and stops at its budget. | M1 (command layer), M3 (engine commands) |

Notes on the plan:

- The catalog's parquet has list columns Blood cannot read, so the M1 import into canonical Arrow is a Python step in a sandbox.
- The catalog is per-pole lens and support data. The map also needs a layout, steer lens and links, which M1 takes from upstream neuron-explorer's caches (`layout_writes.npz`, `steer_index.npz`, `connections.npz`; MIT; listed in `spec.md` section 3), with links restricted to the link window. From M4 the weight-mapper job produces layout, logit lens and links; from M5 the sweep runner produces the steer lens.
- The command layer exists from M1, because the UI and the replay script for video takes both send commands. M7 puts the agent on top of it.

Alongside the milestones: config file research and design; the owner's web-scope decision (needed before M3's web side); the video.

## 12. Open questions

Owner decisions still pending:

| Question | Options | Needed by |
|---|---|---|
| Web scope | (a) web is a viewer plus connect-by-URL for live features, box launching native and CLI only; (b) the browser also launches boxes, through a hosted relay | M3 web side |
| Neuron-cap default | a value within 7-9M | config design |
| Config file | format and option set (separate research item). Options already known to need a home: parameter cap, neuron cap, spend and time caps per session and per sweep, agent budget, watchdog idle timeout, link window, cache size cap | M3 |
| Quantization formats per engine | picked after the M2 benchmark | M5 |
| Variants per model | which models get which quantized variants | M5 |

Raised by the Fable reviews and not yet decided:

| Question | Notes |
|---|---|
| Benchmark staging and no-fork options | Fable suggested a stage 0 with stock engines (including one MoE model and a 24 GB quantized setting) and no-fork plugins (vLLM-Hook, vllm-lens, nnsight) before writing hooks, plus "cost to carry" as a criterion. |
| First MoE target | Its size sets the budgets for M6. |
| Native OS list | Linux is the development platform. macOS needs CI on GitHub Actions; Windows is experimental in `pkg/ui`. |
| Pre-alpha policy | Vendoring `pkg/ui` and `ui.web` for local patches, beyond pinning the compiler (decided in M0). |
| Renderer boundary and point budget | Level of detail is in the pack. Still open: a renderer boundary (visible chunks, camera and style in; frame and pick out), a point budget per platform, and drawing only when something changes. Fable estimates projection alone at about 50 ms per frame at 4.7M points (*est.*). |
| WebGPU on web | If the CPU splat misses the web frame budget, is a WebGPU point renderer (WGSL plus bridge JS) acceptable under "UI all Blood"? |
| Pack hosting | Hugging Face may serve byte ranges to browsers with CORS, which would let packs live beside the canonical data with no separate CDN. Unverified. |
| Registry hosting and trust | Whether users may publish data other people's apps discover, and if so a trust mark (ours, conformance-passed, unverified). |
| Publish destination for live results | Overlay rows and on-demand sweep output: kept locally, or pushed to the user's own Hugging Face repo with their token. |
| What an on-demand sweep covers | A full rollout sweep of a 1.3M-neuron model is weeks (*est.*); Fable proposed defining a sweep as (model, neuron set, design, seed), so one neuron can be swept on click. |
| Overlay user state | Whether the overlay store also holds neuron names, notes, saved steering settings, chat history and agent transcripts. |
| Fitted lenses | S, R and J++ lenses need fitted artifacts per model; Qwen3.5-4B extras, or a lens-fitting job. |
| Attention heads | Upstream draws them and its agent reads attention. Whether the map shows them; `attn_pattern` is already a site name. |
| Secrets over Blood TLS | Native API keys would travel over TLS that Blood calls unaudited; accept and state it, or route secret-bearing calls through a small Rust library. |
| Tunnel kind | SSH port forward for native; a tunnel service with a real `wss://` hostname if the web connects directly. Depends on web scope. |
| Box image | A prebuilt image with the model on a cached volume, so starts do not pay for image pulls and 10-40 GB weight downloads. |
| Agent confirmations and MCP | A confirm before commands that start a box or sweep; exposing the command layer as an MCP server on native. |
| Hosted demo | A small shared engine for the public page, or recorded sessions only. |
| Licence | Licence for this repository. |

## 13. References

- `docs/brainstorm-decisions.md`: the owner's decisions (binding).
- `docs/review-fable-section1.md`: component review, Blood facts, accepted fixes 1-7.
- `docs/review-fable-weight-mapper.md`: weight mapper decision, compute estimates.
- `docs/spec.md`: earlier agent-written spec, research input (data sources, splat renderer, frame budget).
- `~/research_notes/blood-ideas/rust-engine.md`: engine survey, Qwen3.5-4B facts, vLLM fork gaps.
- `~/research_notes/blood-ideas/PICK.md`: why the explorer was picked as the Blood showcase.
- Upstream app: github.com/lyramakesmusic/neuron-explorer (MIT).
- Catalog: huggingface.co/datasets/bubskee/qwen3.5-4b-neuron-catalog (Apache-2.0).
