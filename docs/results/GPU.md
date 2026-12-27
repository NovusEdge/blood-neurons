# GPU: a native GPU point pass for the live window

Status: done, except the laptop timing, which is the owner's. Base `c847074` with `lod` (`7ae83ba`) merged in, sandbox `nx-gpun` (4 vCPU, 8 GB, lavapipe), Blood 0.0.24. `sh scripts/check.sh` exits 0 with Chromium installed: 240 Blood tests, 191 pytest, 12 bun, `web e2e ok`, `golden flythrough: same frames`. The parity frames and timings below were taken before the merge; with level of detail on, the CPU renderer now draws far layers as images and the GPU does not.

This is option b1 of `docs/spikes/gpu-render.md`, native half only.

## What was built

| Piece | Where |
|---|---|
| Package `nx.gpu` (FFI to `wgpu-native`) | `pkg/gpu/` |
| Shaders: sphere impostors, glow, lines, tonemap | `pkg/gpu/points.wgsl`, embedded with `#embed` |
| wgpu glue and readback | `pkg/gpu/nx_gpu.c` |
| Uniforms, crowd count, pick | `pkg/gpu/gpu.blood`, `view.blood` |
| `--renderer gpu\|cpu`, fallback, hover | `apps/native/` |

- With no `--renderer`, the window and `--bench` use a hardware adapter if there is one, else the CPU with one line on stderr. A software adapter (lavapipe) is used only with `--renderer gpu`.
- `--take` (without `--bench`) always uses the CPU renderer.
- A device error drops the GPU and continues on the CPU.
- Point instances (16 bytes each) are uploaded when `(Scene.built_rev, State.focus_rev)` changes, so a hover or selection sends all of them again and a camera move writes only a 112 byte uniform.
- Links are drawn in the same pass, with the CPU renderer's Wu weights. Highlights and hits are point colours and need nothing extra.
- No new dependency. It links `libwgpu_native`, which `pkg/ui` already needs.

## Parity

![CPU left, GPU right](gpu-vs-cpu.png)

Four frames of the flythrough on the real pack (`bf16-v2`), 1280x720, CPU left, GPU (lavapipe) right. Mean channel difference over lit pixels, out of 255:

| Frame | View | Difference |
|---|---|---|
| 30 | home | 0.24 |
| 130 | one layer | 0.01 |
| 330 | spheres | 0.004 |
| 599 | near, 55 links | 0.004 |

A test draws a synthetic cloud with two links in all three styles at two distances and fails above 2.0.

## The crowd count stays on the CPU

`pkg/render` sizes spheres and dims glow from a count over every visible point. A first version estimated it from every ninth point: sphere sizes at frame 599 came out visibly smaller (difference 15.9), because a few near spheres carry most of the area. It now counts every point, split over the task pool: 3.1 ms for 294,912 points on the sandbox's 4 vCPU.

## Costs to watch on the laptop

| Cost | Sandbox | When |
|---|---|---|
| Crowd count | 3.1 ms | every frame that redraws |
| Hover pick (one thread) | 2.4 to 5.6 ms | each repick, including camera moves with the pointer on the map |
| Vertex work | not measurable on lavapipe | every point goes through both the sphere and the glow pipeline |

The spike's 5 to 6 ms figure covered one pass and no crowd count, so expect the `splat` line to be higher than that. If it is too high, the crowd count and the pick can move to compute shaders.

Lavapipe's own figure (`splat` p50 182 ms, against 21 ms for the CPU renderer) says nothing about a real GPU.

## Laptop timing (owner)

```sh
cd /home/novusedge/Projects/blood-neurons/out/native-gpu
./nx-native --pack ../native/qwen3.5-4b/bf16-v2 --take flythrough.json --renderer gpu --bench 600 --size 1280x720
./nx-native --pack ../native/qwen3.5-4b/bf16-v2 --take flythrough.json --renderer cpu --bench 600 --size 1280x720
```

The first line should print `renderer: gpu (...Iris...)`, and the summary ends `drawn by the gpu`. The draw and readback time is the `splat` line.

## Run in the sandbox

- `--bench 30 --renderer gpu` in a window under `xvfb-run`: ran, so a second `WGPUDevice` beside `ui`'s works on lavapipe. It has not run beside `ui` on real hardware, or on Wayland.
- No `--renderer`: prints `renderer: no GPU adapter, using the CPU`.
- With no Vulkan driver at all, `ui` itself cannot open, before this renderer matters.

## With level of detail

Merged with `lod` (`7ae83ba`, see `LOD.md`).

- The GPU draws every point one by one. `Look.lod`, `Look.max_points` and the baked layer images are read by the CPU renderer only, so the "Max points" slider and the "Far layers as images" button do nothing in a GPU window, where far layers look as they do with images off.
- A rebuild still bakes the images, which the GPU path does not use (`LOD.md` puts a rebuild at 18 to 28 ms).
- `pkg/gpu/view.blood` and `points.wgsl` repeat the constants and size rules of `pkg/render` (`splat.blood`, `camera.blood`, `pick.blood`). A change there has to be made here. The parity test catches it for the three styles.
- `blood test` caches verdicts without seeing `points.wgsl`: after a shader-only edit, run `BLOOD_NO_VERDICT_CACHE=1 blood test nx.gpu`.

## Not done

- The web WebGL2 half waits for the owner's decision.
- `NOTICE` still does not list `wgpu-native` (noted in R1-fix).
