# Review of design section 1 (components)

Reviewer: Fable, 2026-12-26. Input: `brainstorm-decisions.md`, `spec.md` (facts only), `rust-engine.md`, `capabilities.md`, `PICK.md`, the upstream repo, and the Blood tree (local clone at 2d107f1 from 12-22, plus live `render.js` at HEAD).

Section 1 lists seven boxes but leaves out the three things that outlive every box: the model identity that ties data to an engine, the shape of the engine API, and the pack format. Most findings below are about those. They are ranked by what a late fix would cost.

Labels: **[checked]** means I read it in the source today. **[memory]** means a number from my own knowledge that needs a lookup before anyone relies on it. **[estimate]** is arithmetic from the numbers shown.

## Facts checked for this review

- `pkg/parquet` has no row or column materialization API, no `REPEATED` columns, no `BOOLEAN`, `FLOAT` or `FIXED_LEN_BYTE_ARRAY`, and no writer. **[checked]** `pkg/parquet/README.md`
- `pkg/arrow` reads and writes Arrow IPC (stream and Feather v2) with `List`, `FixedSizeList`, `Dictionary`, `Float32`, `Boolean` and ZSTD bodies. **[checked]** `pkg/arrow/README.md`
- Blood has no safetensors package. The format is an 8-byte length, a JSON header and raw little-endian tensors, so a reader is small. **[checked]** (package list)
- `ui.web` refuses any wasm module with imports (`window.js:42`), and its exports are only `open_surface`, `step_surface`, `edit_surface`, `close_surface`, `blood_alloc`, `blood_free`. So fetch, WebSocket, storage and timers all have to cross our own JS glue. **[checked]**
- `render.js` at HEAD still does not paint the image plane. **[checked]**
- On Linux, `blood_ui_set_external_texture` is a stub (`shell_linux.c`); it works on macOS and Windows only. So on Linux a 3D view can reach a `pkg/ui` window only through `replace_image`, a CPU upload. **[checked]**
- `pkg/http` has a native WebSocket client with `wss://` over Blood's own TLS 1.3, which the README calls "early pre-alpha and unaudited. Do not use them in production." `ClientFetch` is single-hop (no redirect following), buffers the whole body, and dials IPv4 only. It needs `std.sys.Net`, so none of it runs in wasm. **[checked]**
- Upstream's server exposes about 50 routes and its agent about 15 model tools (steer, activations, attention, attn_drive, logprobs, compare, fires, cone, ui). The live side is much wider than capture, steer and ablate. **[checked]** `explorer/server.py`, `agent_mcp.py`
- Upstream's `connections.npz` stores neuron indices as int16, and the earlier spec packs link targets into 19 bits. **[checked]**

## Findings, most expensive to fix later first

### 1. No model identity or registry, so nothing ties a pack to an engine

**Problem.** No component owns "what is this model". The app, the dataset, the pack, the engine and the sweep runner each need the same facts: repo and revision hash, weight dtype or quantization, tokenizer hash, layer count, MLP shape, expert layout, the names of the hook sites, the activation function, the licence.

**Why it matters.** The owner's main path is BYO GPU with published data. A user with a 24 GB card running a 14B model will run it quantized; the published sweep came from BF16. The map then shows one model's neurons and the live panel steers another's. `rust-engine.md` already flags this ("an interpretability tool should say which it shows"). Without an identity check the tool gives wrong science with no warning, and every dataset already published lacks the field needed to detect it.

**Suggestion.** Add a component: the **model descriptor**, one small versioned file per model (JSON or TOML), kept in the repo and copied into every dataset and pack. It carries the identity fields above plus a topology section (finding 2). The engine reports its own descriptor in the handshake. The app compares the two and shows a visible state: exact match, same weights at a different precision, or different model. A registry is then only an index of descriptors with links to their datasets and packs. Hosting that index as one file in a Hugging Face dataset repo is enough.

### 2. The neuron address and the canonical schema assume a dense `[layer, neuron]` grid

