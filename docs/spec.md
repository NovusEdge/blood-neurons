> Superseded by `docs/superpowers/specs/2026-12-26-neuron-explorer-design.md`; kept as research input only (its v1 scope and non-goals are void).

# blood-neurons: design spec (v1)

Status: draft for owner review, 2026-12-26. Spec only: nothing here is built or measured yet. Numbers marked *est.* are estimates; numbers without the mark were read from the sources on 2026-12-26.

## 1. Goal

A native Blood app that flies through all 294,912 MLP neurons of Qwen3.5-4B (32 layers × 9,216), drawn as glowing points, with hover tokens, a neuron panel and connection lines. It ships with a 30-60 s video and a public repo. The same code builds to wasm for a browser page, if the web milestone lands in time.

The app is a viewer over precomputed data. The sweep, layouts, lenses and connections were computed in Python by the upstream projects, and the post says so.

### What the video shows (about 45 s, 1080p; a 30 s cut keeps shots 1-4 and 7)

| Time | Shot |
|---|---|
| 0-4 s | Cold open, already moving along 32 layer sheets of glowing points. "294,912 neurons. Qwen3.5-4B." Small "written in Blood". |
| 4-10 s | Everything dims to grey, then the 41,963 catalog poles with measured support light up amber (+) and magenta (−). The catalog's shard sizes suggest dense bands at L0-L3 and L18-L23 and a near-empty L13 (28 poles); the shot is framed on whatever the real data shows. Caption credits the catalog. |
| 10-18 s | Dive into layer 7 and sweep the cursor: tokens float beside each hovered neuron. Land on L07 N0628+ (S-lens: browser, Firefox, Chrome). |
| 18-26 s | Click L09 N0943+. The panel springs open: S-lens predictions beside measured drivers (probability, likelihood, odds, chance), steer-lens tokens, evidence numbers. Cyan lines fan out to its 24 strongest links up and down the stack. |
| 26-32 s | Type "cat" into lens search. Matching neurons flash across all layers; the camera swoops to L23 N7967+. |
| 32-38 s | The same app in a browser tab, wasm size on screen. Cut this shot if the web build slips. |
| 38-45 s | End card: repo URL and credits. |

Every featured neuron comes from the catalog README's illustrative entries (5/8879, 7/628, 9/943, 13/1590, 23/7967) or from the upstream research log (L22 N5344 − "responsible", N4002 − money/water). None are invented; the token lists on screen are whatever the data holds.

## 2. Scope

**v1 does:** 3D point map of every neuron in the upstream "writes" layout; orbit/fly camera; the "supported only" light-up mode; hover with steer-lens tokens (plus measured drivers when the pole is supported); click to open a panel (steer lens with KL, catalog S-lens and measured drivers, confidence flag, joint q, sampling cosine, connection list) and draw that neuron's direct links; lens search over steer-lens, S-lens and measured-driver tokens; a deterministic replay mode for video takes; a headless benchmark.

**Non-goals for v1:**
- Steered rollouts, the three-column chat, "fires" and any live inference. `runs/` and `stats/` are not public, and Qwen3.5's hybrid attention has no Blood inference engine. A later Verda job can regenerate rollouts and UMAPs with the upstream sweep scripts.
- The embeddings (UMAP) view: same missing data.
- The Claude/MCP agent panel, i18n, neuron naming, FineFineWeb contexts.
- Logit, R, J++ and upstream S-index lens rows. The packer can add them later behind a flag; the video does not need them.
- The Python-vs-Blood cold-start comparison from the earlier pitch: with no model and no rollouts, it would compare different programs.
- Attention heads (the upstream map also draws them).

## 3. Data pipeline

### Sources

