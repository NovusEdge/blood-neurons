MERGE WITH FIXES

# Fable review of milestone 0

Scope: the four specs, `tools/py/nx_tools/` (`pack_ref.py`, `make_tiny_pack.py`, `make_tiny_dataset.py`, `dataset.py` link checks, `descriptor.py` compare), the descriptor and pack fixtures, both spike reports, `apps/native/spike.blood`, `R0.md`, `R0-fix.md`, and plan tasks A1, A3, B1, B5, C1, D1, E1. Not done: the gate was not re-run, no fixture hash was recomputed, no Blood code was compiled.

Six findings block, F1 to F6. All six are spec text, reference Python and fixtures; none needs Blood code. Fix them in one wave, because F1 to F5 all regenerate the dataset or pack fixtures and that should happen once. (Names like A1, B1, B5 and C1 below are plan tasks.)

The R0 fixes hold where I checked them: the link rule (I1), map chunks per block (I2), optional `meta.hash` (I4), the canonical JSON cases (I6). I3 holds only in part: the derivation section exists, but findings F3, F4 and F5 below are gaps in it.

## Answers to the four questions

| Question | Answer |
|---|---|
| 1. Can an independent implementer build a conforming reader and writer from each spec alone? | Descriptor: yes. Engine API: yes. Dataset: yes for a reader; a writer has a free choice of link orientation that changes the output (F1). Pack: a reader yes; a writer no, because the derivation rules are not bit-exact and nothing tests them (F3, F4, F5). |
| 2. Do the specs work together? | Ids, descriptor hashes, sort orders and version rules agree across the four. Two faults: the compare rule blocks a quantized variant that lives in another repository (F6), and the pack keeps one direction of a neuron's links (F2). |
| 3. Do the spikes justify the M1 approach? | Yes for both platforms. Native upload passes on the laptop (p95 1574 us against 2500). Real pointer input on native is not proven, and the frame budget is tighter than the plan assumes. See "M1 fallbacks". |
| 4. One-way doors to change now? | F1 (dataset rows, published on Hugging Face), F2 and F4 (chunk bytes and hashes), F6 (frozen compare fixture). Later changes to any of these cost a republish or a `min_reader` bump. |

## Blocking findings

### F1. A link row's orientation is the writer's free choice

- `specs/dataset.md:151-153`: "A pair of neurons appears at most once per `kind`, in either orientation" and "The target may be in an earlier or a later layer".
- `specs/dataset.md:32`: a shard holds the rows whose source is in its (layer, group).
- Plan A1 (`docs/superpowers/plans/2026-12-26-neuron-explorer-m0-m1.md:1715`, `:1762`): upstream `connections.npz` has a `down` and an `up` list of 24 per neuron. The plan does not say which neuron becomes `source` when a pair is in both lists, or in the `up` list only.

Two correct importers can write the same link as (a, b) in layer 3's shard or as (b, a) in layer 5's shard. The shard hashes differ, and "the links whose source is in this block" (pack detail rule) means an arbitrary half. A weight link has a real direction: the earlier neuron writes, the later one reads.

Fix:
1. `specs/dataset.md`, Links: replace the two sentences with: "`source` is the neuron in the earlier layer and `target` the neuron in the later layer. When both are in one layer, `source` is the lower id. A (source, target) pair therefore appears at most once per `kind`." Change the window rule to `0 <= layer(target) - layer(source) <= link_window`. Change the example only if it breaks the rule (it does not).
2. `tools/py/nx_tools/dataset.py:210-237` (`_check_links`): report a row whose target layer is below its source layer, and a same-layer row with `source >= target`. The cross-shard pair check (`_repeated_pairs`, `:274-282`) can then go: the strict sort on (source, target, kind) already makes a pair unique. Add one test per new rule.
3. Plan A1 `:1762`: say "a `down` entry of neuron n gives (n, other); an `up` entry gives (other, n); rows are deduplicated on (source, target) after both lists are read, and the importer asserts that a pair found in both lists has the same sign and weight, or records the count of mismatches in `docs/results/A1.md` and keeps the `down` value".
4. `specs/pack-format.md:155`: "source or target" stays correct. No change.