**Problem.** Every array in upstream, the catalog and the earlier spec is `[32, 9216, ...]`. "MoE needs its own map design" is noted in the decisions as a rendering matter. It is first a data-model matter: an MoE neuron lives at (layer, expert, index), fires only when its expert is routed, and the router is itself something to capture and steer.

**Why it matters.** The canonical dataset is the longest-lived contract here. Once sweeps are published and other people read them, changing the key is a migration for everyone. Sizes also change by an order of magnitude, because neuron count follows total parameters, not active ones:

| Model | Neurons | Source |
|---|---|---|
| Qwen3.5-4B | 294,912 | **[checked]** |
| Qwen3-14B (40 x 17,408) | about 0.70 M | **[memory]** |
| Gemma 3 27B (62 x 21,504) | about 1.33 M | **[memory]** |
| GPT-OSS-20B (24 layers x 32 experts x 2,880) | about 2.2 M | **[memory]** |
| Qwen3-30B-A3B (48 x 128 experts x 768) | about 4.7 M | **[memory]** |

The catalog's full table is 274 MB for 589,824 poles, about 460 bytes a pole. The same table for 4.7 M neurons is about 4.4 GB **[estimate]**.

**Suggestion.**
- Define the neuron address now as (model, component kind, layer, group, index), where group is the expert id and is 0 for dense models. Give every neuron a dense u32 id per model, with the mapping in the descriptor. No i16 and no 19-bit packing anywhere.
- Make the canonical tables narrow and generic so new lenses and new model families add rows, not columns: `neurons` (static, from weights), `stats` (activation statistics; for MoE also routing frequency), `lens` (lens id, neuron, pole, rank, token id, score), `links` (source, target, sign, weight), `rollouts` (neuron, prompt id, dose, seed, token ids, logprobs), `contexts`. A lens is a row in a `lenses` metadata table, so the steer lens, logit lens, S, R and J++ lenses share one shape. Only the logit lens (weights) and the steer lens (sweep) exist for an arbitrary model; the others need fitted artifacts, and the schema should not pretend otherwise.
- Record provenance in every shard: schema version, descriptor hash, engine name and commit, dtype, sweep design, prompt-set hash, seeds, and the conformance result (finding 5).
- Shard per layer, with a manifest that lists finished shards, so a sweep can stop on a spot box and resume, and the app can show a model that is half swept.

### 3. The engine API is specified as three hooks, which is too narrow and at the wrong level

**Problem.** "Capture, steer, ablate" plus "generate, logprobs" describes a patch set, not a contract. Three gaps:

1. Raw capture cannot cross the wire. All neurons of the 4B model is about 590 KB per token (`rust-engine.md`). Every useful query is a reduction done on the GPU: top-k neurons at a position, values for a chosen set, "which neurons fire above t on this text", per-domain aggregates.
2. The vLLM fork's site list (`pre_attn`, `post_attn`, `post_block`, `mlp_in`, `mlp_out`) has no site for the gated activation on Qwen3.5 and its neuron clamps are allowlisted to Qwen3 only. mistral.rs has no hooks at all. llama.cpp steers per context, not per row. If the API names follow the first engine, the second engine cannot implement it.
3. Nothing covers attention patterns, router logits and forced routing for MoE, activation patching, or per-row interventions in one batch (the three-column chat is one batch with three different doses).

**Why it matters.** The API is the second long-lived contract. The app, the agent tools, the sweep runner and both engines sit on it. Widening it later means changing all five.

**Suggestion.** Define two general operations plus generation, in engine-neutral terms:

- **read**(site, selector, reducer): site is a neutral name (`resid_pre`, `resid_post`, `mlp_in`, `mlp_act`, `mlp_out`, `attn_pattern`, `router_logits`); selector picks layers, groups, neurons and token positions; reducer is `values`, `topk(k)`, `above(t)`, `mean` or `max`. Reductions run on the box.
- **write**(site, selector, op, value, rows): op is `add`, `set` or `scale`. Steering is `add` of a vector or a neuron delta. Ablation is `set 0` or `set mean`. Forced routing is `set` on `router_logits`. Patching is `set` from a stored capture.
- **generate**(prompts, sampling, seed, interventions per row, reads) with streaming, logprobs and top-k per step, request ids, cancel and backpressure.

