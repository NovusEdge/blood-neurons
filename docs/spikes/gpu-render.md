# Spike: a GPU path for the neuron map

Question: how can the explorer draw its 295k points on the GPU, natively (Intel Iris Xe laptop) and in the browser, on Blood 0.0.24?

**Recommendation:** draw the points in our own offscreen `wgpu-native` pass, read the frame back and hand it to the existing `replace_image`. On web, draw them with WebGL2 on our own `#map` canvas. Neither needs a patch to `pkg/ui` or `ui.web`. The CPU renderer stays the reference for takes, video and goldens.

Paths below starting with `ui:` are in `~/.cache/blood/pkgs/84fe0229f1c499e7d82c6bcb2eace217255bcaef76dc6e74a8d611dbf3e2dd1f/`.

## Probe result

[`gpu-render-probe.c`](gpu-render-probe.c) ran on the laptop itself (Iris Xe, Mesa 26.3.3, `/usr/lib/libwgpu_native.so`), not in Daytona, because a sandbox only has lavapipe and cannot measure this GPU. It draws 294,912 instanced quads at 940x676 (the laptop's map slot) and copies the result back to CPU memory. 300 frames per mode, load average about 4 on 8 threads.

| Mode | Submit to CPU copy, p50 | p95 |
|---|---|---|
| Additive glow into `rgba16float`, then a tonemap pass | 5.32 ms | 7.29 ms |
| Lit sphere impostors with depth test | 6.40 ms | 10.36 ms |

Both images showed the 32 layers. The CPU splat on the same machine is 44 ms p50, 72 ms p95 (owner bench, `progress.md`).

The probe leaves out lines, per-point colour and size, and near views where spheres cover many pixels. It draws fixed 6 px quads. It does not include `replace_image`, present, or `ui` drawing on its own device at the same time.

## The scene rebuild has to be fixed either way

The laptop bench also spends 11.9 ms p50 (21.7 p95) in scene build, on 519 of 600 frames. `State.move_camera` bumps `rev` (`pkg/app/command.blood`), and `build_scene` rebuilds every point whenever `rev` moves (`pkg/app/scene.blood`), although `add_neurons`, `add_cells` and `add_links` never read the camera. A separate revision for the points removes that cost on camera-only frames, for the CPU and GPU renderers alike.

| Laptop frame while the camera moves, p50 | Today | GPU path only | GPU path and split revision |
|---|---|---|---|
| Scene build | 11.9 | 11.9 | ~0 |
| Draw | 44.0 | 5.3 to 6.4 | 5.3 to 6.4 |
| Upload and present (upload measured, present from the sandbox) | ~3 | ~3 | ~3 |
| Total, against 16.6 ms | 57.2 (measured) | ~21 (*est.*) | ~9 (*est.*) |

## 1. What GPU access `pkg/ui` 0.0.24 gives an app

None that fits a point cloud. An app submits `ui` primitives, which the host draws with its own fixed pipelines (`ui:linux/wgpu_linux.c:392-397`).

| Route | State on Linux | Evidence |
|---|---|---|
| Own vertex or instance buffer | No API | pipelines and buffers are private to `wgpu_linux.c` |
| Custom WGSL | No. 0.0.24 has the `QUAD_MATERIAL_BASE` constants but `PaintRect` has no `material` field, and only the Mac shell registers shaders | `ui:gpu/abi.blood:205-208`, `ui:gpu/paint_rect.blood:11-19`, `ui:mac/shell_mac.m:4750` |
| Shader reload | Stub returning 0 | `ui:linux/shell_linux.c:1507`, `:1890` |
| Own GPU texture in an external slot | Stubs; `bind_external` is a Mac unsafe service | `ui:window/shell.blood:1029-1038`, `ui:linux/shell_linux.c:1867`, upstream [#420](https://github.com/anomalyco/blood/issues/420) |
| `pkg/gpu` | A service interface and a simulator, no backend | upstream `pkg/gpu/README.md`: "Backend drivers ... stay outside this package" |
| CPU pixels | `replace_image`, a new texture each call | `ui:linux/wgpu_linux.c:589-629` |

### Primitives are capped far below the point count

| Primitive per frame | Cap | Line |
|---|---|---|
| Quads (rects, circles) | 4,096 | `ui:linux/wgpu_linux.c:43` |
| Triangles (`View.tris`) | 4,096 | `:44` |
| Canvas strokes | 4,096 | `:45` |
| Image instances | 1,024 | `:49` |

Quads past the cap are dropped with no error (`ui:linux/wgpu_linux.c:876-879`, `ui:ui_clips.h:206`). One circle per neuron after culling would show at most about 1.4% of the map, minus the quads the panels use, so it is not a fallback. Level of detail has to happen in our renderer, ahead of the image.

## 2. Web

`ui.web` draws with WebGPU when `navigator.gpu` gives an adapter and with Canvas 2D otherwise (`ui:web/js/render.js:508-690`). Its WebGPU path has a quad pipeline only; it never draws triangles or images (upstream [#2360](https://github.com/anomalyco/blood/issues/2360), and [#4572](https://github.com/anomalyco/blood/issues/4572) asks for a WebGL2 backend).

That does not matter for the map, which is already our own canvas: `web/map_canvas.js` blits the CPU frame to a sibling of `#surface`. A GPU point pass goes there, with no change to `web/vendor/ui-web.patch`.

The split that keeps app logic out of JS:

- Blood owns the data. It writes one typed buffer of world position, colour and size per point (uploaded when the points change), and the camera matrix, look and lines per frame.
- JS uploads the buffers and issues the draw calls. The shader projects, shades and tonemaps.
- Picking, selection, level of detail and the point cap stay in Blood.

Handing JS already projected points would keep projection in Blood, but then the CPU projects and copies 295k points on every camera frame, on one wasm thread.

The shader is rendering code outside Blood. Spec section 12 ("WebGPU on web") leaves this to the owner, so it needs a yes. WebGL2 over WebGPU: it also runs in browsers with no WebGPU adapter, such as the headless Chrome our e2e uses (`docs/spikes/ui-web.md`), and instanced quads with float blending (`EXT_color_buffer_float`) cover what we draw. Neither WebGL2 timing nor that extension in the headless Chrome was checked.

## 3. Upstream plans

I found no planned custom-shader or app-drawn GPU API with a PR behind it, searching issues and PRs of `anomalyco/blood` on 2026-12-27 (discussions are off).

| Item | State | What it would give |
|---|---|---|
| [#420](https://github.com/anomalyco/blood/issues/420) Linux external texture | open since 0.0.19, one user comment | our texture shown with no readback |
| [#3342](https://github.com/anomalyco/blood/issues/3342) Linux `PaintRect.material` | open | a fragment shader on up to 8 rects, with no point buffer |
| [#7764](https://github.com/anomalyco/blood/issues/7764) `Window.register_material` | open, macOS | nothing on Linux |
| [#7992](https://github.com/anomalyco/blood/issues/7992) `pkg/gpu` Linux hooks | open question | a compute and graphics backend, if ever |
| [#505](https://github.com/anomalyco/blood/issues/505) effects over a subtree | open | not our case |

## 4. Options

| Option | Work | Risk | Cost to us | Goldens |
|---|---|---|---|---|
| (a) `ui` primitives only | small | fails: 4,096 quad cap | no usable map | n/a |
| (a') CPU renderer with level of detail and a point cap | medium, already planned | a near view can still miss budget | fewer points on screen than the pack holds | stay bit-identical for a given LOD rule; re-recorded once when the rule lands |
| **(b1) own offscreen `wgpu` pass and readback, WebGL2 on `#map`** | medium: about 400 lines of C and WGSL, about 250 of JS and GLSL, a Blood binding | two shader copies to keep alike; second `WGPUDevice` in the process is untested next to `ui`'s | a C FFI in our package; goldens do not cover the GPU image | stay, CPU is the reference |
| (b2) vendor `pkg/ui`, add the #420 binding, draw on `ui`'s device | medium plus vendoring | re-patch on every Blood bump | we own a fork of the native toolkit; saves the readback and the 1.2 ms upload | stay |
| (b3) vendor `pkg/ui` with a point pipeline inside it | large | largest patch, same re-patch cost | same, and the shader cannot be upstreamed as a general feature | stay |
| (c) file or follow upstream and wait | none | no date | the budget stays missed | stay |

A custom WGSL material patched into Linux was also considered and does not work: a fragment shader on 8 rects cannot read 295k points.

### Golden replays under a GPU path

GPU output is not expected to be bit-identical across drivers or machines, so the GPU renderer is for the live window only:

- `--take`, `--bench` with goldens, video and `scripts/check.sh` keep calling the CPU `render`. `replay/golden/flythrough.native.sha256` is unaffected.
- A video will look slightly different from the live window. One test should render a fixed scene both ways and fail on a mean pixel difference over a tolerance, which catches a wrong camera matrix, colour space or tonemap in either shader.
- `--bench` needs a flag to time the GPU path.

### Work (b1) also has to cover

- **Picking.** `pick` reads the CPU frame's projection and disc buffers (`pkg/render/pick.blood`). Either the GPU pass writes point ids into a second `r32uint` target and reads back a small square at the pointer, or Blood projects on hover only. The id target is the better fit, since it matches what is on screen.
- **Fallback.** With no adapter or a failed device, the window uses the CPU renderer.
- **Sandbox.** The C file builds against the headers `sandbox/toolchain.sh` already installs; under lavapipe it runs but says nothing about speed.

## Why b1

It reaches the budget on the laptop's GPU without owning a fork. The readback it pays for is inside the measured 5 to 6 ms. b2 is the next step only if the readback and upload show up as the thing keeping a real frame over 16.6 ms, and it can reuse the same pass and shaders.

Order: split the point revision from the camera revision first (small, helps the CPU renderer today), then the native pass, then WebGL2. Level of detail and the point cap are still wanted for machines with no usable GPU.

The cheaper choice is (a') alone, with no GPU code. It does not show all neurons at once within budget on this laptop unless level of detail replaces most of them.

## Draft upstream comment on #420, for the owner to approve

Not posted. It is a comment because #420 already asks for the binding we would use.

> We'd use this too, I'm drawing about 295k points for a neuron map and since there's no way to hand ui a texture on Linux I'm going to render them on a second wgpu device, read the frame back and upload it again with `replace_image`. On an Iris Xe that pass plus the readback takes about 5 ms at 940x676 so it works, but I'm guessing that sharing ui's device with something like the `blood_linux_gpu` and `set_external_texture` pair above would let us drop the copies.
