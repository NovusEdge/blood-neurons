# Spike: native image plane

`apps/native` fills a CPU buffer each turn, uploads it with `Window.replace_image` and shows it with `v.image`. Measured 2026-12-26 in a Daytona sandbox (AMD EPYC 9354P host, 4 vCPU, lavapipe), Blood 0.0.23, wgpu-native 29.0.1.1, `--release`. The laptop run has not happened yet.

## Answers

| Question | Answer |
|---|---|
| Q1 `replace_image` cost | Sandbox figures below. Laptop (the 2.5 ms p95 budget at 720p): waiting for the owner's run |
| Q2 headless composited frames and `read_pixels` | Pass at 720p: every pixel equals the uploaded buffer. At 1080p 660 of 2,073,600 pixels (0.03%) differ by 1 in one channel, so D1 frame hashes and E1 goldens hash the CPU map frame and never the composited `read_pixels` frame, which is for video only |
| Q3 does the sandbox binary run on the Arch laptop | Waiting for the owner's run. It needs glibc 2.38 (laptop: 2.44), and every `NEEDED` library is present in `/usr/lib` |
| Q4 pointer move, drag and wheel on the image node | Yes for events posted with `Window.post_event` headless: move, drag start, move and end, and wheel all arrive with window coordinates. No rect overlay is needed. Real pointer input: owner's run |

## Upload cost under lavapipe

Microseconds around `replace_image` alone.

| Size | Run | p50 | p95 | max |
|---|---|---|---|---|
| 1280x720 | 300 frames, about 2 s idle between frames | 698 | 1036 | 4074 |
| 1280x720 | three runs of 600 frames, back to back | 2341 to 2458 | 3316 to 3405 | 32152 |
| 1920x1080 | 300 frames, about 2 s idle between frames | 1160 | 1992 | 6822 |
| 1920x1080 | three runs of 600 frames, back to back | 3255 to 3959 | 6293 to 6646 | 38220 |

lavapipe renders on the same CPU cores, so back-to-back frames contend with the previous frame's rendering. These figures say nothing firm about the Iris Xe.

The Linux backend creates a new texture and bind group on every upload (`ui_gpu_upload_image` in `pkg/ui/linux/wgpu_linux.c`), and the timing includes that. It does not include the GPU executing the copy.

## Findings for D1

- **`Runner.next` blocks after presenting.** It polls for events for up to `idle_wait_ms`, 60 s by default (headless returned after about 2 s), and `invalidate` before the call does not shorten that. The spike sets `set_idle_wait_ms(16)` for a live window and 0 headless.
- **Headless needs `BackingScale.Scale1x`** for `read_pixels` to be `w * h * 4` bytes; the default is 2x.
- **`ui` as a `source: .Blood` dep does not compile on Linux as shipped.** Blood builds an external package's C with `-fno-gnu-inline-asm`, and `pkg/ui/linux` records its libraries with `__asm__`. `scripts/native-cc.sh` (used as `BLOOD_CC`) flips that one flag. In-tree builds such as `ui.smoke` are not affected, so this looks like an upstream bug.
- **Headers must be in a system directory.** Blood refuses an external package's include from `/opt/wgpu-native`. `scripts/native-build.sh` installs headers and library under `/usr/local` when neither `/usr` nor `/usr/local` has them.
- **Tests that link `ui` need the same wrapper**, so `blood test` in `scripts/check.sh` would fail on them. The pure functions and their tests live in `apps/frame` (`nx.frame`), which has no `ui` dep.
