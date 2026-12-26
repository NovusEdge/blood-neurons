# Plan for milestones 0 and 1: result

Plan: `docs/superpowers/plans/2026-12-26-neuron-explorer-m0-m1.md` (committed, not pushed).

## What the plan does

**M0, foundations (2 waves plus a review):**
- T1: scaffold, Blood pinned at 0.0.23, Daytona sandbox image and helper scripts.
- T2 to T5: four byte-level specs, each with Python reference code and fixtures: model descriptor, engine API with recordings, canonical dataset, app pack plus a non-Blood validator.
- T6: `ui.web` spike (map canvas at a `View.surface` slot, JS range-fetch bridge, Playwright smoke).
- T7: native `replace_image` spike (timings, headless readback).
- R0: one Opus review sweep.

**M1, the map (6 waves plus a review):**
- A0: shared byte helpers.
- A1 to A6: catalog and upstream importer (Python), descriptor and safetensors in Blood, pack library, deterministic integer CPU splat, engine messages with the recorded engine, bridge storage with range hardening.
- B1 to B5: packer, app core (command layer, platform requests, verified loading, cache policy, recorded engine link), search, real dataset run.
- C1 to C3: scene and views, command JSON and fixed-step take replay, real pack build with registry and NOTICE.
- D1, D2: native and web hosts.
- E1: frame budget, golden flythrough, first video, exit evidence.
- R1: one Opus review sweep.

Every task lists exact files, the interfaces it consumes and produces, failing tests first (property tests, golden frames, fixture packs built by the Python reference), the sandbox commands with expected output, and a `git commit -s`. Builds, tests, data conversion and browser tests all run in the Daytona sandbox. Nothing heavy runs on the laptop.

## Execution method (owner's choice)

- **Subagent-driven (recommended):** Sonnet subagents build each wave's tasks in parallel worktrees. One Opus sweep runs per milestone, with no per-task review gates (your standing rule).
- **Native:** one session builds every task in order.

Subagent-driven fits this plan: about 25 tasks, waves of up to six with disjoint files, and the plan fixes the interfaces between them.

## Spikes (Blood API questions, each with a fallback in the plan)

- **T6, `ui.web`:**
  - Q1: an app cannot reach its own exports without patching. Expected answer is no, so ui.web gets two hooks.
  - Q2: surface rect and DPR.
  - Q3: canvas stacking.
  - Q4: pointer input on a `View.surface`.
  - Q5: whether a `cmds.after` timer wakes the host during a fetch.
  - Q6: whether Range requests work through the Daytona preview URL.
- **T7, native:**
  - Q1: `replace_image` cost at 720p and 1080p.
  - Q2: headless composited frames with `read_pixels` under lavapipe.
  - Q3: whether the sandbox-built binary runs on the Arch laptop.
  - Q4: pointer input on the image node.
- **Checked inside tasks:**
  - D1: whether `std` has an HTTP client for remote packs on native. If not, native opens local packs only (see the questions below).
  - E1: whether the `par_for_chunks_mut` closure capture rule allows a parallel splat. The fallback is spawn and join.
  - A3: the name of the zstd one-shot API.
  - A0: the `f32` bit-cast names.
  - C1: `ui.View` names and the test-tree helper.

## Questions for the owner

1. **Laptop runs.** T7 and D1 build tarballs into `out/native/`. You run two commands, which the plan writes out. This answers T7 Q1 and Q3 and gives the real frame-budget number.
2. **Hosting.** Where do the canonical dataset (Hugging Face, under your account?) and the app pack (which CDN?) get published? Until you decide, the web build serves the pack from the sandbox.
3. **Upstream issue.** May we file a Blood issue asking for the two `ui.web` host hooks? The draft text goes in the T6 spike report.
4. **Native remote packs** (only if D1 finds no HTTP client in `std`): should we write a small Blood HTTP client, or download packs with a CLI step?
5. **Repo licence.** This is still open. C3 writes a NOTICE for the data sources either way.
6. **Web point budget and WebGPU.** If E1 shows the CPU splat misses the web frame budget at 150k points, is a WebGPU point renderer acceptable? This is the spec's open question.

## Choices made in the plan that the spec left open

- **Encodings and hashes:** MessagePack for engine messages (CBOR and protobuf rejected) and SHA-256 for content hashes (BLAKE3 rejected because browsers and Python lack it built in).
- **Chunk layout:** a flat column layout for pack chunks (Arrow IPC per chunk rejected as too heavy per small chunk on web).
- **Dataset spec:** added as a fourth M0 spec (T4). The spec asks for byte-level formats and the importer and packer both need it.
- **Native spike in M0:** T7 runs next to the web spike. M0 and M1 each get one review sweep.
- **Map positions:** derived from upstream `map3d.js` geometry (cell / 95 on a 96 grid), so the map matches upstream positions.
- **Limits:** `pkg/app/limits.blood` holds the cache cap (512 MiB), point budgets (500k native, 150k web) and a 9M neuron cap. These move to the config file once its format is designed (still open, and planned as alongside work).
- **Registry:** a single-entry registry file (C3) carries "pick a model" for M1.
- **Take format:** `specs/take-format.md` (C2), which is the same command JSON the agent panel will use.
