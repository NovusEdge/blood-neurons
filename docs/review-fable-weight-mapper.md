# Weight mapper: one implementation or two

Reviewer: Fable, 2026-12-26. Nothing here was run. Compute figures are **[estimate]** unless marked **[checked]**; model shapes other than Qwen3.5-4B are from memory.

## Verdict

Option 1: one implementation, on the box, and the app never computes from weights. I reach it independently, with three additions that the option as stated leaves open:

1. Write it in Python with torch, as a job of the box agent, and make it run on CPU as well as GPU. "Box" then includes a Daytona or E2B sandbox, which covers development, CI and small models with no GPU rented.
2. Publish weights-only maps for many models ourselves. The data is cheap enough that this, and not local compute, is what delivers "pick a model, see its map".
3. All-pairs connections do not fit the neuron cap even on a GPU. The job needs a bounded algorithm before the first MoE model (see "Connections at the cap").

## Cost of each product

Formulas, with L layers, N neurons per layer, d hidden size, V vocabulary:

- Connections (upstream `build_connections.py` **[checked]**): two products of N x d x N per layer pair, so `2 * L(L-1) * N^2 * d` flop, plus z-score and top-k passes over an N x N matrix per pair.
- Logit lens index: `2 * V * d * N` flop per layer, then top-k per neuron and pole.
- Layout (upstream `build_layout.py` **[checked]**): per layer, SVD of an N x d matrix, PCA to 50 dimensions, UMAP to 2D, snap to a grid.

| Model | Neurons | Connections, matmul only | 4090 at about 21 TFLOP/s | 4 vCPU at about 0.1 TFLOP/s |
|---|---|---|---|---|
| Qwen3.5-4B (32 x 9,216, d 2,560) | 0.29 M | 430 TFLOP | 20 s | 1.2 h |
| Qwen3-14B (40 x 17,408, d 5,120) | 0.70 M | 4,800 TFLOP | 4 min | 13 h |
| Gemma 3 27B (62 x 21,504, d 5,376) | 1.33 M | 19,000 TFLOP | 15 min | 2 days |
| Qwen3-30B-A3B (48 x 98,304, d 2,048) | 4.7 M | 89,000 TFLOP | 70 min | 10 days |
| At a 9 M cap (48 x 187,500, d 4,096) | 9 M | 650,000 TFLOP | 8.6 h | not viable |

Read these as lower bounds. Upstream's docstring gives "about 5 min on a 4090" for the 4B model **[checked]**, against 20 s for the matmuls alone, so loading, z-scoring and top-k dominate at small sizes. The 0.1 TFLOP/s CPU rate assumes OpenBLAS with AVX2 on four cores; Blood's pure reference BLAS (`blas.Ref`) will be several times slower, and single-threaded wasm slower again.

Logit lens for the 4B model with a vocabulary near 250k: about 12 TFLOP per layer, 375 TFLOP in total. That is the same size as connections: under 20 s of matmul on a 4090, about an hour on 4 vCPUs. One neuron's logit lens alone is one V x d product, about 10 ms on a CPU, but it needs the unembedding in memory (about 1.3 GB at BF16).

Layout for the 4B model: seconds per layer for the SVD with LAPACK, 10 to 20 s per layer for UMAP in Python, so 5 to 15 minutes on a CPU. It reads only `down_proj`: 47 MB per layer, 1.5 GB for the model. For Gemma 3 27B the same tensors are about 14 GB.

## Why not option 3 (one Blood implementation on CPU everywhere)

- Big-model connections take from half a day to ten days on a CPU. Running that on a rented GPU box means paying GPU rates while the GPU idles, which breaks the efficiency requirement.
- Blood lacks the pieces: no safetensors reader (small to write), no SVD or eigensolver (`pkg/blas` has 12 Level 1 to 3 operations **[checked]**), no UMAP, and fast gemm only through the CBLAS FFI binding.
- Quantized variants are first-class. A Blood mapper would need a dequantizer per format (GGUF k-quants, AWQ, GPTQ, FP8 and whatever comes next). torch-side loaders already exist for each.