Add a `hello` that returns the descriptor, the supported sites, ops and reducers, and limits (max batch, max capture bytes). The app greys out what the engine cannot do. That is how "the other engine stays a fallback" works in practice, and how llama.cpp could join later with a smaller capability set.

Keep the message definitions separate from the transport. WebSocket with binary frames suits the app. The sweep runner should call the same operations in process or over a local socket and write results to disk on the box, never through the app's socket. Blood has `msgpack`, `cbor` and `proto` packages **[checked]**; pick one that Python and Rust also read, with raw little-endian tensor payloads.

### 4. The web build cannot do what components 1, 6 and 7 say, and no platform layer is listed

**Problem.** Section 1 gives the web app the same duties as the native app: talk to an engine, launch boxes, run an agent with a user key. In a browser:

- `ui.web` allows zero wasm imports, so all I/O goes through our glue as exported calls and polled buffers. That bridge (range fetch, WebSocket, persistent storage, secrets, LLM streaming) is a component in its own right and is not on the list.
- A page served over https cannot open `ws://` to a rented box. It needs `wss://` with a certificate the browser trusts, which means a hostname. A raw IP on Verda or RunPod will not do. `ws://localhost` is allowed from a secure page in Chrome; Chrome's local-network permission prompt and Safari's behaviour need a check. **[memory]**
- The Verda and RunPod APIs almost certainly send no CORS headers, so the launcher cannot run from a browser at all. Not checked; check before designing around it.
- A cloud key that can create machines, stored in `localStorage` on a public origin, is a spending risk the owner's "never billing credits" rule should not accept.
- LLM provider APIs differ on browser access; some block it, some need an opt-in header.

**Why it matters.** "Native + web" with "UI all Blood" is the showcase claim. If the web build turns out to be the map viewer only, that should be a decision made now. Finding it at the web milestone would mean reworking the transport, the launcher and the agent together.

**Suggestion.**
- Add a **platform layer** component: a set of Blood effects (`BlobSource` with byte ranges, `EngineLink`, `Store`, `Secrets`, `LlmHttp`) with a native provider and a web provider. The web provider is one generic message bridge in JS, not one glue function per feature. It also shows Blood's effect system in the app that is meant to showcase the language. State the rule that makes "no React" precise: JS is allowed only as the host bridge and holds no UI and no app logic.
- Make the web tiers explicit: (a) map, lenses, links and published rollouts from packs, for everyone; (b) live features when the user pastes an engine URL and token; (c) box launching is native, plus a small CLI that prints a connect link the web app accepts.
- Have the box bootstrap start a tunnel that gives a real `wss://` hostname (finding 6).

### 5. No conformance kit, and "exact activation match" is not achievable

**Problem.** The benchmark criterion says exact match. Two engines with different kernels, fused MLP paths (mistral.rs has four) and BF16 will not match bit for bit, and neither will match Hugging Face transformers exactly. Upstream already ships `sweep/check_equivalence.py` (HF vs vLLM), which shows the question is one of tolerance.

**Why it matters.** "Any open model" and "the other engine stays a fallback" both rest on the claim that data from engine A describes the model that engine B is running. Without a test, each new model family and each engine upgrade is unverified, and the published data loses its meaning with no visible sign.

**Suggestion.** Add a **conformance kit** as a named component: fixed prompts, reference activations and logits from transformers, and stated thresholds (activation cosine, maximum relative error, top-k neuron overlap, next-token KL, steering effect within tolerance). An engine adapter passes it per model before it may write a dataset or serve live features without a warning. Adding a model becomes: write a descriptor, pass conformance. Replace "exact activation match" in the benchmark with these metrics.

### 6. A remote engine on the open internet has no security design, and shutdown depends on the app

**Problem.** Component 2 is a server on a rented box. Component 6 says it "shuts down when done". Nothing mentions authentication, encryption, who may connect, or what happens if the app crashes, the tab closes or the laptop sleeps.

