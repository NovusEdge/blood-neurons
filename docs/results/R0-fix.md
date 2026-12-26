# R0 fix wave

All 7 important and 22 minor findings of `docs/results/R0.md` are fixed, none skipped. `scripts/check.sh` exits 0 on the final tree.

## Commits

| Short | Commit |
|---|---|
| `fb48c52` | R0 review, unchanged |
| `0edd6a1` | build: image, gate, sandbox context |
| `09778a9` | spec(descriptor) |
| `6588182` | spec(dataset) |
| `fe98174` | spec(pack) |
| `1b62899` | spec(engine) |
| `0c5c561` | tests and code hygiene |
| `69ba256` | M1 plan text |

## Findings

| Id | Status | Commit | Note |
|---|---|---|---|
| I1 | fixed | `fe98174`, `6588182`, `69ba256` | Link rule in `pack-format.md`; one row per pair per kind in `dataset.md`. The check compares all link shards together, not each shard alone, because a reversed pair usually sits in two shards. |
| I2 | fixed | `fe98174`, `69ba256` | Map chunk per (layer, group) block. `map_keys` returns (first id, count). Column names `r_supported`, `r_bright`, `lod_range` are unchanged, so fixture bytes are too. |
| I3 | fixed | `fe98174`, `69ba256` | "Derivation from `nx.dataset/1`" section; B1 rules now point to it and keep block sizes, notices and determinism. |
| I4 | fixed | `09778a9`, `fe98174`, `1b62899` | `meta.hash` optional in input; checked for form by `validate`, for value by the pack validator and by the client rule. |
| I5 | fixed | `6588182` | Schema errors name the differing column. |
| I6 | fixed | `09778a9`, `69ba256` | `canonical_cases.json`, written by `nx_tools.make_canonical_cases`; A0 tests against it. |
| I7 | fixed | `0edd6a1`, `69ba256` | `check.sh` runs `BLOOD_CC=/usr/local/bin/nx-cc blood test`; C1 and the other `ui` test commands in the plan say so. |
| M1 | fixed | `09778a9` | A reader may reject duplicate keys. |
| M2 | fixed | `09778a9` | Wording matches the code; boundary test at 64 and 65. |
| M3 | fixed | `09778a9` | `-0` is read as 0. |
| M4 | fixed | `1b62899` | Tensor notation defined. |
| M5 | fixed | `1b62899` | Floats compare after widening. |
| M6 | fixed | `1b62899` | `groups` enforced, with a test case. |
| M7 | fixed | `1b62899`, `69ba256` | Chosen: `cancel` requests and their responses are not recorded, like `ack`. A5 groups responses by `id`. |
| M8 | fixed | `1b62899` | Limits stated without Blood. |
| M9 | fixed | `6588182` | |
| M10 | fixed | `6588182` | |
| M11 | fixed | `6588182` | |
| M12 | fixed | `6588182` | Finite `value` and `score`, 0 or 1 booleans, checked and tested. |
| M13 | fixed | `6588182`, `69ba256` | Chosen: the validator does not detect compression or dictionary deltas; B1's Arrow reader must refuse them. |
| M14 | fixed | `fe98174` | |
| M15 | fixed | `fe98174` | The `min_reader_2` fixture now reports two lines (`min_reader` above the reader, `version` below `min_reader`). |
| M16 | fixed | `fe98174` | |
| M17 | fixed | `fe98174` | |
| M18 | fixed | `fe98174` | Added all the checks, including posting order by rank, instead of narrowing the wording. |
| M19 | fixed | `0c5c561` | |
| M20 | fixed | `0c5c561` | |
| M21 | fixed | `69ba256` | |
| M22 | fixed | `0c5c561`, `09778a9`, `6588182`, `fe98174` | Two tests deleted, the render test asserts pixels, three gap tests added. |

The four engine API choices are unchanged.

## Changes beyond R0

- Plan A0 asked for a canonical JSON vector `{"n":-12}`, which the reference refuses (integers are 0 to 2^53-1). The vector is now `{"n":12}`, `-12` is in the refused list, and the Blood number pattern lost its minus sign.
- Link ties are complete: after the neighbor id, the link kind name. Two kinds can hold the same pair with the same magnitude and opposite signs.
- The derivation section states that a detail block holds the link rows whose source is in the block, which is what the reference writer does.

## Fixtures

No committed fixture changed (`test_committed_fixtures_are_current`, `test_committed_fixture_is_current` and the descriptor hash tests pass). New file:

```
18ee1ebf289fbe09eebfc9a4bb454394255c80481e235e1b9b15a42a28b4e2ce  specs/fixtures/descriptor/canonical_cases.json
```

## Dockerfile

- The first apt layer adds the Chromium system packages listed in `docs/results/T6.md`.
- After wgpu-native is unpacked, its headers go to `/usr/local/include/webgpu` and `libwgpu_native.so` to `/usr/local/lib`, then `ldconfig`.
- `scripts/native-cc.sh` is copied to `/usr/local/bin/nx-cc`; `scripts/sandbox/up.sh` passes it as a second build context file.
- Blood stays at 0.0.23.

## Commands

`NX_SANDBOX=nx-r0fix`, `NX_WORKDIR=/work/r0fix`. `up.sh` built the image and created a fresh sandbox; it was deleted at the end.

A temporary `ui`-linked test in `apps/native` (not committed):

```
BLOOD_CC=/usr/local/bin/nx-cc blood test apps/native   ok picked=1 executed=1 passed=1
blood test apps/native                                 3 errors generated (UI_LINUX_DEP_LIB), refused=1
playwright install-deps --dry-run chromium             All system dependencies are installed.
```

Final gate, `scripts/sandbox/sync.sh && scripts/sandbox/run.sh 'sh scripts/check.sh'`:

```
ok: check
ok: 0 lint findings
ok listed=0 picked=4 executed=0 passed=4 failed=0 skipped=0 refused=0 cached=4
166 passed
 3 pass
 0 fail
check_exit=0
```

## Open questions

- A detail block holds only links whose source is in it, while the map tier now holds both directions. The C1 neuron panel and link lines prefer the detail block, so a selected neuron would lose its incoming links once the block loads. Either detail blocks also carry incoming rows, or C1 merges them with the map tier's `lnk`. This needs a decision before B1 and C1.
- The order of the manifest's `stats` array (the stat ids) is not specified, so two packers can produce different bytes from one dataset. Sorting by name would fix it, but the hand-built tiny pack is not in that order, so it would change fixtures.
- Blood does not cache test verdicts for a `ui`-linked package in this image: it reports `file exceeds 16777216 byte limit: /usr/local/lib/daytona-computer-use`, a directory Daytona adds under `/usr/local/lib`. `ui` tests will rerun on every gate from C1 on.
