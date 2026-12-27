# R1-fix: the fix wave for the milestone 1 review

Status: done. Base `1be77ac`, sandbox `nx-r1fix` (4 vCPU, 8 GB), Blood 0.0.24. `sh scripts/check.sh` exits 0: 229 Blood tests, 191 pytest, 12 bun, `web e2e ok` (Chromium installed in the sandbox, so the new step ran) and `golden flythrough: same frames` on the new pack. All findings held when checked against the code.

## Findings

| # | What was done | Commit |
|---|---|---|
| I1 | `State.scene_rev` moves only with what `build_scene` reads. `Scene.block_points` holds each block's point range | `500a819` |
| I2 | Both hosts re-pick hover when the camera or frame size changes. The web test zooms with the wheel, then clicks | `500a819`, `1ddcd0f` |
| I3 | Index blocks close at 512 KiB; `index.firsts` in the manifest; `nx.pack` version 2, `min_reader` 2; spec and both readers updated; `--index-bytes` replaces `--index-block` | `500a819` |
| I4 | Blood's MIT notice in `NOTICE` and `web/vendor/ui-web/LICENSE`, both shipped with the site; About block in the settings flyout; four-second credit card at the end of rendered videos; data credits in the README. `pkg/ui` bundles no fonts | `3b630bb` |
| M1 | Search ranks from the loaded blocks in place | `500a819` |
| M2 | `Camera.lerp` turns the short way, and the flight's end test compares the wrapped difference. Golden frames unchanged | `500a819`, `3b630bb` |
| M3 | `decode_chunk` and `Chunk`'s fields are package private | `500a819` |
| M4 | `nx.pack.map_blocks` is the one block list, used by the app, the packer and `from_chunk` | `500a819` |
| M5 | Comment says 16 rows | `500a819` |
| M6 | Recorded in docket as a performance exception; the annotations stay | `3b630bb` |
| M7 | `nx.app.bench_step` applies the take for both hosts, through `nx_bench_load` and `nx_bench_step` on the web | `a163e89` |
| M8 | Both exceptions documented on `to_commands` | `a163e89` |
| M9 | Preview URL removed from D2.md and TOPBAR.md; no other hit in the tree | `3b630bb` |

## Deferred items marked "must fix"

| Item | What was done |
|---|---|
| `web_e2e` in `check.sh` | Runs on the fixture pack on port 8099 where Chromium is installed, else skips. `web-serve.sh` now keeps one caddy per port, so the gate does not stop a running preview |
| Licence notices untested in the packer | One test: the manifest carries every source line, the dataset's licence texts and the `--notice` files |
| Kind-less `neuron_id` | Deleted |
| Trivial tests | The six R1 lists are deleted, and `tonemap_monotonic`, which only served one of them |

## Measurements

Scene build, `nx-native --bench 600 --size 1280x720` on the real pack, headless, three runs each:

| | Frames that rebuilt | Scene build p50 / p95 ms | Whole frame p50 / p95 ms |
|---|---|---|---|
| Before (`1be77ac`) | 520 of 600 | 4.3-4.5 / 7.2-7.4 | 24.1-25.0 / 32.8-37.4 |
| After | 4 of 600 | 0.00 / 0.00 | 20.7-21.4 / 27.4-30.6 |

A rebuild still costs 4-5 ms. These figures were taken before the last change to the hosts, which does not run in a bench with no pointer.

Web search for `" the"`, empty cache, server on localhost (`nx_tools.web_bench`):

| | Requests | Bytes | Largest | Enter to first result |
|---|---|---|---|---|
| Before (E1, same pack data and script) | 66 | 106,133,464 | 24,586,355 | 1.67-1.69 s |
| After | 255 | 65,119,690 | 350,336 | 1.95-2.00 s |

On localhost the extra requests make it about 0.3 s slower. At 50 Mbit/s the transfer alone falls from about 17 s to about 10 s.

Web bench at 150,000 points, `nx_render` p50 / p95: 29.7 / 41.5 ms (E1: 28.0 / 37.9, an earlier build on another sandbox).

## The pack

| | |
|---|---|
| Volume | `/data/packs/qwen3.5-4b/bf16-v2/` |
| Manifest SHA-256 | `dc3751e2132b2473c4de7971abebae345b106fbf8b72d75475beafceb958aef9` |
| Chunks | 4986 in 16 segments, 383,494,238 bytes stored (was 376,593,900) |
| Manifest size | 1,080,397 bytes (was 984,498) |
| Checks | two builds byte-identical; `validate_pack` passes; the volume copy matches |
| Laptop | `/home/novusedge/Projects/blood-neurons/out/native/qwen3.5-4b/bf16-v2/`, every segment matches the manifest |

`registry/registry.json` and `/data/packs/registry.json` point at `bf16-v2/`. The golden file's frame hashes did not change; only its manifest hash did. The old pack stays on the volume and on the laptop. Nothing was uploaded or published.

## Delivered

- Native: `out/native/nx-native` (SHA-256 `26e41e3c88dfd7c7...`) and `nx-native.tgz`, which now holds `NOTICE`, `LICENSE` and the version 2 tiny pack. On the laptop the binary reproduces all 600 golden frames from the new pack. This binary does not open version 1 packs.
- The nx-d2 preview (URL given to the owner directly) serves this branch from `/work/wt/r1fix` with a local copy of the new pack.

## Not done, and notes

- A token whose own posting list passed 24 MiB stored would still be refused by the packer. The largest today is about a tenth of that.
- Hover is re-picked at the last pointer position the map saw, so after a keyboard pan with the pointer on a panel, a tooltip can appear where the pointer was. There is no leave event to clear it.
- A press dragged off the rail onto the flyout still updates the hover under it, as RAIL.md records.
- The native binary also links wgpu-native, which `NOTICE` does not list. R1 did not raise it.
- The URL removed from D2.md is still in the public git history.