**Why it matters.** An open engine port is free GPU for anyone who scans it, and `write` operations on a model server are a remote control. A box nobody shuts down burns credit until someone notices. On native, `wss://` would run over Blood's TLS, which its own README says not to use in production, and that link carries the session token.

**Suggestion.**
- Split component 2 into the **engine** (third party, patched) and a **box agent** (ours). The box agent owns the engine API endpoint, a per-session bearer token, the job queue, dataset writing, and a watchdog. The engine binds to localhost only.
- The watchdog runs on the box: no authenticated request for N minutes and no running job means the box deletes itself through the provider API, or at least stops the engine and powers off. App-side shutdown is a convenience on top.
- Do not expose a port. The bootstrap starts a tunnel that provides TLS and a hostname. For native, an SSH port forward run through the system `ssh` is the simplest (Blood has no SSH package); for web, a tunnel service that issues a `wss://` URL. This removes Blood's TLS from the engine link.
- The launcher shows expected cost and wall time before it creates anything, and the box image is prebuilt with the model on a cached volume. An image pull plus a 10 to 40 GB weight download on every start is minutes of paid idle time.

### 7. The pack format has one chunking level, which fails for per-neuron detail and for big models

**Problem.** "Chunked per layer, byte-range fetchable" fits the map tier of a 295k-neuron model. It does not fit:
- Rollouts and contexts, which are read one neuron at a time. A layer's rollouts are hundreds of MB.
- Lens search at scale. Scanning token ids works at 295k neurons (about 16 M ids). At 4.7 M neurons it needs about 1 GB in memory **[estimate]**, beyond a wasm32 tab.
- First load on web. The earlier spec's web profile is about 80 bytes a neuron; at 4.7 M neurons that is about 380 MB **[estimate]**.

**Why it matters.** The pack is the third long-lived contract. Published packs sit on a CDN and old app builds read them. Blood has no backward compatibility before 1.0, so the format must be a byte-level spec of our own. It cannot be a dump of Blood structs.

**Suggestion.** Three tiers in one manifest:
1. **Overview** (eager, a few MB): descriptor, per-layer and per-expert aggregates, a coarse level of detail for the map.
2. **Map** (lazy per layer or per expert block): positions or layout cells, per-neuron summary values, top lens tokens.
3. **Detail** (lazy per neuron block of 64 to 256 KB with an offset index): rollouts, contexts, full link lists. Plus an inverted index from token to neuron list for search.

Give the manifest a format version and a minimum reader version. Address chunks by content hash so the cache (native: a directory; web: Cache API or OPFS through the bridge) is trivial and old chunks survive a re-pack. Add an explicit **cache** responsibility to the platform layer with a size cap and eviction; data copied into wasm memory must be freed, because wasm32 tops out at 4 GB.

Hosting: Hugging Face serves range requests to browsers with CORS (browser parquet readers rely on it) **[memory, verify]**. If that holds, packs can live in the same Hugging Face repo as the canonical data and the separate CDN and the 25 MiB Pages file limit go away.

### 8. The packer and the weight mapper are assigned to Blood, but Blood cannot do either job as described

**Problem.**
- Packer: the canonical dataset is "parquet + safetensors". Blood's parquet reader cannot materialize a column, read a list, a float32 or a boolean. The earlier spec worked around this with a Python extractor.
- Weight mapper: "CPU for small models; connections for big models on the GPU box." Blood has no GPU compute (`pkg/gpu` is not a compute API), so the big-model path is a second implementation in another language that must agree numerically with the first. The CPU path is also heavy: connections for the 4B model are about 2 x 10^14 multiply-adds, roughly an hour on 4 vCPUs with a good BLAS **[estimate]**, and about 20 times that for a 20B dense model. The weights are 8 to 40 GB, which the owner's laptop must not download.

**Why it matters.** Two implementations of the same maths is a permanent tax, and a format the main language cannot read forces a non-Blood step into the pipeline.