| Source | Licence | What we use | Size |
|---|---|---|---|
| `lyramakesmusic/neuron-explorer` main, `explorer/cache/` | MIT | `layout_writes.npz`: `cell` int16 [32, 9216] (stored zip) | 0.59 MB |
| | | `steer_index.npz`: `up`, `down` int32 [32, 9216, 12] token ids, `up_kl`, `down_kl` f32 [32, 9216] (stored) | 30.7 MB |
| | | `connections.npz`: `{down,up}_{z,layer,n,sign}` [32, 9216, 24] as f16, i8, i16, i8, plus `k` (deflated, `savez_compressed`) | 54.3 MB |
| | | `vocab.json`: list of decoded token strings, indexed by Qwen token id | 4.1 MB |
| | | not used in v1: `lens_index`, `r_index`, `jpp_index`, `s_index` (28.3 MB each), `act_scale` (2.4 MB) | |
| `bubskee/qwen3.5-4b-neuron-catalog` (tag `v0.1-1024docs-behavioral`) | Apache-2.0 + NOTICE | `data/full/L00-L31.parquet`: one row per pole (589,824), 61 columns | 273.6 MB (7.1-11.0 MB per shard) |
| | | `data/supported/L00-L31.parquet`: the 41,963 rows with `joint_q_BH <= 0.05` | 25.7 MB (41 KB at L13 to 6.6 MB at L00) |
| | | `vocabulary.json`: 29,173 assay tokens keyed by Qwen token id | 0.56 MB |

The upstream cache totals 205 MB; v1 reads 90 MB of it. Catalog token ids are Qwen tokenizer ids (checked on L13: `measured_driver_token_ids` decode identically through `vocabulary.json`), so one string table serves both sources.

Catalog parquet facts (checked on `supported/L13.parquet`): written by parquet-cpp-arrow 26.0.0, one row group, ZSTD, RLE_DICTIONARY/PLAIN/RLE encodings. Token columns are `list<int64>` and `list<string>`; flags include BOOLEAN columns.

### Reading in Blood, and the one Python step

- **npz in Blood.** pkg/zip reads stored and DEFLATE entries with ZIP64 extras (which numpy writes). The largest entry is 14.2 MB and connections inflate to about 85 MB in total, under pkg/zip's defaults (64 MiB per entry, 128 MiB total). `.npy` headers are a magic string, a version and a Python-dict literal; we write a small parser for the dtypes we meet (`<i1 <i2 <i4 <f2 <f4`, C order).
- **parquet: Python.** pkg/parquet (alpha) has no row or column materialization API (only metadata, sum, stats and filter-sum) and no `REPEATED` (list) columns or BOOLEAN decoding. The catalog's token lists are exactly the list columns. So `tools/extract_catalog.py` (a uv script, stdlib + pyarrow + numpy) runs once in a Daytona sandbox and writes `catalog.npz`, which Blood then reads like the upstream files:

  | Array | Type, shape |
  |---|---|
  | `flag` | u8 [32, 9216, 2], index into the 7 confidence flags |
  | `joint_q_bh`, `sampling_cos` | f32 [32, 9216, 2] |
  | `slens_ids`, `driver_ids` | i32 [32, 9216, 2, 8], −1 padded |
  | `driver_act` | f16 [32, 9216, 2, 8] |

  It asserts 589,824 rows, 41,963 with `supported_BH`, and keys unique on (layer, neuron, sign). It reads only the needed columns, one shard at a time.

### The packer (Blood, `tools/packer`)

The packer reads the four upstream files plus `catalog.npz`, validates them (section 8) and writes the app format. The pack is a zip written by pkg/zip's deterministic writer: a `manifest.json` with array names, dtypes, shapes and source hashes, plus one raw little-endian array per entry. The app reads it with pkg/zip, so native and wasm share one reader. Token ids are remapped to a local vocabulary of only the tokens the pack references, stored as `vocab.bin` (offsets + UTF-8 bytes).

| Profile | Contents | Size |
|---|---|---|
| `full` (native) | layout; steer top-12 ± and KL; catalog arrays above; connections top-24 ± packed to 4 bytes (19-bit target id, sign, u8-quantized z); local vocab | *est.* 130-150 MB raw, about 90 MB deflated |
| `web` | layout; steer top-6 ± as u16 local ids; KL as f16; flag u8; measured drivers top-6 u16 for supported poles only; connections top-6 ±; local vocab | *est.* 22-26 MB raw, under 18 MB deflated |

