# A4p: splat renderer speed pass

Status: done. At 294,912 points one thread takes p50 12.4 ms (was 32.7). The splat stage is 6.4 ms against a 6 ms budget. `sh scripts/check.sh` exits 0 in sandbox `nx-a4p`, and the golden hash is unchanged.

## Changes, in the order measured

Splat stage p50 at 294,912 points. Each step was one run, so differences under about 0.3 ms are within run-to-run noise.

| Change | Splat | Effect |
|---|---|---|
| Base (`1b5cfa0`) | 26.2 ms | |
| Wrapping arithmetic in the per-tap loop | 25.0 ms | -1.2 |
| `u32` accumulator with 4 lanes per pixel, `u32x8` per 2 taps, divide replaced by add and shift | 11.8 ms | -13.2 |
| Constant kernel extents for whole kernels, so the loops unroll | 8.7 ms | -3.1 |
| `u16` accumulator with saturating add, `u16x16` per 4 taps, kernel rows zero-padded to 4 or 8 taps | 7.1 ms | -1.6 |
| Each kernel row sliced once, so bounds are checked per row | 6.7 ms | -0.4 |

The accumulator clear went from about 0.18 ms to 0.09 ms and tonemap from 1.5 ms to 1.2 ms, both because a pixel is now 8 bytes instead of 12.

Why the output is unchanged:

- The tonemap table is indexed by `min(sum, 4095)`, so a sum that saturates at 65,535 reads 255, as the unbounded sum would. Saturating adds of non-negative values give `min(total, 65535)` in any order.
- `(t + (t >> 8)) >> 8` with `t = value * weight + 128` equals `(value * weight + 127) / 255` for values and weights up to 255, and every step fits `u16`.

Also tried and dropped:

- `u32` band division in `bin`: about 0.1 ms, too small to keep.
- Sorting each band's ids by screen row before the splat, for cache locality: splat rose from 6.4 to 9.8 ms. It also makes the per-point attribute loads random, so this does not show that spatial order is useless.

## Timing

Release build, one thread, Daytona sandbox (AMD EPYC 9254, default `x86-64-v3`), 1280 x 720, 60 frames, A4's cloud and camera. Base and new were run three times each, interleaved; each figure is the median of the three runs, in ms.

| Points | Base p50 | Base p95 | New p50 | New p95 |
|---|---|---|---|---|
| 150,000 | 17.6 | 19.2 | 6.9 | 7.4 |
| 294,912 | 32.7 | 34.4 | 12.4 | 15.8 |
| 500,000 | 54.3 | 60.7 | 19.7 | 24.2 |

Stage p50:

| Points | Version | Project | Bin | Clear | Splat | Tonemap |
|---|---|---|---|---|---|---|
| 150,000 | base | 1.07 | 1.21 | 0.13 | 13.49 | 1.50 |
| 150,000 | new | 1.08 | 1.22 | 0.08 | 3.43 | 1.17 |
| 294,912 | base | 2.13 | 2.39 | 0.18 | 26.70 | 1.51 |
| 294,912 | new | 2.11 | 2.39 | 0.09 | 6.40 | 1.16 |
| 500,000 | base | 3.61 | 4.05 | 0.20 | 45.65 | 1.51 |
| 500,000 | new | 3.59 | 4.04 | 0.13 | 11.14 | 1.17 |

The benchmark was a temporary `test "zz timing"` in `pkg/render`, not committed: 60 `render` calls for the total, then 60 passes calling `project`, `bin`, the clear, `splat_band` per 60-row band and `tonemap` with `std.perf.now_ns` around each. A release test prints only its failure label, so it reported through `std.test.fail_msg`.

## Against the budget (spec section 4, 294,912 points)

| Stage | Budget | Now |
|---|---|---|
| Project | 3.0 ms | 2.1 ms |
| Bin | 1.0 ms | 2.4 ms |
| Splat and clear | 6.0 ms | 6.5 ms |
| Lines and tonemap (no lines in the benchmark) | 1.5 ms | 1.2 ms |
| Total | 11.5 ms | 12.4 ms |

The budget is for the laptop (i7-1165G7, 4 cores). Nothing here was measured on it.

## Left, and the likely next lever

- **`bin` is the stage furthest over**, by 1.4 ms. It makes two passes over all points and computes each point's band span in both, with two divisions and two bounds-checked loads each time. Computing the span once, in `project`, is the first thing to try (not measured).
- **E1's parallel bands** are the larger lever for the splat and tonemap. `splat_band` still writes only its own rows.
- In the splat, the remaining cost is per point (loads, clipping, building the 16-lane colour) and accumulator cache misses; the split between them was not profiled.

## Tests added

- `a clipped kernel is a window of the unclipped one`: every size class across the left and right edges and both band edges, against the same kernel drawn with room on all sides. It covers the scalar edge path against the padded vector path.
- `sums past 16 bits stay white`: 258 full hits plus a line through them. It fails if either the splat or the line adds wrap or trap.