**Suggestion.**
- Split the canonical layer by reader. Numeric arrays go in safetensors (Blood needs a reader anyway for the weight mapper) or Arrow IPC (Blood already reads lists, float32 and booleans there). These are the source of truth and the packer's input. Parquet is a derived mirror for the Hugging Face viewer and for DuckDB users, written by the sweep runner in the same pass. The alternative, a Rust packer, is allowed by the language rule but gives up a Blood showcase piece.
- Make weight mapping a **box job**, one implementation, running where the weights already are. Choose its language by where it runs: if it must use the GPU, it is Python or Rust on the box and Blood does not compute connections at all. A Blood CPU version for small models is then a demo and should be labelled as one. The app only ever sees the result as canonical tables, so this choice stays reversible.
- With that, components 3, 4 and 5 become job types of one box-side runner (weight map, stats, steer lens, rollouts, pack), all resumable, all writing the same dataset layout. The packer stays a Blood CLI that also runs on the box, since a wasm tab cannot pack a multi-GB dataset.

### 9. Sweeps and live features are designed as two things; they are the same operation at two batch sizes

**Problem.** Component 3 (sweep runner) and the live features in component 1 both mean "run generate with interventions and keep the result". The design gives them separate paths and has no place for results a user produces live.

**Why it matters.** A full rollout sweep is not something a user starts with a click. For the 4B model it is about 295k neurons x 10 rollouts x 64 tokens, about 190 M tokens, roughly 14 hours at the 3.8k tok/s figure that `rust-engine.md` marks as unverified **[estimate]**. For a 1.3 M-neuron model at a lower token rate it is weeks. "Opt-in on-demand sweeps" for big models therefore needs to mean something smaller than "everything".

**Suggestion.**
- Define a sweep as (model, neuron set, design, seed). The published sweep is the full neuron set. Clicking an unswept neuron with a box connected runs the same design for one neuron and gets the same row shape back.
- Add a **local overlay store**: rows produced on demand are cached under the canonical schema, keyed by descriptor hash and request, and merged over the published pack when displayed. The same store holds user state that section 1 has no home for: neuron names, notes, saved steering settings, chat history, agent transcripts.
- Order sweep stages by cost so every model gets something early: weights-only map, then steer lens (one token per push), then rollouts for a sample, then rollouts for the rest.
- Decide where on-demand results go when the box dies: downloaded to the overlay store before shutdown, or pushed to the user's own Hugging Face repo with their token.

### 10. Rendering: the CPU splat is the only native Linux path today and it does not scale to the stated cap

**Problem.** The earlier spec budgets 3 ms to project 295k points on 4 cores and estimates up to 33 ms a frame on single-threaded wasm at 960 x 540. Projection and binning scale with point count. At 1.3 M points the native budget is gone; at 4.7 M it is about 50 ms for projection alone **[estimate]**. On wasm there are no threads (zero imports, pool width 1), and the splat runs on the main thread, so the UI stalls while it draws.

A GPU point renderer is not available as a quick replacement on native Linux: external textures are stubbed there, so a frame rendered on our own wgpu device would have to be read back and uploaded again. On web we must draw our own canvas anyway, so a GPU path is possible there, at the cost of a little WGSL and JS.

**Why it matters.** Efficiency is a hard requirement and the map is the opening shot of the showcase. A renderer swap is contained if the boundary exists, and a rewrite if the app's state, picking and animation assume one buffer of all points.

**Suggestion.**
- Put a **renderer boundary** in the app: input is visible chunks, camera and per-point style; output is a frame and a pick result. CPU splat is the first backend.
- Make level of detail part of the pack (finding 7) and of the renderer contract from the start: far layers draw aggregates, near layers draw neurons, off-screen chunks are not loaded. MoE maps need this from the first MoE model.
- Draw only when something changes. An idle map should cost zero frames; on an Iris Xe that is the difference between a usable tool and a hot laptop.
- State a point budget per platform in the design (for example 500k drawn points native, 150k web) and let level of detail meet it. Measure `replace_image` upload on the laptop early; a 1080p frame is 8 MB per upload and nobody has timed it.

