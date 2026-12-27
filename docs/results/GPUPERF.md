# GPUPERF: the native GPU frame

Status: done, except the laptop timing, which is the owner's. Base `3843bdc`, sandbox `nx-gpuperf` (4 vCPU quota, lavapipe), Blood 0.0.24. `sh scripts/check.sh` exits 0 with Chromium installed: 243 Blood tests, 191 pytest, `web e2e ok`, `golden flythrough: same frames`.

The 16.6 ms target is unverified: lavapipe runs the shaders on the CPU, so only the laptop can say.

## What changed

| Change | Where |
|---|---|
| `--bench` splits the GPU path into plan and count, upload, submit and wait | `apps/native/main.blood`, `Renderer.times` |
| Two readback buffers: a draw shows the image of the draw before it and does not wait for its own | `pkg/gpu/gpu.blood`, `nx_gpu.c` |
| The GPU pass honours `Look.lod` and `max_points`: far blocks are drawn from their baked images, and their class 0 points are not drawn | `pkg/render/export.blood`, `image_vs`/`image_fs` in `points.wgsl` |
| The window bakes images over several frames, after the frame that rebuilt | `nx.app.start_scene`, `Scene.bake_next` |

- **Which blocks are images** is decided by the CPU renderer's own code (`plan_lod`, the exposure count and the gains), so the two cannot differ on the rule. Only the sampling is repeated, in the shader.
- **The lag** is one draw. When nothing else changes, the next turn of the window loop fetches the newest image, and hover picks against the image on screen. The first draw, and the first after a resize, wait for their own image.
- **Points over an image** (search hits, highlights, hover, selection) are appended to the instance buffer a second time, so that a block drawn as an image can draw them without its other points.
- **Baking** takes one block at least and then stops after 4 ms of a frame. Until all blocks are baked every point is drawn as a point, in both renderers, and the images arrive together.
- **Takes, video and goldens** still bake in one go on the CPU renderer. The level-of-detail rule and its output are unchanged: the golden hashes match.

## Crowd count

It stays on the CPU and counts every drawn point. Image blocks are skipped, so a home view counts far fewer than 294,912, and with the double buffering the count overlaps the GPU's work instead of adding to it. It measured 1.7 ms p50 in the sandbox, plan and quads included. The `gpu plan+count` line says what it costs on the laptop.

## Bench lines

```
image bake       : frames that baked, and for how long
splat            : the whole of the four below, on the GPU
  gpu plan+count : level-of-detail plan, crowd count, image quads (CPU)
  gpu upload     : points and texels when changed, uniforms, lines, quads
  gpu submit     : encoding and queue submit
  gpu wait       : waiting for the previous frame's image and copying it out
```

The `map chunks` line now ends with the most layers any frame drew as images.

## Sandbox timings, relative only

`--bench 600`, flythrough, 1280x720 (map 940x672), real pack, headless. p50 ms, before (`3843bdc`) then after:

| | GPU (lavapipe) before | after | CPU before | after |
|---|---|---|---|---|
| splat | 178.0 | 54.5 | 15.3 | 14.3 |
| splat, home band | 201.0 | 31.2 | 7.2 | 6.1 |
| splat, mid band | 180.4 | 56.9 | 16.3 | 15.0 |
| splat, near band | 145.6 | 49.3 | 14.3 | 12.6 |
| whole frame | 187.9 | 60.4 | 23.9 | 20.1 |
| scene rebuild (3 frames) | 37.6 | 7.3 | 38.5 | 9.3 |
| image bake (per baking frame) | in the rebuild | 4.3 | in the rebuild | 4.4 |

On lavapipe `gpu submit` holds most of the time (52 ms) because the software driver does the vertex work there, and `gpu wait` is 0.25 ms. A hardware driver should show a short submit and the GPU's time in `wait`, or none of it when the CPU is the slower side.

## Laptop bench (owner)

```sh
cd /home/novusedge/Projects/blood-neurons/out/native-gpuperf
./nx-native --pack ../native/qwen3.5-4b/bf16-v2 --take flythrough.json --renderer gpu --bench 600 --size 1280x720
./nx-native --pack ../native/qwen3.5-4b/bf16-v2 --take flythrough.json --renderer cpu --bench 600 --size 1280x720
./nx-native --pack ../native/qwen3.5-4b/bf16-v2 --renderer gpu --hud
```

Binary SHA-256 `b6f5104f1b54fe1656ee4892312755bd6263298fea5154e3b0fbe31e66b45cad`. The third command is for looking: the image should settle on the camera when a drag stops, and far layers should not visibly switch.

## Not done

- A rebuild still stalls for its non-bake part (7 to 9 ms in the sandbox, so likely 15 to 25 ms on the laptop): 295k points are pushed and coloured on one thread.
- The hover pick is still one thread over every point (2.4 to 5.6 ms in `GPU.md`), and is in no bench line.
- After a rebuild the CPU window draws all points for a few frames, past the point cap.
- The async path has not run beside `ui` on real hardware or Wayland.
