# Spec result (2026-12-26)

The spec is in `docs/spec.md` (about 3,800 words, a 15-minute read). Nothing is built, measured or paid for yet.

## Summary

- **v1:** a native Blood fly-through of all 294,912 neurons in the upstream "writes" layout. It has a "light up only supported poles" mode (41,963 poles from bubskee's catalog), hover tokens (steer lens, plus measured drivers for supported poles), a click panel with the 24 strongest links up and down, and lens search. Rollouts, embeddings, live inference and the agent panel are left out because `runs/` and `stats/` are not public.
- **Video:** about 45 s, with a 30 s cut. Every featured neuron comes from the catalog README's examples (L07 N0628 browser, L09 N0943 probability, L23 N7967 cats) or from the upstream research log.
- **Data:** v1 reads 90 MB of upstream's 205 MB cache: layout, steer index, connections and vocab. pkg/zip handles the `.npz` files and a small npy parser handles the arrays. **pkg/parquet can't read the catalog**: it has no list columns, no BOOLEAN and no API that returns rows or columns. So one named Python step (`tools/extract_catalog.py`: uv, pyarrow and numpy, run on Daytona) turns the 274 MB of parquet into `catalog.npz`. A Blood packer then writes the app format: a deterministic zip of raw arrays, about 90 MB deflated for native (est.) and under 18 MB for web (est.).
- **Renderer:** a parallel CPU splat in Blood, shown with `Window.replace_image` and `View.image`. It accumulates in u32 fixed point, so frames are bit-identical across core counts. Target: 16.5 ms per frame at 1280×720 on the laptop's i7-1165G7. A headless bench checks it on Daytona and on the laptop.
- **Replay:** a TOML script with camera keyframes and events that name neurons. It runs on a fixed step, so frame N depends only on N. The same script drives the laptop screen recording and the fallback headless render on Daytona or E2B.
- **Wasm finding:** as I read ui.web v0.0.23, it never paints image instances, so the page needs its own canvas under ui.web. The web build is a stretch goal, and shot 6 is cut if it slips.
- **Day-1 spikes:** S1 lavapipe headless ui on Daytona, S2 npz and parquet reading, S3 splat at the target fps. Each has pass and fail criteria and a fallback. Days 2-13 are planned, day 14 is buffer.

## Open questions for the owner

1. What licence for blood-neurons? MIT matches upstream.
2. May I install wgpu-native v29 under `~/.local` on the laptop? The window half of spike S3 and the on-screen recording need it.
3. Should the web build be part of v1 (days 10-11), or come after the video?
4. Which take is primary? The on-screen laptop take shows 720p upscaled to a 1080p window (laptop screen resolution not checked). The headless take renders true 1080p, but only if lavapipe passes.
5. Publish targets: GitHub under NovusEdge, the full pack as a release asset, and the web page on Cloudflare Pages?
6. Should we tell lyramakesmusic and bubskee before posting?