Positions are not stored: the app computes them at load from the layout cell with the upstream constants (`SHEET 4.2, GAP 1.9, SHEET_Y0 0.7, MLP_DX 0.18`, a 96 × 96 grid per layer), so the map matches the original's geometry.

**Where it runs:** the extractor and packer run in one Daytona sandbox (inputs about 300 MB, so they stay off the laptop). The full pack becomes a GitHub release asset; the web pack is split so no file exceeds 25 MiB, the Cloudflare Pages per-file limit. `data/` is gitignored, and `scripts/fetch-data.sh` pins the upstream commit and catalog tag and checks the catalog's `SHA256SUMS`.

## 4. Renderer

pkg/ui is a 2D toolkit with no depth buffer or additive blending, so points are splatted on the CPU in Blood, and the result is shown as one image: `Window.replace_image(sh, id, rgba, w, h)` (straight-alpha sRGB RGBA8) plus `View.image(key, size, id)`. Panels, labels and the search field are ordinary ui nodes drawn on top.

### Frame pipeline

1. **Project** (parallel over point chunks, `std.tasks.par_for_chunks_mut`): view-projection for the frame's camera; per point write screen x and y (fixed point), depth and an intensity (base colour × depth fade × mode highlight). Points behind the near plane or off screen are marked culled.
2. **Bin:** count culled-in points per horizontal band (8-16 bands), prefix-sum, scatter point indices into band lists. A point whose kernel straddles a band edge goes in both.
3. **Splat** (parallel over bands, `par_for_chunks_mut` on the accumulator rows): each band adds a precomputed Gaussian kernel per point, chosen from a 4 × 4 sub-pixel offset table (antialiasing) and 3 radii by distance. Accumulators are u32 fixed point per channel, so the sum does not depend on order or task count and frames are bit-identical across machines and core counts.
4. **Lines:** the open neuron's links, as additive antialiased lines (at most 48, plus a dimmer second hop later).
5. **Tonemap** (parallel over bands): `1 − exp(−k·x)` per channel to sRGB u8, alpha 255, written straight into the upload buffer.
6. **Upload** with `replace_image`; ui draws the frame.

All buffers are allocated once; the hot path carries `@budget(max_heap_allocs: 0)`, matching pkg/ui's own warm-frame tests.

### Camera, modes and interaction

- **Camera:** target, distance, yaw, pitch and fov (32°, as upstream). Mouse drag orbits, wheel zooms toward the cursor, and motion uses pkg/motion springs. Clicking a layer label flies to its sheet face-on.
- **Supported light-up:** every point fades to the dim idle colour over about 1 s; points with a supported pole ramp to amber (+), magenta (−) or white (both). Each point's colour is a lerp between two palettes by a per-mode spring, so the shot is a uniform input to step 1, not a special pass.
- **Hover:** step 1 already holds every point's screen position, so picking scans them for the nearest point within 8 px, favouring nearer depth (about 0.3 ms *est.*, no spatial index). A ui overlay beside the point shows `L07 N0628`, the top 5 steer-lens tokens for each pole and, when supported, the measured drivers with a "supported" badge. Token strings are shown escaped so leading spaces and newlines stay visible, as both upstream tools do.
- **Click:** opens the panel and sets the link set from the connections arrays. Escape closes.
- **Search:** tiers vocab strings as upstream does (exact, then prefix, then substring) into a token bitset, then scans steer, S-lens and driver ids for hits. Matching points pulse; the camera flies to the layer with the most hits.

### Frame-time budget (laptop i7-1165G7, 4 cores / 8 threads, 1280 × 720 internal render)

| Stage | Budget |
|---|---|
| Project 294,912 points | 3.0 ms |
| Bin | 1.0 ms |
| Splat (*est.* 5-8 M pixel adds) | 6.0 ms |
| Lines + tonemap | 1.5 ms |
| `replace_image` upload (untested) | 2.5 ms |
| ui layout and draw | 2.5 ms |
| **Total** | **16.5 ms (60 fps)** |

