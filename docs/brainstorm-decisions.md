# Brainstorm decisions (with the owner, 2026-12-26)

Running record of what the owner decided while we design the end goal. The earlier `spec.md` was written by an agent alone; its v1/non-goal cuts are void and it is research input only.

## Decided

- End goal: both a research tool people use and the definitive Blood showcase; showcase comes first.
- Models: any open model is the ideal; working cap 10-20B, counted on active parameters. MoE models are in (they need their own map design).
- Capabilities: 3D map with lenses and links, steered rollouts and steered chat, live inference on your own text (with ablation), AI agent panel.
- Order: start with the basics and expand; efficiency is a hard requirement.
- Languages: Blood plus Rust where it helps.
- Platforms: native app and web.
- UI: all Blood (pkg/ui native, ui.web for the browser), no React fallback. Doop is for designing screens; its output and the owner's existing React components are references that get rewritten in Blood. Early spike on ui.web to surface toolkit gaps (known: image plane needs our own canvas for the 3D map).
- Sweeps: published data for popular models is the default; on-demand sweeps for other models are opt-in. One sweep runner serves both.
- Engine: no engine of our own. Use an existing engine (vLLM steering fork or a mistral.rs fork) with three hooks (capture, steer, ablate) behind one engine API the app calls. A Blood-native engine is off the roadmap.

- Live-feature GPU: bring your own GPU is the main path ("BYO mainly"); a hosted option is not ruled out.

- First engine: decided by a benchmark on Qwen3.5-4B (one Verda session): vLLM steering fork vs mistral.rs fork, each with capture/steer/ablate hooks, same sweep and live-chat workload; compare throughput, latency, hook effort and exact activation match. Winner goes first, the other stays a fallback behind the shared API. Research: ~/research_notes/blood-ideas/rust-engine.md.

- Sweep data, two layers from one sweep: (1) canonical dataset on Hugging Face, parquet + safetensors per model and layer with documented columns, written by the sweep runner; (2) an app pack derived from it by a small Blood tool: compact, quantized, chunked per layer, byte-range fetchable, read natively by Blood from disk and streamed from a CDN on web.

## Design section 1: components (owner: looks good on first view; Fable review requested)

