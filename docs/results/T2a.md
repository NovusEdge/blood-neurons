# T2a: descriptor reference code and pinned fixtures

Status: done. Both fixtures validate, their `meta.hash` matches `descriptor_hash`, and `scripts/check.sh` exits 0 in the sandbox.

## Built

- `tools/py/nx_tools/descriptor.py`: the T2 Step 3 code plus the preflight M8 checks.
- `specs/fixtures/descriptor/dense_min.json`, `moe_min.json`: contents as pinned by preflight C3; MoE range kind is `mlp` with group = expert id (L2).

| Fixture | `meta.hash` |
|---|---|
| dense_min | `e5bebe93ea242bffe805cdd5df9bde3042f6d3f8f9d8b74c91385a0ba2650c3e` |
| moe_min | `d27094fc2d868684bcc82d7c60c62702ba30ce7e7ab4a73d1ed8b4b260fda70f` |

Not done, left to T2: tests, `hashes.json`, `compare_cases.json`, the Qwen descriptor, `specs/descriptor.md`.

## Differences from the plan's code (for the spec and the Blood port)

- `revision` and `tokenizer.hash` must be lowercase hex. Messages are unchanged.
- `validate` rejects ranges out of (layer, group) order. Equal (layer, group) pairs are allowed, so a layer may hold more than one kind.
- `validate` also rejects a non-int `group` (`addressing.ranges[i].group: expected int`). The order check needs it; without it a missing group raised `KeyError` instead of `ValueError`.
- `_reject_floats` is renamed `_check_canonical` and also rejects integers outside 0..2^53-1, negatives included. `validate` does not call it, so a negative `vocab_size` passes `validate` and fails in `descriptor_hash`.
- No width-vs-count checks.

## Verification

Run with `NX_WORKDIR=/work/t2a` on `nx-dev`, so `/work/repo` was not touched.

```sh
scripts/sandbox/up.sh
scripts/sandbox/sync.sh
scripts/sandbox/run.sh 'cd tools/py && uv run python -c "<validate both fixtures, compare meta.hash, round-trip every id, negative cases>" && cd ../.. && sh scripts/check.sh; echo exit=$?'
```

```
dense_min ok
moe_min ok
upper revision -> identity.revision: expected a 40-hex commit
non-hex tok -> tokenizer.hash: expected 64 hex characters
order -> addressing.ranges[2]: ranges must be sorted by layer then group
negative int -> $.tokenizer.vocab_size: integers must be in 0..2^53-1
big int -> $.tokenizer.vocab_size: integers must be in 0..2^53-1
bounds ok
pkg: 2 verified dependencies
ok: check
ok: 0 lint findings
ok listed=0 picked=1 executed=1 passed=1 failed=0 skipped=0 refused=0
1 passed in 0.01s
exit=0
```

The verification used the `NX_WORKDIR` script changes, which were uncommitted when it ran and landed as `9ed19cb` before this commit.