The image is displayed at window size, so a 1080p window shows the 720p render upscaled. The video's 1080p frames come from a 1920 × 1080 render; it does not need to be real-time if the take is rendered headless (section 6).

**How to check:** `blood-neurons bench --frames 600 --size 1280x720 --threads N` runs the replay camera path through stages 1-5 with no window and prints p50/p95 per stage. It runs on Daytona (4 vCPU, the CI baseline; a regression of more than 20% fails) and on the laptop. In the app, `--hud` overlays the same per-stage timings, which adds the upload and ui cost on the laptop's Iris Xe.

## 5. Native and wasm builds

**Native (primary):** Linux x86-64, built on Daytona with Clang 19+ and wgpu-native v29 through the `BLOOD_CC` wrapper from pkg/ui's README. `libwgpu_native.so` ships beside the binary with an `$ORIGIN/lib` rpath. The binary is copied to the laptop and run there against the full pack.

**Wasm (stretch for the video, wanted for the post):** `wasm32-unknown`, built on Daytona with `wasm-ld`.
- Data: ui.web loads modules with zero imports, so our ~40-line `web/glue.js` fetches the web pack parts, copies them into wasm memory through the exported `blood_alloc`, and calls an exported `load_pack(ptr, len)`. The pack reader takes `[u8]` in both builds; natively the bytes come from `std.sys.Fs`.
- Splat image: per my reading of ui.web at v0.0.23, `render.js` pulls the image-instance plane (for change hashing) but never paints it. So the page draws the splat buffer itself, a `putImageData` from wasm memory onto a canvas beneath ui.web's canvas. Day 10 checks this; if ui.web's canvas can't be transparent, the fallback is a canvas plus a thin HTML panel fed by exported Blood functions.
- Threads: `PoolTasks` has width 1 on wasm32, so the splat runs single-threaded. Budget: 960 × 540 internal, at most 33 ms per frame; otherwise drop to 640 × 360 and redraw only while the camera moves.
- Size budget: wasm binary at most 5 MB, data at most 18 MB compressed, about 23 MB per first visit. The real wasm size goes on screen in the video only if the build lands.
- Hosting: Cloudflare Pages via the cf CLI, no file over 25 MiB.

## 6. Deterministic replay and video capture

A take is a TOML script (`replay/flythrough.toml`, read with pkg/toml) of keyframes and events: camera keyframes (time, target, distance, yaw, pitch, fov, easing) and events at given times (`mode = "supported"`, `hover = "L07-N0628+"`, `click = "L09-N0943+"`, `search = "cat"`, `panel_close`). Events name neurons, not pixels, so takes don't depend on window size. In `--replay` mode the app ignores input. Time is `frame / fps` on a fixed step, never the wall clock, and events are dispatched as the same `Msg` values the mouse would send. Frame N is a pure function of N; with fixed-point accumulation, the splat image is bit-identical on any machine.