1. Explorer app (Blood, native + web): 3D map renderer, neuron panel, lens search, steered chat, live activations, agent panel. Reads app packs; talks to an engine over the network for live features.
2. Engine server (on the user's GPU box): an existing engine with capture/steer/ablate hooks behind the engine API (one protocol, likely WebSocket: generate, capture, steer, ablate, logprobs). Benchmark picks the first engine.
3. Sweep runner (GPU box): drives the engine in large batches for one model, writes the canonical Hugging Face dataset. Used by us to publish popular models and by the app on demand.
4. Weight mapper (Blood): reads safetensors, computes inference-free data (neuron positions, logit lens, connections). CPU for small models; connections for big models on the GPU box. Gives any model a map without a sweep.
5. Packer (Blood): canonical dataset to compact, layer-chunked app pack.
6. Box launcher: in-app; user gives a Verda/RunPod key or their own machine; starts the engine, connects, shuts down when done.
7. Agent panel: an LLM agent using the app's own tools (read neurons, steer/ablate via the engine API, move the map); model from a user-supplied API key.

## Accepted from the Fable review (docs/review-fable-section1.md)

1. Model descriptor (revision, dtype, tokenizer hash, topology, hook sites) carried by datasets, packs and the engine handshake; mismatches are flagged.
2. Generic per-layer tables with expert ids (u32), not a dense [layer, neuron] grid; resumable per-layer shards with provenance.
3. Engine API as neutral read(site, selector, reducer) / write(site, selector, op, value, rows) / generate, plus a capability handshake; reductions happen on the box; messages separate from the WebSocket transport.
4. Box agent: auth token, jobs, idle watchdog that kills the box; engine bound to localhost and reached through a tunnel.
5. Conformance kit with tolerances against transformers (replaces "exact activation match").
6. Three-tier app pack (overview, map, detail with offset index and inverted token index), content-hashed chunks, byte-level format spec independent of Blood.
7. Canonical source of truth in Arrow IPC / safetensors; parquet is a mirror.

Blood facts behind these: pkg/parquet cannot materialise columns, lists, float32 or booleans and has no writer; pkg/arrow reads/writes Arrow IPC with lists, float32, booleans, ZSTD; no safetensors package; ui.web wasm has no imports, so fetch/WebSocket/storage need our own JS bridge; Linux external textures are stubbed, so replace_image is the only native 3D path.

## Weight mapper (decided; Fable agreed, docs/review-fable-weight-mapper.md)

- One implementation, box-side, as a box-agent job in Python/torch that also runs on CPU (a Daytona/E2B sandbox counts as a box for dev, CI and small models). Python runs only on boxes; the app stays all Blood.
- We publish weight-only maps for the 30-50 most used open models, so "pick a model, see its map" is a registry lookup plus a pack fetch.
- Layout comes from base weights and is shared by all quantized variants; logit lens and connections are computed per variant from dequantized effective weights via the engine's own loader; each variant stores a top-k overlap record against base.
- Connections need a bounded mode before the first MoE model (all-pairs at the 9M cap is ~8.6 GPU-hours; one 4.7M layer pair ~39 GB, so block by expert). MoE weight-only links are labelled "weights only"; routing-weighted links come from sweeps.
- Bounded connections (decided: combination): exact links precomputed within a layer window (e.g. up to 4 layers ahead) ship in published data; long-range links for a neuron are computed on first open when a box is connected, then cached.
- No local Blood mapper for now; a labelled layout preview for small models could come later, after the box job exists.

## Design section 2: data flow (owner approved)

A. Publishing (us, offline): registry entry (descriptor + variants) -> box agent runs the weight-mapper job (layout, logit lens, windowed links per variant) -> optional sweep runner via the engine (activation stats, steering rollouts, steer lens) into resumable per-layer shards -> canonical dataset on Hugging Face (Arrow IPC/safetensors + parquet mirror) -> Blood packer builds the three-tier app pack -> CDN -> watchdog kills the box.

B. Browsing (no GPU): app loads the registry -> overview tier (layer outlines, brightest neurons) for a map in seconds -> map tier streams per layer as you fly closer -> clicking a neuron byte-range fetches its detail chunk; search uses the token index -> disk cache natively, JS bridge fetch/cache on web.

C. Live (BYO GPU): native app or CLI starts a box, or connect by URL + token -> engine handshake returns descriptor + capabilities, checked against the pack (mismatch warning) -> text, steering, ablations and agent tool calls go as engine API messages; the box returns reduced results (top-k activations, logprobs, text) drawn on the map -> live results (long-range links, new rollouts, on-demand sweep output) go to a local overlay store, publishable later.

## Design section 3: failure handling (owner approved)

- Model mismatch: revision/dtype/tokenizer differences mark live overlays visibly; topology differences block live features against that pack.
- Box dies / connection drops: fall back to browse-only, keep the overlay, reconnect with the same token; sweeps resume from the last finished per-layer shard.
- Runaway spend: idle watchdog kills the box; configurable spend/time caps per session and per sweep (config file); separate agent budget; app always shows a running box and its cost.
- Unsupported model: capability handshake drives greyed-out features; the conformance kit marks a model as supported.
- Over the caps: rejected up front with numbers shown, unless caps are raised in config.
- Bad/partial data: content-hashed chunks verified on load and re-fetched if corrupt; the app opens with only the overview tier.
- Security: engine bound to localhost on the box, reached only through the token-authenticated tunnel; agent panel has no shell, only the app's command layer.

## Design section 4: testing (owner approved)

- Blood code: `blood test` with property tests (pack round trip byte-identical); golden-frame renderer tests (deterministic integer splat); runs on Daytona/E2B.
- Pack format: a small non-Blood reader validates packs against the byte-level spec.
- Engine API: a recorded engine replays saved responses for GPU-less app/agent tests and the public demo.
- Conformance kit (GPU): per engine and variant, captures, steering effects and logprobs vs HF transformers within tolerances; passing marks a model supported.
- Box agent: watchdog/token tests on a CPU sandbox; one real Verda lifecycle check (start, connect, idle kill) before release.
- Sweeps: smoke on real Qwen3.5-4B rows before any paid full sweep.
- Video: camera replay renders the same take twice; frames must match.

## Roadmap (owner approved; ordering only, no scope cut)

0. Foundations: pinned Blood, ui.web spike (map canvas + JS bridge), specs for pack format, model descriptor, engine API.
1. The map: Qwen3.5-4B from the bubskee catalog -> canonical Arrow -> three-tier pack; 3D map, lenses, neuron panel, search, windowed links, native + web; recorded engine. First video possible here.
2. Engine benchmark: one Verda session, vLLM fork vs mistral.rs fork with hooks; conformance kit; pick a winner.
3. Live: box agent, tunnel, native/CLI launcher; live inference with ablation, steered chat, long-range links on first open, overlay. Second video.
4. Any dense model: weight-mapper job, registry, weight-only maps for the 30-50 most used models.
5. Sweeps: sweep runner (rollouts, activation stats), publishing, on-demand sweeps, quantized variants.
6. MoE: expert-aware tables, routing stats, links blocked by expert.
7. Agent panel: LLM agent on the app's command layer with a budget.

Alongside: config file research and design; owner's web-scope decision (before milestone 3's web side); the video.

## Plan M0-M1 owner answers (2026-12-26)

Execution: subagent-driven waves (Sonnet code, one Opus review per milestone). Owner will run the two laptop commands (T7, D1) on sandbox-built binaries. Publish: Hugging Face dataset under the owner's account, CDN for packs later; sandbox serves the pack meanwhile. ui.web hooks: patch locally, draft an upstream issue for owner approval before posting. No Blood HTTP client: write our own in Blood. Licence: MIT. WebGPU renderer only if the measured CPU frame budget forces it.

## Open

- Web scope: viewer + connect-by-URL, or browser box launching via a hosted relay.
- Exact neuron-cap default (7-9M) and the config file design.
- Which models get which quantized variants (and the formats, after the engine benchmark).

(Decided: second cap is a neuron-count cap of about 7-9M neurons (exact default to pick), alongside the 10-20B active-param cap. Caps and similar limits are tweakable through a config file; config format and options to be researched and designed as a separate item. Quantization: allowed, and quantized models are first-class variants with their own published data (formats to pick); the model descriptor carries the dtype. Web scope parked by the owner to think about.)

- Design sections (architecture, components, data flow, errors, testing) to present and approve, then the roadmap.

## Inputs

- Upstream app: github.com/lyramakesmusic/neuron-explorer (MIT).
- Catalog: huggingface.co/datasets/bubskee/qwen3.5-4b-neuron-catalog (Apache-2.0).
- Research: ~/research_notes/blood-ideas/ (PICK.md, rust-engine.md), ~/research_notes/blood-ecosystem/map.md.