### 11. The agent's tool surface is not defined, and the agent is drawn as a component when it is a client

**Problem.** Component 7 says the agent uses "the app's own tools". Upstream's agent has about 15 model tools plus file tools and a shell in the user's home folder. Nothing here says which tools exist, who else uses them, or what the agent may spend.

**Why it matters.** If tools are written for the agent alone, the same actions get implemented three times: UI handlers, agent tools, and the replay script the earlier spec wanted for video takes. The agent can also start GPU work, which costs money, and on web the provider key sits in the page.

**Suggestion.**
- Add a **command layer**: every app action (select neuron, move camera, set lens, steer, ablate, read activations, run rollouts) is one typed command with a result. The UI, the replay and test scripts, and the agent all send commands. The agent's tool list is generated from the command list.
- Agent panel then splits into: the command layer (shared), an LLM client behind the platform layer (provider chosen by the user, any vendor with tool calling), and the panel UI.
- Leave out the shell and file tools. Give the agent a budget per session (engine requests and tokens) and require a confirm for commands that start a box or a sweep.
- On native, also expose the command layer as an MCP server. Upstream works this way, it costs little once commands exist, and it lets people drive the explorer from an agent they already have without pasting an API key.

### 12. The first-engine benchmark front-loads weeks of hook work and tests only a dense 4B model

**Problem.** The benchmark compares "each with capture/steer/ablate hooks". `rust-engine.md` estimates the mistral.rs hooks at weeks for one model family, and shows mistral.rs MoE prefill about 9.5 times slower than vLLM in its own v0.8.2 table. The test model is dense, but MoE is in scope. No option that avoids owning a fork is in the comparison, though vLLM-Hook (IBM), vllm-lens (UK AISI) and nnsight's vLLM runtime exist and were not inspected.

**Why it matters.** The benchmark picks a dependency the project then carries. A 32-star fork of vLLM, or a mistral.rs fork with one upstream maintainer, is ongoing merge work. Building hooks in the engine that loses is waste.

**Suggestion.** Run it in stages on one Verda session.
- Stage 0: stock engines, no hooks. Qwen3.5-4B and one MoE model, batch 64 and up, plus the quantized setting a 24 GB BYO card would use. Include one no-fork plugin option. Drop any engine that is far behind or cannot batch the recurrent state.
- Stage 1: write hooks only for survivors, against the neutral API in finding 3, and score with the conformance kit in finding 5.
- Add "cost to carry" as a criterion: lines of patch, how many upstream files they touch, upstream release rate.

### 13. No engine stand-in for development or for the public web page

**Problem.** Development runs on Daytona and E2B, which have no GPU. The public web demo will be opened mostly by people with no box to connect. Section 1 has no engine either group can use.

**Why it matters.** Without a stand-in, live features can only be developed and tested while a Verda box is running, which is slow and spends credit. The showcase page shows empty live panels to nearly every visitor.

**Suggestion.** Add a **recorded engine**: a provider of the engine link that replays recorded request and response pairs from a file. Tests use it on CPU. The web demo ships a few recorded sessions (a steered chat, an ablation) marked as recordings. It falls out of the transport-neutral message format in finding 3 at low cost.

### 14. Blood pre-alpha policy is missing

**Problem.** Blood changes daily (about 3,800 commits in 30 days), has no backward compatibility, and takes no outside pull requests. `pkg/ui` on Linux has no screen reader support, no input method under Wayland and no horizontal scrolling. Windows is experimental. A macOS build needs a Mac to test.

**Why it matters.** A "research tool people use" needs a build that keeps working. A blocking `pkg/ui` bug cannot be fixed upstream by us.

**Suggestion.** Write the policy into the architecture section: pin the compiler per release; vendor `pkg/ui` and `ui.web` so a local patch is possible; file an upstream issue for each patch; build macOS on GitHub Actions runners; name the supported platforms for the first release (Linux and web, macOS when CI is green). Keep the pack format, engine API and dataset schema free of anything Blood-specific so they survive a compiler change.

## Components to merge or split