Takes are made two ways from the same script:
1. **On-screen take, laptop (primary, per the owner's constraint):** `--replay --fps 60` in a 1920 × 1080 window, recorded with wf-recorder. This needs the frame budget to hold; a slow frame slows the animation but never changes the frames, so a bad take is visible and repeatable.
2. **Headless take, Daytona/E2B (fallback and high quality):** `--replay --headless --out frames/` drives `ui.Window.headless`, offscreen presents, and `Window.read_pixels` (zero-allocation BGRA readback) piped into ffmpeg as raw video. Frames are independent, so a 45 s take (2,700 frames) splits by frame range across E2B sandboxes and is concatenated. Requires spike S1 to pass.

## 7. Project layout

```
blood-neurons/
  package.blood            entry neurons.main; deps ui (allow_ffi), zip, toml, motion, image
  src/
    main.blood             args, provide { ui.WindowHost, std.sys.Host }, mode dispatch
    app.blood              State, Msg, draw, on
    geometry.blood         layout cell to position, upstream constants
    camera.blood           orbit camera, matrices, keyframe track
    splat.blood            project, bin, splat, tonemap
    links.blood            line raster
    pick.blood             nearest-point picking
    search.blood           token tiering and hit scan
    panel.blood            neuron panel and hover overlay views
    replay.blood           script parse, fixed-step clock, event dispatch
    bench.blood            headless benchmark
    pack/reader.blood      pack zip to typed views
    pack/npy.blood         .npy header parse
    *_tests.blood          beside each file
  tools/packer/            Blood CLI: npz inputs to neurons-{full,web}.npk
  tools/extract_catalog.py the one Python step (uv inline deps)
  web/                     index.html, glue.js
  replay/                  flythrough.toml, short.toml (30 s cut)
  scripts/                 fetch-data.sh, daytona-setup.sh, render.sh (ffmpeg)
  testdata/                tiny numpy-written .npy/.npz fixtures (a few KB)
  LICENSE, NOTICE, README.md
```

## 8. Tests

All `blood test` runs happen on Daytona; the laptop does only quick runs of the app.

- **Unit:** npy header parsing (v1 and v2 headers, each dtype, shapes, refusal of Fortran order and unknown dtypes) on numpy-written fixtures; pack reader against a hand-built pack; geometry against three positions computed with upstream's `neuronPos` formula.
- **Property tests** (`std.Tape`, VM engine for `--replay` tokens):
  - splat output is identical for any band count in 1..16 and any point order;
  - points behind the camera or off screen never touch the buffer;
  - tonemap is monotonic and stays in 0..255;
  - pick returns the same point as a brute-force oracle on random clouds;
  - the camera track is continuous at keyframes and clamps outside its time range;
  - pack write then read returns the original arrays for random shapes and dtypes;
  - search ranks exact before prefix before substring.
- **Data validation (packer run, fails the pack):** every shape is [32, 9216, ...]; token ids are below the vocab size; the catalog has 589,824 poles and 41,963 supported; for every catalog id, the upstream `vocab.json` string equals the catalog `vocabulary.json` string; `down` links point to later layers and `up` links to earlier ones; spot values match a numpy reference written by the extractor.
- **UI (ui.Scene + FakeShell):** a click on a picked neuron opens the panel; Escape closes it; typing a query sets the hit count; replay events produce the same State as the equivalent inputs.
- **Golden frames:** hashes of the CPU splat buffer at three replay times, exact match, no GPU needed. Full composited goldens (pkg/image frame diff with a tolerance) only if S1 passes.
- **Allocation:** warm frames of the hot path allocate nothing.
- **Perf:** the bench in CI on Daytona, failing on a regression above 20%.

## 9. Day-1 spikes

| Spike | Where | Pass | If it fails |
|---|---|---|---|
| **S1 Headless ui on lavapipe.** Install Blood 0.0.23, Clang 19+, wgpu-native v29 and mesa lavapipe; build `ui.smoke`; run `./smoke --headless-render out.png --frames 2`; then a 30-line probe that uploads a 1280 × 720 image with `replace_image`, presents offscreen and reads one pixel back with `read_pixels`. | Daytona | Non-blank PNG of the expected size; the probe pixel matches what was uploaded; under 2 s per 720p frame. | No headless composited frames: goldens stay CPU-only, and the video is the laptop on-screen take only. |
| **S2 npz and parquet reading.** A Blood test loads `layout_writes.npz` (stored) and `connections.npz` (deflated, ZIP64 extras) through pkg/zip and the npy parser, and compares array sums to numpy. Then `parquet.read_metadata_slice` and `stats_column_slice` on `supported/L13.parquet` (`layer` min = max = 13, 28 rows). | Daytona | Arrays bit-exact to numpy; all v1 npz inputs load in under 3 s; parquet metadata and stats read. List columns are expected to be unsupported, which confirms the Python extractor. | npz fails: the extractor also flattens the upstream npz to raw arrays (Python then owns all input conversion). Parquet metadata fails: no change, the extractor already covers it. |
| **S3 Splat 300k points at target fps.** A minimal project, bin, splat and tonemap over the real layout positions, 600 frames of an orbit, 1280 × 720, then the same with `replace_image` in a window. | Daytona (CPU), laptop (CPU + upload) | Laptop p95 ≤ 16.6 ms for the whole frame including upload. | 16.6-33 ms: record on screen at 30 fps or use the headless take. Over 33 ms: render 960 × 540 and upscale; then level of detail (full density only on layers near the camera). |

S3's window half needs wgpu-native v29 on the laptop (open question 2).

## 10. Milestones

| Days | Work | Where |
|---|---|---|
| 1 | Spikes S1-S3. | Daytona, laptop |
| 2-3 | `fetch-data.sh`, the extractor, npy/npz reader, packer, both packs, data validation. | Daytona |
| 4-6 | Splat renderer, camera, geometry, bench, CPU goldens; window integration with `--hud`. | Daytona (build, tests, bench), laptop (window) |
| 7-8 | Hover pick and overlay, panel, links, supported mode, search. | Daytona build, laptop run |
| 9 | Replay script, fixed-step clock, headless capture path (if S1 passed), first full take. | Daytona, laptop |
| 10-11 | Wasm build, glue.js, web pack, Pages deploy. Cut on day 11 if not working. | Daytona build, laptop browser |
| 12 | Final takes (on-screen and headless backup), edit to 45 s and 30 s. | Laptop; E2B for a headless render |
| 13 | README with attribution, LICENSE and NOTICE, release asset, post drafts (the owner posts by hand). | Laptop |
| 14 | Buffer. | |

## 11. Risks

| Risk | Fallback |
|---|---|
| pkg/ui doesn't run on the laptop (wgpu-native install, Wayland) | Headless take on Daytona/E2B (needs S1); or the web build recorded in Chrome. |
| A Daytona-built binary doesn't run on Arch (library sonames) | Build on the laptop; one app build is light compared with the test suite. |
| Splat or upload too slow | The S3 ladder: 30 fps, then 960 × 540, then level of detail; redraw only while something moves. |
| lavapipe can't run ui headless | On-screen take only; CPU goldens. |
| A pre-alpha compiler or ui bug blocks a feature | Pin 0.0.23, work around it, and file a minimal upstream issue (Blood takes issues, not pull requests). |
| The supported light-up looks flat (bands too thin at 41,963 of 589,824 poles) | Light by neuron, not pole, and raise point size for lit points; or frame the camera on L0-L3 and L18-L23. |
| Hover tokens are noisy or unreadable on screen | Script the hover only onto the README's illustrative entries; show 5 tokens, not 12. |
| Web data over budget | Drop web connections to top-4, then drop connections from the web build entirely. |
| ui.web can't composite our canvas | Plain canvas plus HTML panel over exported Blood functions; or cut shot 6. |
| Catalog caveats get lost in a 45 s video | The caption says "measured support (BH 5%)", not "understood", and the README carries the catalog's own wording that labels and causal roles are untested. |

## 12. Licences and attribution

- **This repo:** owner's choice; MIT matches upstream (open question 1).
- **lyramakesmusic/neuron-explorer:** MIT, "Copyright (c) 2026 lyramakesmusic". We port no code; we derive pack data from its caches and copy its geometry constants and palette. Keep its licence text in `NOTICE` and credit it in the app's about overlay, the README and the end card.
- **bubskee/qwen3.5-4b-neuron-catalog:** Apache-2.0. The packs contain derived catalog data, so ship its `NOTICE` text, state that the data was converted, and credit it in the app, README and end card. Repeat its caveats: "supported" is provisional under its assay, and semantic labels and causal roles are untested.
- **bubskee/qwen3.5-4b-r-jpp-lenses** (Apache-2.0) feeds upstream's `r_index`/`jpp_index`. v1 doesn't use them; credit it if they are added.
- **Qwen/Qwen3.5-4B:** Apache-2.0. Token strings come from its tokenizer; no weights are redistributed.
- **Blood:** MIT.