### F2. Detail blocks carry both directions (the open question)

See "Incoming links" below for the reasoning and cost. The change:

1. `specs/pack-format.md:167-169`: replace the three link columns with:

   | Column | Dtype | Length | Meaning |
   |---|---|---|---|
   | `link_nid` | u32 | l | neuron in this block |
   | `link_dir` | u8 | l | 0: `link_nid` is the row's source (the other neuron reads from it). 1: `link_nid` is the row's target |
   | `link_other` | u32 | l | the other neuron, any id |
   | `link_w` | f32 | l | signed weight |

2. `specs/pack-format.md:178`: "link rows by `link_nid`, `link_dir`, absolute weight descending, `link_other` ascending, link kind name".
3. `specs/pack-format.md:216`: "a detail block holds the lens rows and stat rows of its neurons, and one link row for every dataset link row that has one of its neurons as source (dir 0) or as target (dir 1). A link whose two neurons are in one block appears twice."
4. `tools/py/nx_tools/pack_ref.py:418-423`: read the four columns, require `link_dir` in {0, 1}, check order on (nid, dir, -|w|, other).
5. `tools/py/nx_tools/make_tiny_pack.py:128-140` and the fixtures: regenerate (together with F3).
6. Plan: `:1899-1900` (`DetailBlock` fields), `:1909` (`links_of` returns the range for one neuron, both directions), `:2319` (13 bytes per link row, two rows per link), `:2833` and `:2840` (lines and panel read the detail block when loaded; no merge with `lnk`).

### F3. The dataset-to-pack derivation is not bit-exact and nothing tests it

