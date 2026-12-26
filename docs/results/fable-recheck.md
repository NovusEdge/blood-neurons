MERGE

# Fable re-check of the milestone 0 fix wave

Scope: the six fix commits `0240649..7309bb4` on branch `m0`, against `docs/results/fable-m0.md`. The milestone was not reviewed again.

All six blocking findings, the incoming-links change and the fallback edits are addressed. Three new notes follow; none blocks the merge.

## What was checked, and how

- Read the full diffs of `c3fef84`, `abe1ef8`, `fb2bf33` (specs, Python, tests) and `f02e892` (plan), and `pack_from_dataset.py` whole.
- Decoded `specs/fixtures/pack/tiny_none` with a stdlib-only script and compared it with a second derivation written from the spec text and the generator's formulas, not from `pack_from_dataset.py`. Equal: `x`, `y`, `flags`, `bright`, `lnk`, `lnk_w`, `lnk_scale` for both map chunks, all 36 detail link rows in order, `top_id`, `top_b`, `r_bright`, `r_supported`. Every chunk hash matched the manifest.
- Ran `descriptor.validate`, `descriptor_hash` and `compare` (stdlib only) over every case in `compare_cases.json`: all hashes and expectations hold, the new "repo differs" case included.
- Not run: pytest and `check.sh`. The laptop has no venv for `tools/py` and none was installed. That the committed fixtures equal the packer's output rests on `test_committed_fixtures_are_current` (`tools/py/tests/test_pack.py:195`) in the fixer's gate run.

## Verdicts

| Item | Verdict | Where |
|---|---|---|
| F1 link orientation | ADDRESSED | `specs/dataset.md:151`, `:153`; `tools/py/nx_tools/dataset.py:223-229` (`source < target`), `:393-397` (shard listed twice replaces the pair check); tests `tools/py/tests/test_dataset.py:108-123`; plan A1 `:1713`, `:1762` |
| F2 both directions in detail blocks | ADDRESSED | `specs/pack-format.md:171-175`, `:184`, `:222`; `tools/py/nx_tools/pack_ref.py:429-442`; plan `:1900`, `:1910`, `:2320`, `:2837`, `:2844` |
| F3 bit-exact derivation with a reference | ADDRESSED | `specs/pack-format.md:126`, `:159`, `:216-232`; `tools/py/nx_tools/pack_from_dataset.py`; `make_tiny_pack.py` now only damages; plan B1 `:2376` |
| F4 order of `stats` and `lenses` | ADDRESSED | `specs/pack-format.md:41`, `:43`; `pack_ref.py:195-203` |
| F5 flag bit 2 | ADDRESSED | `specs/pack-format.md:150`, `:220`; `pack_from_dataset.py:159-162` |
| F6 repo difference marks | ADDRESSED | `specs/descriptor.md:151-156`; `tools/py/nx_tools/descriptor.py:160-172`; `specs/engine-api.md:257-258`; `compare_cases.json` ("repo and topology differ", "repo differs"); plan A2 `:1828` |
| Incoming links (dispatcher ruling) | ADDRESSED | Each dataset row is written under its source (dir 0) and its target (dir 1): `pack_from_dataset.py:83-91`. The validator rejects a `link_dir` that contradicts the ids: `pack_ref.py:441`. Top-N fallback: plan B5 `:2789` |
| M1 fallbacks in the plan | ADDRESSED | Rows 1-3: `:2852-2865`. Row 4: `:3108`, `:3139`. Row 5: `:3135`. Row 6: `:1998`, `:3139`. Row 7: `:3109`. Row 8: `:3133`. Row 9: `:3227`. Row 10: `:3307`. Row 11: `:2376`. Row 12: `:1713` |

## The two script-edited commits

`c3fef84` touches `specs/dataset.md`, `tools/py/nx_tools/dataset.py` and `tools/py/tests/test_dataset.py`. `abe1ef8` touches `specs/descriptor.md`, `specs/engine-api.md`, `compare_cases.json`, `descriptor.py` and `test_descriptor.py`. Every hunk in both belongs to F1, F6 or notes 1, 2 and 9, or to the declared addition (a shard listed twice). There are no stray edits, whitespace changes or unrelated files.

## Spec, reference code and fixtures

No disagreement found between `specs/pack-format.md`, `pack_from_dataset.py` and the fixture. Points checked one by one:

- Arithmetic: positions, brightness and `lnk_w` are computed on Python floats (binary64) in the written order; float32 inputs arrive widened; `lnk_scale` is rounded to float32 before the division, as the spec says.
- `p99` uses index `(99 * n + 99) // 100 - 1`; a negative maximum and `p99 <= 0` give 0, as the spec says.
- Link order `(nid, dir, -|w|, other, kind)` is the same in the spec (`:184`), the packer (`:91`) and the validator (`pack_ref.py:436-438`). The map tier ranks with the same key and drops same-layer links before taking the first M.
- A zero weight becomes `+0.0`; `stat_v` is rounded to float32 and an overflow is refused.
- Cross-spec: `source < target` in the dataset is what lets the pack validator pin `link_dir` from ids alone, and the descriptor's range order guarantees "ids ascend with the layer". `repo` is `marked` in the descriptor spec, the engine spec, the Python reference, the fixture and plan A2.

## New notes (none blocks)

1. **Column order in a chunk is not stated.** `specs/pack-format.md:216` says two conforming packers produce the same raw bytes, and B1 compares chunk hashes. The bytes depend on the directory order, and `:118` and `:122` do not fix it. Fix: add at `:122` "A writer emits the columns of a kind in the order of its table." The reference already does.
2. **The tiny fixture cannot tell `p99` from the maximum.** With n below 100 the nearest-rank index is n - 1, the largest value, and the fixture has 15 steered neurons. No fixture weight lands on a rounding half, no brightness is clipped above `p99`, and lens ids are never renumbered. A Blood packer that used the maximum, or rounded halves to even, would pass the derivation test. Fix: in plan B1 at `:2376`, add Blood unit tests on the packer's own functions with the vectors of `tools/py/tests/test_pack.py:171-181` (`p99` of 0..199 is 197, of 0..99 is 98; `quantize_weight(0.5, 127)` is 1, `(-0.5, 127)` is -1, `(2.5, 127)` is 3), and one brightness above `p99` that must give 255.
3. **Old rules remain in the plan's finished tasks.** Plan `:375` and `:528-529` (task T2) still block on `repo`; `:993-994` (task T5) still list `link_src`, `link_dst`, "bit 2 present in the catalog" and `round(127 * w / lnk_scale)`. The M1 tasks (A2 `:1828`, A3 `:1900`, B1 `:2323`) carry the new rules, so an M1 agent that reads its own task is correct. Fix: replace those four lines with the spec's current wording, or add "superseded by `specs/`" under the T2 and T5 headings.

## The three skipped notes

None must block.

- **Note 5, manifest size.** Affects models above about 1M neurons only. Qwen3.5-4B stays near 1 MB. The fix (an index chunk, `min_reader` 2) costs a re-pack of derived data whenever it is done.
- **Note 7, `bright_stat`.** An additive `params` member; readers never compute brightness. Decide before M4.
- **Note 10, attention heads.** Adding a topology member is a descriptor major and changes every descriptor hash. Nothing is published yet, so the merge is not affected. The cost starts at the first public dataset upload (B5, C3): after that, a head count means a re-import and republish. Decide before B5 whether to add it.