## Why not option 2 (Blood local plus box)

- "Must agree numerically" cannot hold for the layout. UMAP output differs between implementations, and a grid snap turns tiny float differences into different cells. The same neuron would sit in different places in a local map and a published map.
- For lens and links, top-k lists agree only within a tolerance (near-ties reorder between BLAS builds and between BF16 and f32). That is testable, but it is a second conformance suite to own for a path few people will use.
- The local path's audience is small: someone with an unpublished model, small enough for a weak machine, and no box. Everyone else gets a published pack or runs a job.

## Quantized variants: which weights

- **Layout: from the base (full-precision) weights, shared by every variant.** Neuron (layer, group, index) must sit at the same place whichever variant is open, or switching variants scrambles the map. Key the layout to the base model in the descriptor.
- **Logit lens and connections: per variant, from the dequantized effective weights**, meaning the dense tensors the engine actually multiplies with. Load them through the same framework loader the engine uses, so the job is format-independent and no dequantizer is written by us.
- Store a small agreement record per variant against the base (top-k overlap for lens and links). It costs nothing extra to compute and tells the user how far the variant drifted.
- Cost is minor: one more mapper run per variant, minutes on a GPU for models under 1.5 M neurons.

## Connections at the cap

All-pairs links scale with `L^2 * N^2 * d`. At 4.7 M neurons the matmuls alone are about 70 minutes on a 4090 and a single layer-pair matrix is 98,304 squared, about 39 GB as f32, so it must be blocked by expert. At 9 M neurons it is hours on an H100. The job needs a budget and a cheaper mode before MoE: a layer window (links to the next k layers only), a random-projection prefilter before the exact products, or links for a neuron computed when it is first opened. Per-neuron on demand is cheap: one neuron against one later layer is two N x d products.

For MoE, weight-only links ignore routing. A link between two experts that never fire together is not a path. Mark these tables "weights only" in the schema and leave routing-weighted links to the sweep.

## Can any part run locally in Blood for the showcase moment?

Technically, layout only. A Blood layout needs a safetensors range reader (the header gives each tensor's byte offsets, so `down_proj` can be fetched layer by layer over HTTP ranges), a BF16 to f32 conversion, and a 2D projection. A randomized PCA needs about `2 * N * d * k * iterations` flop, around 4 GFLOP per layer for the 4B model, which is under a second native and a few seconds in wasm. The download is what you wait for: 1.5 GB for the 4B model, 14 GB for a 27B model.

I advise against building it now:

- It would not be the canonical layout. PCA plus grid snap differs from PCA-50 plus UMAP, so the local map is a preview that changes shape when the real pack arrives. Making it canonical means dropping UMAP for every model, a quality trade that should be judged on its own.
- It gives positions and nothing to read. Without a lens the points have no tokens on hover, and the lens index costs an hour on a CPU.
- The moment is better served another way. A weights-only map costs seconds to minutes of GPU per model under 1.5 M neurons. Publishing maps for the 30 to 50 most used open models is a few GPU-hours, once. "Type a model id, the map appears" is then a registry lookup and a pack fetch, with no weights on the user's machine. For a model not in the registry, the app starts a mapper job on a box and streams the pack tiers as they finish: layout first, then lens, then links.

If the owner later wants a Blood-computed map on screen for the showcase, the candidate is this layout preview for small models, labelled as a preview, added after the box job exists and tested against it with a tolerance on neighbourhood overlap. Logit lens and connections stay off the local path.

## What option 1 needs written down

- The mapper is a job type of the box agent: resumable per layer, writes the same canonical tables as the sweep, with provenance and the descriptor hash.
- It runs on CPU for tiny test models, so CI on Daytona or E2B covers it with no GPU.
- Its outputs are staged (layout, lens, links) so the app can show a partial map.
- Layout is keyed to the base model; lens and links to the variant.
- Connections have a compute budget and a bounded mode above a stated neuron count.
