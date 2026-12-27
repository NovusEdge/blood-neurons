# LOD: far layers as images, a point cap, and no rebuild on hover

Status: done with concerns. Base `c847074`, sandbox `nx-lod` (4 vCPU quota, lavapipe, shared host at load 23-39), Blood 0.0.24. `sh scripts/check.sh` exits 0 with Chromium installed: 234 Blood tests, 191 pytest, `web e2e ok`, `golden flythrough: same frames`. The 16.6 ms target is not met in every band.

## Why half of interactive frames rebuilt

- Hover moved `scene_rev`, so every new neuron under the pointer rebuilt the whole scene.
- Hover also fetches vocabulary and detail chunks, and every chunk arrival rebuilt it again.

Hover and selection now repaint their points and lines in place (`State.focus_rev`). Vocabulary, index and failed-chunk arrivals only move `rev`. So do all settings except the brightness floor, which is baked into point colours. In the orbit bench, which hovers through takes, rebuilds fell from 141 of 600 frames to 1.

A rebuild now also bakes the layer images, so it costs 18-28 ms where it cost about 4 ms. It happens on pack load, search, mode, lens and floor changes.

## What is drawn

- A loaded layer is baked into a mip chain of colour sums, one texel per neuron at level 0 (`pkg/render/lod.blood`).
- It is drawn as that image when its neurons are under 1.4 px apart at its nearest corner, and as points again at 1.7 px or more.
- It stays points when its neurons would be spheres, when it is seen nearly edge on, or when it crosses the near plane.
- Search hits, highlights, hover and selection are drawn as points over the image.
- Over `max_points`, the nearest layers stay points and the rest become images. Layers that cannot be images stay points regardless, so the cap can be exceeded close up.
- Picking projects the real points of an image layer under the pointer.
- The settings panel has a "Max points" slider (10k to 500k) and a "Far layers as images" button. Both are part of `SetLook`, so takes record them. Takes without the fields get the defaults.

Default cap: 100,000. Splat p50 on the flythrough and the orbit at 1280x720, images on:

| Cap | 30k | 50k | 100k | 150k | 300k |
|---|---|---|---|---|---|
| Splat p50 ms, flythrough / orbit | 16.3 / 17.5 | 13.0 / 13.0 | 11.8 / 10.7 | 13.3 / 13.8 | 13.5 / 15.1 |

A lower cap is slower because an image costs per pixel, and a near layer covers many pixels. These runs predate the SIMD sampling loop.

## How close the images are

Mean channel values of the same camera with images and with points (`lod:false`):

| View | Images r, g, b | Points r, g, b |
|---|---|---|
| Home | 7.16, 9.19, 11.75 | 7.16, 9.19, 11.79 |
| Switch distance | 2.31, 2.75, 3.22 | 2.33, 2.71, 3.22 |
| Near | 41.52, 56.87, 85.22 | 41.51, 56.86, 85.21 |

Each still has images on the left and points on the right. The switch still has whole frames on top and the sheets enlarged below: [home](lod-home.png), [near](lod-near.png), [switch](lod-switch.png). At the switch distance the brightest centre is slightly bluer with images. The points render has a faint grid texture that the image does not.

## Golden

With `lod:false` the new renderer matches the old golden on all 599 frames after the setting applies (frame 0 precedes it). With the default settings 505 of 600 frames differ, because far layers are images. The golden was regenerated once, and two runs of it are identical.

## Frame times

`--bench 600`, headless, median of three runs, whole frame p50 ms, before (`c847074`) then after:

| Take, window | All | Home | Mid | Near |
|---|---|---|---|---|
| Flythrough 1280x720 | 20.6 / **16.5** | 21.2 / **9.5** | 21.6 / **16.8** | 16.9 / **16.0** |
| Orbit 1280x720 | 22.3 / **16.3** | 21.5 / **7.4** | 25.1 / **19.8** | 19.1 / **16.1** |
| Orbit 1920x1080 | 24.5 / **18.1** | 22.5 / **9.2** | 27.1 / **22.0** | 22.9 / **18.6** |

`replay/orbit.json` is new: home, a layer and a neuron, orbiting, with a hover every second frame. The map is capped at 1280x720, so a 1920x1080 window renders about the same map (1280x688).

- p95 at 1280x720 improved (about 30 to 25 ms). At 1920x1080 it got worse, about 36 to 48 ms, mostly in "present and rest". The sandbox's CPU quota throttled a quarter of its periods (`cpu.stat`), which is the likely cause; I did not prove it.
- Mid views are the slowest. About half of the splat there is projection and binning on the calling thread; running them on the task pool is the next candidate.
- At 0.5 px spacing and below the image can be about 7% darker than the points.
- The web build passes the e2e; its frame time was not measured.

## On the laptop

```sh
cd /home/novusedge/Projects/blood-neurons/out/native-lod
./nx-native --pack ../native/qwen3.5-4b/bf16-v2 --take flythrough.json --bench 600 --size 1280x720
./nx-native --pack ../native/qwen3.5-4b/bf16-v2 --take orbit.json --bench 600 --size 1920x1080
./nx-native --pack ../native/qwen3.5-4b/bf16-v2 --hud
```

Binary SHA-256 `955f532f58cee1ee5efa77e2cabfd36a146691535de7ff827bc59a7e8148b63f`.

## For the GPU pass

`build_scene` can change `Scene.pts.color`, `.size`, `.look` and `Scene.lines` while `built_rev` stays the same. A GPU upload keyed only on `built_rev` misses the hover; key it on `State.rev`. `Look.lod`, `Look.max_points` and `Points`' baked images are read by the CPU renderer only.