- `specs/pack-format.md:124`, `:152`, `:222` give formulas without the arithmetic type. `floor(layout_x * xy_scale + 0.5)` gives different results in f32 and f64 near a half. `p99` by "linear interpolation" has several formulas that differ in the last bit (numpy's is not the textbook one), and one bit moves a `bright` value across a rounding edge.
- `tools/py/nx_tools/make_tiny_pack.py` builds the tiny pack from fixed arrays, not from `specs/fixtures/dataset/tiny`: the vocabularies, stats and score names differ (`make_tiny_pack.py:19-22` against `make_tiny_dataset.py:13-15`, `:47-51`).
- `specs/pack-format.md:247`: the validator "does not recompute derived values".
- Plan B1 (`:2332-2370`) tests that chunks open, that two runs match, and one token.

So a Blood packer with a wrong brightness, a wrong flag bit, a swapped link direction or a wrong LOD cell passes every check in the plan. The pack spec is the only long-lived format with no second implementation of its writer.

Fix:
1. `specs/pack-format.md`, add under "Derivation": "All real arithmetic is IEEE 754 binary64 with the operations in the order written. Inputs stored as float32 are widened first." Then:
   - `:124`: `x = floor(layout_x * xy_scale + 0.5)` in binary64.
   - `:152`: `q = floor(127 * |w| / lnk_scale + 0.5)` with `lnk_scale` the float32 value stored in the chunk, then the sign of `w` applied.
   - `:222`: replace linear interpolation with the nearest-rank value: sort `steer_kl_max` ascending over the n neurons that have one; `p99` is the element at index `(99 * n + 99) // 100 - 1`. No interpolation, so every implementation gets the same bits.
   - `stat_v`: the float64 value rounded to the nearest float32; a packer refuses a value that rounds to infinity.
   - `link_w`: `sign * weight`; a zero weight is written as `+0.0`.
   - Default lens (`:212`): "the lowest-id lens whose `kind` is `steer`, else the lowest lens id".
2. Add `tools/py/nx_tools/pack_from_dataset.py`: a reference packer from a dataset directory, with arguments for the codec, `vocab.block`, `index.block` and neurons per detail block. Keep it to the tiny scale (whole dataset in memory).
3. Extend `make_tiny_dataset.py` so the derivation rules are exercised: one `enums` stat, one stat row with pole 255, two links with equal weight on one neuron, one neuron without `steer_kl`. Regenerate `specs/fixtures/dataset/tiny`.
4. Make `specs/fixtures/pack/tiny_none`, `tiny_zstd` and `bad/` the output of `pack_from_dataset` on the tiny dataset. `make_tiny_pack.py` keeps only the `bad/` edits.
5. Plan B1, add a test: the Blood packer on `specs/fixtures/dataset/tiny` with codec `none` and the fixture's block sizes gives the same `sha256` as `specs/fixtures/pack/tiny_none/manifest.json` for the overview, every map chunk, every vocab block and every token index block; the detail columns, concatenated over blocks in key order, equal the fixture's. Compare with codec `none` only: zstd output differs between implementations.

### F4. The order of `stats` and `lenses` in the manifest is not specified

`specs/pack-format.md:39`, `:41`. `stat_id` indexes `stats`, so two packers that order the names differently write different detail chunks from one dataset. `R0-fix.md:102` left this open because fixing it changes fixtures; F2 and F3 change them anyway.

Fix: `:41` "stat names in ascending UTF-8 byte order; the index is the stat id. It lists every stat name in the dataset's `stats` shards." `:39` "in ascending `id`". Add both order checks to `pack_ref.py` `_validate` (after the `default_lens` check, `:188-192`).

### F5. Flag bit 2 is set for every neuron once the importer runs

`specs/pack-format.md:214` sets bit 2 "when the neuron has any stat row other than `steer_kl`". Plan A1 (`:1699`) imports `act_scale` from upstream for every neuron, which is not catalog data. The bit then says nothing, and M4 weight-only maps need it to tell "not supported" from "support never tested".

Fix: `:214` "bit 2 when the neuron has at least one `supported_BH` row". `:148` "bit 2 support was tested (the neuron is in the catalog)". Plan B1 inherits it through the spec.

### F6. The compare rule blocks a quantized variant from another repository

- `specs/descriptor.md:150`: a difference in `identity.repo` gives `blocked`.
- `tools/py/nx_tools/descriptor.py:156`, `specs/engine-api.md:258`, and the case "repo and topology differ" in `specs/fixtures/descriptor/compare_cases.json`.
- Design spec section 4.1: only a topology difference blocks; revision, dtype and tokenizer differences mark. Criterion S6 makes quantized variants first-class.

Quantized weights are usually published under a different repository id than the base model. An engine that loads one would be blocked against the base pack although topology and addressing match, which are what make neuron ids comparable.

Fix:
1. `specs/descriptor.md:150-152`: row 1 becomes "`identity.base_model` | `blocked` | `["identity"]`". Row 3 becomes "`identity.repo`, `identity.revision`, `precision`, `tokenizer` | `marked` | any of `dtype`, `repo`, `revision`, `tokenizer`, sorted alphabetically".
2. `descriptor.py:156`: compare `base_model` only; append `"repo"` to `marked` when the repos differ.
3. `compare_cases.json`: "repo and topology differ" now wants `blocked` with `["topology"]`; add "repo differs" wanting `marked` with `["repo"]`.
4. `specs/engine-api.md:257-258`: move `repo` from the blocked row to the marked row.
5. Plan A2 (`:1778` onward) follows the fixture; check its compare test list for a hard-coded `identity` expectation on a repo difference.

## Non-blocking notes

Do these in the same wave where they are one line; none gates the merge.

1. **Path components.** `specs/descriptor.md:5` uses `base_model` and `variant` as path parts, and `:77-78` allow any string. Restrict both to `[a-z0-9][a-z0-9._-]{0,63}` in the spec and in `descriptor.py:117`. Every committed descriptor already conforms, so no hash changes.
2. **Dataset `meta.hash`.** `specs/descriptor.md:99` says a dataset's `descriptor.json` always carries `meta.hash`; `dataset.py:368` checks it only if present. Make the validator require it.
3. **Link kind is lost in the pack.** `link_w` and `lnk` carry no kind, so a MoE pack cannot label `weights_only` against `routing_weighted`, and the validator cannot check the kind tie-break. A `link_kind` u8 column is additive (`pack-format.md:120`), so it can wait for M6. Cheaper to add now while F2 rewrites the columns.
4. **Mutable segment names.** `seg/0000.bin` is a fixed name with changing content. A browser or CDN that holds an old manifest and fetches a re-packed segment gets hash failures on every chunk (`pack-format.md:239`). Add one sentence: "A published pack is immutable under its URL prefix; a re-pack is published under a new prefix and the registry points to it." No format change.
5. **Manifest size at the cap.** At about 3 KB of detail per neuron and 196,608-byte blocks, Qwen3.5-4B has about 4,500 detail chunks and a manifest near 1 MB (est.). At 9M neurons that is about 140,000 entries and 30 MB, loaded eagerly. Before the first model above about 1M neurons, move the detail chunk list into an index chunk. That takes `min_reader` 2 and a re-pack, which is cheap because packs are derived.
6. **Content addressing across re-packs.** The chunk hash covers the stored bytes (`pack-format.md:86`), so "cached chunks survive a re-pack" holds only when the same zstd build and level compress them. Say so, or pin the compressor version in the packer's result file.
7. **Brightness without a sweep.** A weight-only map (M4) has no `steer_kl`, so every `bright` is 0 (`pack-format.md:222`). A `params.bright_stat` naming the stat is additive later. Decide before M4.
8. **Stats lose precision.** `stat_v` is f32 and the q values are float64. A q value below about 1e-45 becomes 0. Acceptable for display; the panel should not print more digits than f32 holds.
9. **Recorded engine scope.** `specs/engine-api.md:275`: "consumed" does not say per connection or per process. State "per connection", so a reconnect in the public demo replays from the start.
10. **Attention heads.** `attn_pattern` returns [L, heads, P, K] (`engine-api.md:152`) and the descriptor has no head count. Adding a topology member later is a descriptor major (`descriptor.md:163`), which changes every descriptor hash. The tensor carries its shape, so this can wait until the map shows heads.
11. **Registry.** Plan C1 (`:2923`) defines `nx.registry` version 1 inside a test description. It is a public contract from M4. C1 should write `specs/registry.md` with it.
12. **Dataset identity.** A pack does not record which dataset revision it was built from. An optional `dataset` member (repository, revision) in the pack manifest is additive; add it in C3 when the real pack is built.

## Incoming links

**Detail blocks carry both directions.** Each dataset link row is written twice: once in the block of its source (dir 0) and once in the block of its target (dir 1).

Reasons:
- The product spec's M1 exit is "open a neuron ... see its links", and the detail tier holds "full link lists" (design section 4.4). What a neuron reads from is half of that list.
- The reader cannot find incoming rows otherwise: they sit in the blocks of other neurons, up to four layers away, and no index points to them.
- Merging with the map tier's `lnk` in C1 costs no bytes, but gives 6 incoming links with 8-bit weights next to a full outgoing list with f32 weights. The panel would show two precisions and a cut list with no marker.

Cost, from the upstream cache shape in plan A1 (24 `down` and 24 `up` entries per neuron):
- Unique links before the window filter: between 7.1M and 14.2M. The real count is known at B5.
- Link bytes in the detail tier go from 12 per link to 26 per link (two rows of 13). At the upper bound that is 170 MB to 368 MB raw, before zstd.
- Lens rows dominate the tier (about 47M rows at 14 bytes, est., if all seven lenses hold about 12 tokens per pole), so the detail tier grows by at most about 22% raw and each neuron by at most 0.7 KB on about 3 KB. Detail blocks keep their 64-256 KB size, so there are that many more of them. The overview and map tiers do not change.

If B5 shows the detail tier above what the owner wants to host, lower the cost by packing only the top N incoming rows per neuron and recording N in `params`. Do not drop the direction.

## M1 fallbacks

What the laptop run settles: `replace_image` at 720p passes (p50 1205, p95 1574, max 2962 us). The sandbox-built binary runs on the Arch laptop, so no older-glibc build stage is needed.

| # | Step | Evidence gap | What the step does |
|---|---|---|---|
| 1 | C1, D1: orbit by drag | Laptop: drag starts 2, drag moves 0, ends 2, each start and end at one point. Either the owner clicked without moving, or `on_drag` on `v.image` gets no moves from a real pointer. The data cannot tell which. Moves do arrive on `on_input` (111). | Before C1 is written, re-run the spike (rebuilt on 0.0.24) with `on_input` also logging button down and up, and with the instruction "hold the button and move at least 200 px". If `on_drag` still reports no moves, C1 derives `Drag` in `on_input` from down, move and up, and does not use `on_drag` on native. If down and up do not reach `on_input` either, use the plan's transparent `v.rect` overlay (`:2838`). |
| 2 | C1, D1: zoom by wheel | Laptop: wheels 0. The headless test posted `EV_SCROLL` directly, so real touchpad scrolling was never exercised. | Same re-run, with both a mouse wheel and a two-finger touchpad scroll. Whatever the result, C1 adds zoom that does not need the wheel: `+` and `-` keys and two buttons in the top bar, each sending `Zoom`. If the touchpad sends nothing, file it upstream. |
| 3 | C1: any keyboard control | Stock `pkg/ui` never emits KeyUp on Linux (upstream #3340). | No held-key state anywhere. Each KeyDown, including auto-repeat, sends one step command (`Orbit` or `Zoom` by a fixed amount). Check that modifier state does not stick after a shortcut in the search field. |
| 4 | D1, E1: frame budget | One turn of draw, present and poll took p50 11979 us with a 16 ms idle wait and a test fill outside the timer. Fill plus upload plus turn is about one 60 Hz period, so this is most likely the loop waiting, not cost. It does not show that a 16.5 ms splat fits. | D1 `--bench` times scene build, splat, upload, UI draw and present as separate phases, with the idle wait at 0 while a frame is pending. The budget is the whole frame at 16.6 ms, which leaves about 12 ms for scene and splat after upload (1.6 ms p95) and the UI (unmeasured). Over budget: parallel bands first (plan `:3281`), then render at 960 x 540. |
| 5 | D1: rendering below window size | The spike drew the image at its own size. Scaling a smaller image up in `v.image` was never tried. | D1's first step draws a 960 x 540 image in a 1280 x 720 slot and records whether it scales and with which filter. If it does not scale, the fallback for step 4 is a smaller window, and the result file says so. |
| 6 | D1: 1080p | The laptop's 1080p run gave no output. The sandbox figure (p95 2.0 to 6.6 ms under lavapipe) says nothing about the Iris Xe. | The render size stays clamped to 1280 x 720 in `Frame.resize`; a larger window shows the upscaled image (if step 5 passes). Re-run 1080p with output captured to a file when the owner next runs a binary. |
| 7 | D1, E1: composited frames | Readback is exact at 720p only (660 pixels off by 1 at 1080p). | Frame hashes and goldens hash the CPU map frame, never `read_pixels`. Already in the plan after R0; keep it. |
| 8 | D1, C1: build wrapper | Blood 0.0.24 fixes the inline-asm refusal. | Until the pin moves, keep `BLOOD_CC=/usr/local/bin/nx-cc`. The pin task removes the wrapper from `check.sh`, the Dockerfile and the plan's test commands, and re-applies `web/vendor/ui-web.patch` to the 0.0.24 `ui.web` sources (it may no longer apply). |
| 9 | D2: slot clip | `frame.surfaces` reported a zero clip in every case; a slot inside a scroll container was not tested. | `#map` stays outside scroll containers and the page clips with `overflow: hidden`. |
| 10 | D2, E1: web frame cost | Canvas 2D only, 10,000 points, headless. No WebGPU adapter, no real browser, no real pointer. | E1 measures at `POINT_BUDGET_WEB` in a real Chrome on the laptop as well as headless, and lowers the point budget in steps (plan `:3281`). The WebGPU question stays with the owner until those numbers exist. |
| 11 | B1: packer correctness | No reference derivation (F3). | Blocked on F3; then B1 compares against the derived fixture. |
| 12 | A1: link import | Orientation and the overlap of the `up` and `down` lists are unknown until the probe runs. | A1's probe (plan `:1713`) records how many pairs are in both lists and whether sign and weight agree, before the importer is written to the F1 rule. |
