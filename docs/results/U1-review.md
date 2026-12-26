FIX FIRST

# U1 review: Blood 0.0.23 to 0.0.24, wrapper removed

Commit 67c5251 on 135f738. The code and build changes are correct. Two text fixes should land before merge: the C1 input rule in the plan, and the path in the owner command. Neither needs a sandbox run.

## Checks

| Check | Result |
|---|---|
| (1) Live pin references | All moved: `workspace.blood`, `scripts/check.sh`, `sandbox/Dockerfile` (URL and SHA-256 `e17a8736…` equal the release's `SHA256SUMS.txt`), `package.lock` (refs `v0.0.24`, commit `41b020de` = the release build commit), the plan's constraints and docs. The remaining `0.0.23` strings are historical: result files, ledger entries, spike measurement headers, `docs/spec.md:130`. |
| (2) Release-note findings | Correct for the APIs we use, with small omissions (Minor 3). `api-diff.txt` has 0 changed `fn` lines for `arrow`, `msgpack`, `std.crypto`, `std.json`, `zstd`, `ui.app`, `std.tasks`, `std.hot`, `std.sys.Fs`, `std.text`, `std.f32` and the `std.bytes.Bytes` calls the plan names. No `ui.View` method was removed. Of the 562 removed `ui.*` entries, none is named by the plan or the code. The 0.0.24 `ui.web` JS files hash as `UPSTREAM` says. `tools/ui-preview/frame.blood` is unchanged between the tags, so `apps/web/exports.blood` needs no re-copy. The migration rules in `releases/migrations/to-0.0.24.blood` touch `std.log`, `ui.motion`, `ui.render_plan`, `ui.tokens` and `ui.terminal` names, and our code uses none of them. |
| (3) Dangling wrapper references | None in live files. `wgpu-cc` stays and is still used at plan :1444 for the in-tree `ui.smoke` build. |
| (4) Spike changes and owner command | Sound, with the path problem (Important 2) and one dead branch (Minor 4). The window close ends the run: `Runner` uses `QuitPolicy.LastWindowClosed`, so `r.next` returns false and the summary prints. |
| (5) `on_input` Down blocks `on_drag` | Correct per `pkg/ui/step.blood` at v0.0.24; details under Important 1. |

## Laptop run on 0.0.24 (owner, 2026-12-26)

| Run | Wheels | Drag starts / moves | Downs / ups / moves while held |
|---|---|---|---|
| Default | 92 | 3 / 209 | not routed to `on_input` (see Minor 4) |
| `--raw` | 66 | none (no `on_drag`) | 4 / 4 / 89 |

Wheel deltas are y only, in multiples of 36 (36, 72, 108), with both signs. On the owner's Linux laptop, stock `pkg/ui` 0.0.24 delivers wheel, `on_drag` moves and captured raw input. The only input still missing is KeyUp (#3340). Under C1 Step 0, this result selects the `on_drag` branch of Important 1.

What this changes for C1 and D1:

- **Wheel zoom works.** Plan :2852-2853 ("no drag moves, no wheel", "Zoom must work without a wheel") describes the 0.0.23 T7 run. Replace it with the result above. Keep the `+`/`-` keys and buttons as extra controls, not as a fallback.
- **Size the zoom step for 36-unit notches.** Plan :2850 maps `Wheel` to `exp(dy * 0.001)`, which is about 3.7% per notch. That is usable but slow. Pick the factor for one notch of `dy = 36`, and take the zoom-in sign from the log (the sign convention is not recorded yet). Add a `to_commands` test with `dy` of 36 and -36.
- **Keep only the held-key fallback.** Plan :2854 stays as written: each KeyDown, auto-repeat included, is one step, because there is no KeyUp.
- **Use `on_drag` for orbit.** Click comes from a drag `Start`/`End` pair with a small displacement, as Important 1 describes. Plan :2863-2865, which handle the cases where `on_drag` or raw input fails, need not be implemented. Leave them in the plan as the record of Step 0.

## Important

### 1. Plan C1 asks for a combination that `pkg/ui` cannot deliver

`docs/superpowers/plans/2026-12-26-neuron-explorer-m0-m1.md:2842` gives the map slot `on_input` for "press-release without motion to `Click`" and also `on_drag` for `Drag`. In `pkg/ui/step.blood` at v0.0.24, both choices lose:

- A left `Down` over an `on_input` node is probed first (`route_input_after_prefix`, :2581-2593).
- If the handler returns `.Send` or `.Take`, `accept_input_down` (:2674-2725) sets the input grip and clears `w.eph.drag`. `input_begin` never runs, so no drag `Start` happens. This is what U1 saw headless.
- If the handler returns `.Pass`, `input_begin` runs (:3230-3240). With an `on_drag` rect, it starts the drag at once, at zero distance (:4376-4380).
- The `Up` then has no input grip. It goes to `input_begin` as the drag `End` (:2914-2915). Moves during the drag skip the `on_input` hover probe (:2616).

So with `on_drag` attached, `on_input` never sees `Down` or `Up`, and C1 cannot build `Click` there. `ui.web` routes through the same `Scene`, so D2 has the same limit. `pkg/ui/AGENTS.md:56-61` states the capture rule.

Fix: rewrite :2842 to match the two Step 0 outcomes.

- **`on_drag` branch.** `on_input` handles move to `Pointer` and wheel to `Wheel`, and returns `.Pass` for `Down` and `Up`. `on_drag` maps `Move` to `Drag`. A `Start` followed by an `End` whose `dx` and `dy` stay within a few points (name the threshold in `style.blood` or `limits.blood`) becomes `Click`.
- **`on_input` branch.** No `on_drag` on the node. `on_input` takes `Down` (`.Send`), maps captured moves to `Drag`, and maps an `Up` without motion to `Click`.

Add one sentence to Step 0 (:2862-2865) that the two branches are exclusive on one node. A `view_tests.blood` case for `Click` should cover whichever branch is chosen.

### 2. The owner command points into the worktree (now only for the record)

`docs/results/U1.md:63` runs `worktrees/u1/out/native/nx-spike`. `out/` is untracked, so removing the worktree after merge deletes the binary, and plan C1 Step 0 (:2861) sends the owner to that command. T7 made the same deviation (`docs/results/T7.md:62`).

Fix: before the worktree is removed, copy `nx-spike` to `/home/novusedge/Projects/blood-neurons/out/native/`, the location plan T7 Step 5 names, and check its SHA-256 against `09fd575a…`. Then change the `cd` in `U1.md:63` to that directory. The owner has already run the binary, so this matters only if Step 0 is repeated. Record both logs in `docs/results/C1.md` or `U1.md` before the worktree goes.

## Minor

### 3. The release-note table has three inaccuracies

All are in `docs/results/U1.md:17-26`.

- It omits `ui.InputAction` (`Caret` replaced by `Refresh`) and `ui.engine.Role.{RadioButton,Image}` from the release's breaking-enum list. Neither is matched in our code or plan, so the effect is "none". Add them to the table so C1 does not re-check them.
- It says `pkg/graph` #8055 lasts until 0.0.25. The release note says #8055 is already fixed in the `v0.0.24` tag. Drop it.
- Its first row checks `ui.app` but not `ui` or `ui.web`. Add a row with the result above: no `ui.View` method removed or re-signed except `View.spring` and `Cmds.animate` (now `motion.Token`), and the removed `ui` types (`DragController`, `FocusManager`, `KeyRouter`, `ui.tokens.Theme*` and others) are unused.

### 4. The spike's `Up` arm is dead in the default run

`apps/native/spike.blood:93` sends `Up` in both modes. In the default run, `Down` passes and `on_drag` owns the gesture, so `Up` never reaches `on_input` (see Important 1). `drag.log` will always print `ups 0`, and `moves while held` is 0 there too. The reading rules in `U1.md:68-71` only use those counts from `raw.log`, so nothing reads wrong.

Fix: return `.Pass` for `Up` unless `raw`, as `Down` does, and extend the comment at :82-83 to say that `Up` also goes to the drag. Alternatively, add one line under "Reading the result" saying that `downs`, `ups` and `moves while held` are meaningful only in `raw.log`.

### 5. Native packaging text is stale next to the new `native-build.sh` line

- Plan :1483 now says `native-build.sh` copies no library and the laptop has wgpu-native system-wide. Plan :1492 (T7 Step 5) and :3190 (D1 Step 4) still package `lib/` and run with `LD_LIBRARY_PATH=./lib`. Fix: drop `lib/` from both tarballs and the `LD_LIBRARY_PATH=./lib` prefix from the three owner commands. Keep a note that the laptop needs the AUR `wgpu-native` 29.0.1.1, as `T7.md:13` records.
- `docs/spec.md:126` still says the native build goes "through the `BLOOD_CC` wrapper" and ships `libwgpu_native.so` with an `$ORIGIN/lib` rpath. Blood refuses `$ORIGIN` (plan :1483 history, T7). Fix: "built on Daytona with Clang 19+ and wgpu-native v29 in system directories; the laptop uses its system wgpu-native."

### 6. The ledger has no entry for the pin move

The global rule is to record decisions in docket with the work. The upgrade and the wrapper removal are decisions. Ledger `d16`'s `choice` still says it vendors `ui.web` "at v0.0.23". Fix: add a decision that pins Blood 0.0.24 and drops `native-cc.sh` (evidence: upstream #6534, gate output in `U1.md`), and supersede or annotate `d16` so it says 0.0.24. Commit the ledger with this branch.