| Section 1 | Change |
|---|---|
| 1. Explorer app | Split inside: renderer (behind a boundary), command layer, platform layer, panels. |
| 2. Engine server | Split into engine (third party) and box agent (ours: API endpoint, auth, jobs, watchdog). |
| 3. Sweep runner, 4. Weight mapper, 5. Packer | Merge into job types of one box-side runner. The packer stays a Blood CLI. The weight mapper has one implementation. |
| 6. Box launcher | Split provider API, bootstrap (prebuilt image, cached model volume, tunnel) and connect. Native and CLI only; web connects by URL and token. |
| 7. Agent panel | A client of the command layer plus an LLM client; not a component with its own tools. |
| Missing | Model descriptor and registry; conformance kit; platform layer with cache and overlay store; recorded engine. |

## Contradictions in the decisions

1. **"Packer (Blood)" against "canonical dataset in parquet".** Blood cannot read that parquet. See finding 8.
2. **"Weight mapper (Blood)" against "connections for big models on the GPU box".** Blood has no GPU compute, so this is two implementations. See finding 8.
3. **"Exact activation match" against two different engines.** Not reachable; use tolerances. See finding 5.
4. **"Cap counted on active parameters" against "efficiency is a hard requirement" and "BYO GPU".** VRAM, data size and point count follow total parameters and total neurons. A 20B-active MoE can be far over 100B in total. The cap needs a second number: total parameters that fit one rentable GPU, and a neuron count the map can carry.
5. **"Published data default" against "BYO GPU mainly".** Published BF16 data against a quantized live engine on a small card. Needs the identity check in finding 1 and a stated quantization policy.
6. **"UI all Blood, no React" against "our own canvas".** Consistent only once the rule is written down: JS is the host bridge and nothing else.
7. **"One sweep runner serves both" against "writes the canonical Hugging Face dataset".** An on-demand sweep on a user's box has no stated destination. See finding 9.
8. **"In-app box launcher" against "native + web".** Not workable in a browser as written. See finding 4.

## Questions for the owner

1. **Web scope.** Is the web build (a) viewer plus connect-by-URL for live features, with box launching native only, or must the browser also launch boxes? I recommend (a).
2. **Cap.** Add limits on total parameters and on neuron count beside the active-parameter cap? Which MoE model is the first target, so its size sets the budgets?
3. **Quantization.** Are published sweeps BF16 only? When a user's engine runs quantized weights, does the app warn and continue, or refuse live features against BF16 data?
4. **Weight mapper language.** One implementation on the box (Python or Rust, GPU), with Blood only reading results? Or keep a Blood CPU version for small models as a showcase piece and accept two implementations?
5. **Canonical source of truth.** Safetensors or Arrow IPC as the packer's input with parquet as a derived mirror, or parquet as the truth with a non-Blood packer?
6. **Attention heads.** Upstream's map draws them and its agent reads attention. In scope for the schema and API now (cheap to reserve, costly to add), even if drawn later?
7. **Which lenses for "any model".** Logit lens and steer lens generalize. S, R and J++ need fitted artifacts per model. Are those Qwen3.5-4B extras, or does the sweep runner gain a lens-fitting job?
8. **Community data.** May users publish sweeps that other people's apps discover? If yes, the registry needs a trust mark (ours, conformance-passed, unverified).
9. **Secrets over Blood TLS.** On native, LLM and cloud API keys would travel over TLS that Blood calls unaudited. Accept and state it, or route secret-bearing calls through a small Rust library with rustls?
10. **JS on the web map.** If the CPU splat misses the web frame budget, is a small WebGPU point renderer (WGSL plus bridge JS) acceptable under "UI all Blood", or must the map stay a Blood CPU renderer with level of detail?
11. **Fork ownership.** Is the project willing to carry a patched engine fork long term, or should a no-fork plugin route win ties in the benchmark?
12. **Agent reach.** App commands only, with a spend budget and no shell? Should the MCP server route ship with the first agent release?
13. **Hosted demo box.** "Hosted is not ruled out": is a small shared engine for the public page in scope, or do recorded sessions cover visitors with no GPU?
