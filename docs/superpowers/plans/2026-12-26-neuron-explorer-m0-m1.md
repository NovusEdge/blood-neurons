# Neuron explorer, milestones 0 and 1: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Milestone 0 pins Blood, proves the `ui.web` bridge and the native image path, and writes the byte-level specs for the model descriptor, engine API, canonical dataset and app pack. Milestone 1 turns the bubskee catalog and upstream caches into a canonical dataset and a three-tier pack for Qwen3.5-4B, and ships a Blood map app (native and web) with lenses, neuron panel, search, windowed links, a recorded engine and deterministic replay.

**Architecture:** A Blood workspace with pure libraries (`nx.formats`, `nx.pack`, `nx.render`, `nx.engine`, `nx.app`) and three programs (`apps/native`, `apps/web`, `apps/packer`). The app core is a pure state machine: every action is a typed `Command`, all I/O leaves it as `Request` values and comes back as `Reply` values. The native host executes requests through a Blood service layer; the web host hands them to one generic JS bridge, because `ui.web` wasm has zero imports. The map is a deterministic CPU splat, shown with `Window.replace_image` natively and through our own canvas, placed at a `View.surface` slot, on web. Python (uv) runs only in sandboxes: the catalog importer, the spec reference code and the non-Blood pack validator.

**Tech stack:** Blood 0.0.24 (`pkg/ui`, `ui.app`, `ui.web`, `pkg/arrow`, `pkg/msgpack`, `pkg/verify`, `std.crypto`, `std.json`, `std.compress.zstd`), wgpu-native v29 and mesa lavapipe in the sandbox, plain JS for the bridge (tested with bun), Python 3.12+ with pyarrow, numpy, msgpack, safetensors and zstandard, Daytona sandboxes for every build and test.

**Spec:** `docs/superpowers/specs/2026-12-26-neuron-explorer-design.md` (binding record: `docs/brainstorm-decisions.md`; Blood facts and fixes: `docs/review-fable-section1.md`, `docs/review-fable-weight-mapper.md`). Executors read the spec with this plan.

## Global constraints

Every task's requirements include these lines.

- Blood is pinned to **0.0.24** with `toolchain: "0.0.24"` in `workspace.blood`. Blood's own packages are `source: .Blood` deps, locked to the `v0.0.24` tag. Upgrading is a separate task with its own review.
- APIs come from the Blood tree at `v0.0.24` (`gh api repos/anomalyco/blood/contents/<path>?ref=v0.0.24`), `blood guide <topic>`, `blood map --sig '<pattern>'` and `blood show --docs <sym>`. Never from memory. Where this plan names a Blood function, it was read from that tree on 2026-12-26; if `blood check` disagrees, the tree wins and the task notes the difference in its result file.
- The UI is all Blood: `pkg/ui` natively, `ui.web` in the browser. No React, no HTML UI. JS exists only as the host bridge (`web/bridge.js`, `web/main.js`, `web/map_canvas.js`, `web/vendor/ui-web/`) and holds no UI and no app logic: no cache policy, no search, no layout.
- Nothing builds, tests or downloads data on the owner's laptop (Iris Xe, OOMs). All `blood`, `uv`, `bun` and data work runs in a Daytona sandbox (4 vCPU / 8 GB, key in `~/.secrets/daytona.env`) or E2B. The laptop only runs a finished native binary and a browser tab.
- Python: uv only (`uv add`, `uv run`, `pyproject.toml` + `uv.lock`), Python 3.12+, and only inside sandboxes.
- Neuron address = (model, component kind, layer, group, index); group is the expert id, 0 for dense. Every neuron has a dense **u32** id per model. No i16 indices and no bit-packed ids anywhere, including packs.
- All binary formats are little-endian with explicit types. No Blood struct layout is ever written to a file.
- Content hashes are **SHA-256**, written as 64 lowercase hex characters in text. Blood: `std.crypto.sha256`; Python: `hashlib.sha256`; JS: `crypto.subtle.digest('SHA-256', ...)`.
- Canonical JSON (descriptor hash, pack manifest): UTF-8, object keys sorted by Unicode code point, no insignificant whitespace, integers only (no floats, no exponents), strings escaped exactly as Python `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` does. The descriptor hash is SHA-256 of the canonical JSON of the descriptor with `meta.hash` removed.
- Engine API encoding: **MessagePack** (`pkg/msgpack` in Blood, `msgpack` in Python, `rmp` in Rust), raw little-endian tensor payloads in `bin` fields.
- Canonical dataset: Arrow IPC file format (Feather v2) tables, safetensors dense arrays, a parquet mirror written in the same pass. Blood never reads parquet.
- App pack: content-addressed chunks inside segment files of at most **25,165,824 bytes** (24 MiB, under the Cloudflare Pages 25 MiB file limit), every chunk verified against its SHA-256 on load.
- Link window: **W = 4** layers, a parameter recorded in dataset provenance and the pack manifest. Window links ship; long-range links are M3.
- Limits that will move into the config file (q5 in the ledger) live in one Blood file, `pkg/app/limits.blood`, with their current values: link window 4, web cache cap 512 MiB, point budget native 500,000 and web 150,000, map tier concurrency 4.
- Efficiency: the map draws only when something changed (a `rev` counter), the hot render path allocates nothing on warm frames (`@budget(max_heap_allocs: 0)` in test wrappers), chunk bytes are dropped after decode, wasm memory is freed.
- wasm modules have zero imports. `ui.web`'s loader refuses any import.
- Blood traps on integer overflow. Every LCG, hash mix or other deliberately wrapping arithmetic goes in a function marked `@overflow(wrap)`, and nowhere else.
- No AI-default fonts (Inter, Geist, Source Serif) in any CSS. The UI uses `pkg/ui`'s own fonts.
- Commits: `git commit -s`, no `Co-Authored-By`, no AI attribution in commits or PR text.
- Git worktrees go under `/home/novusedge/Projects/blood-neurons/worktrees/` (gitignored), never `/tmp`. Large files (datasets, packs, frames) live on the sandbox volume `/data`, never in the repo and never in `/tmp` on the laptop.
- Packs and datasets derived from the catalog carry its Apache-2.0 NOTICE; those derived from upstream caches carry its MIT licence text. The app's about line, the README and any video end card credit both.

## Review focus

Inputs and conditions the spec implies but no feature test would hit by accident. Each has a test in the task named.

1. **A server answers a range request wrongly.** It ignores `Range` and returns 200 with the whole file, returns an HTML error page with status 200, or returns a 206 of a different length. The bridge must reject or slice by checking status and length, and the app must reject any chunk whose SHA-256 differs, retry it once, then mark it failed and keep drawing what it has. Tests: A6 (bridge, mocked fetch), B2 (loader, corrupt chunk bytes).
2. **A pack newer than the app, or a truncated manifest.** `min_reader` above the reader's version, unknown chunk `kind`, or a manifest cut mid-file. The app shows "this pack needs a newer app" or "pack manifest is damaged" and draws nothing partial; it never traps. Tests: A3.
3. **Odd search input.** Empty string, whitespace only, a query with a leading space (`" the"`), a newline, emoji, combining marks, regex metacharacters, a 10,000-byte paste. No trap, bounded work, results stable. Displayed tokens show leading spaces and control characters visibly. Tests: B3.
4. **Extreme map sizes.** A window or surface of 0 x 0, 1 x 1, 7680 x 4320, or device pixel ratio 3. The renderer clamps the internal size (1 x 1 to 1280 x 720; a larger window shows the upscaled image), allocates only on a size change, and never traps. Tests: A4, D1, D2.
5. **wasm memory growth mid-exchange.** A reply larger than the current wasm memory forces `memory.grow`, which detaches every JS view. The bridge must re-read `memory.buffer` after every `blood_alloc` and free what it allocated. Tests: A6.

---

## How to execute this plan

**Waves.** Tasks are grouped into waves. Tasks in one wave touch disjoint files and run in parallel, each in its own worktree under `worktrees/`, each written by a Sonnet subagent. A wave starts when every task it depends on has merged into the milestone branch (`m0` or `m1`). Dependencies are listed per task.

**One review per milestone.** No per-task review gates. When the last wave of a milestone merges, one Opus review sweep runs over the whole milestone branch (tasks R0 and R1). Fixes go back as one fix wave; the branch is shown to the owner as soon as it builds, and the review fixes come as a reopen.

**Sandbox.** Task T1 creates `scripts/sandbox/` helpers. Every later task runs its commands through `scripts/sandbox/run.sh '<command>'` after `scripts/sandbox/sync.sh`, never on the laptop. A subagent that waits on a long sandbox command waits in repeated bounded foreground calls, for example `timeout 540 sh -c 'until scripts/sandbox/run.sh "test -f /work/done.flag"; do sleep 15; done'`, never ends its turn while a command it started is running, and stops anything it started before it reports.

**Result files.** Each task's subagent writes its full findings to `docs/results/<task-id>.md` (what was built, commands run and their output tail, deviations from this plan, open questions) before replying, and keeps its reply to a short summary. If a reply is missing, read the result file before dispatching again.

**Commits.** Each task ends with one or more `git commit -s` commits in its worktree; the dispatcher merges them into the milestone branch. No pushes.

### Wave map

| Wave | Tasks (parallel) | Depends on |
|---|---|---|
| M0-1 | T1 scaffold, sandbox and Blood pin | none |
| M0-2 | T2 descriptor spec, T3 engine API spec, T4 dataset spec, T5 pack spec, T6 `ui.web` spike, T7 native image spike | T1 |
| M0-R | R0 Opus review sweep, fix wave, owner review of specs | M0-2 |
| M1-1 | A0 shared byte helpers | R0 merged |
| M1-2 | A1 importer, A2 descriptor and safetensors in Blood, A3 pack library, A4 renderer, A5 engine messages and recorded engine, A6 bridge storage and range hardening | A0 (A1 and A6 do not need A0 but run in this wave) |
| M1-3 | B1 packer, B2 app core, B3 search and token text, B5 real dataset run | B1: A2 A3; B2: A3 A4 A5; B3: A3; B5: A1 |
| M1-4 | C1 views, C2 replay, C3 real pack build | C1: B2 B3; C2: B2; C3: B1 B5 |
| M1-5 | D1 native host, D2 web host | D1: C1 C2; D2: C1 C2 A6 |
| M1-6 | E1 bench, golden replay, take rendering, exit check | D1 D2 C3 |
| M1-R | R1 Opus review sweep, fix wave | E1 |

## File structure

```
workspace.blood                 Workspace members ["pkg/*", "apps/*"], toolchain "0.0.24"
.gitignore                      worktrees/ data/ out/ .blood/ target/ tools/py/.venv/ node_modules/
sandbox/Dockerfile              toolchain image for Daytona (Blood, clang 19, wgpu-native v29, lavapipe, uv, bun, caddy, ffmpeg)
scripts/sandbox/up.sh           create the dev sandbox from the Dockerfile, mount volume nx-data at /data
scripts/sandbox/sync.sh         copy the working tree into /work/repo
scripts/sandbox/run.sh          run one command in /work/repo, propagate its exit code
scripts/sandbox/down.sh         delete the sandbox
scripts/check.sh                full gate inside the sandbox: blood check, lint, test; pytest; bun test
scripts/data/fetch-sources.sh   pinned downloads of the catalog and upstream caches into /data/src (B5)
scripts/web-build.sh            wasm build plus static files into out/web (T6, D2)
scripts/web-serve.sh            caddy file server on :8080 with Range support, prints the Daytona preview URL (T6)
scripts/native-build.sh         native build with the wgpu clang wrapper (T7, D1)
specs/descriptor.md             byte-level model descriptor spec (T2)
specs/engine-api.md             engine API messages, framing, recordings (T3)
specs/dataset.md                canonical dataset layout and tables (T4)
specs/pack-format.md            app pack manifest, segments, chunk encoding, chunk kinds (T5)
specs/fixtures/                 small committed fixtures generated by the reference code
descriptors/qwen3.5-4b/bf16.json  the first real descriptor (T2)
docs/spikes/ui-web.md           spike report (T6)
docs/spikes/native-image.md     spike report (T7)
docs/results/                   per-task result files
pkg/formats/                    nx.formats: le, hex, sha, cjson (A0); descriptor, safetensors (A2)
pkg/pack/                       nx.pack: chunk codec, manifest, writer, reader, chunk kinds (A3)
pkg/render/                     nx.render: camera, project, bin, splat, lines, tonemap, pick (A4)
pkg/engine/                     nx.engine: messages, recordings, recorded engine (A5)
pkg/app/                        nx.app: limits, state, commands, platform, wire, loader, cache policy, geometry,
                                engine link (B2); scene, registry (C1); command JSON, replay (C2)
pkg/search/                     nx.search: tiered token search, escaped token text (B3)
pkg/view/                       nx.view: the Blood UI shared by native and web, the only library that depends on ui (C1)
apps/packer/                    canonical dataset to pack CLI (T1 skeleton, B1)
apps/native/                    native host (T7 spike, D1)
apps/web/                       wasm exports for ui.web and the bridge (T6 spike, D2)
web/                            index.html, main.js, bridge.js, map_canvas.js, vendor/ui-web/ (T6, A6, D2)
tools/py/                       uv project nx-tools: spec reference code, importer, validators
replay/                         take scripts (C2, E1)
NOTICE                          third-party data notices (C3)
```

---

# Milestone 0: foundations

Exit (spec section 11): a `ui.web` page draws a point canvas and fetches a byte range through the bridge; the three specs are written and reviewed. This plan adds the dataset spec as the fourth contract (spec section 4 lists the data formats as one of the three long-lived contracts; it has two parts, dataset and pack) and the native image spike, because M1's native map depends on `replace_image`.

### Task T1: Scaffold, sandbox and Blood pin

**Files:**
- Create: `workspace.blood`, `.gitignore`
- Create: `pkg/formats/package.blood`, `pkg/formats/version.blood`, `pkg/formats/version_tests.blood`
- Create: `apps/packer/package.blood`, `apps/packer/main.blood`
- Create: `sandbox/Dockerfile`
- Create: `scripts/sandbox/up.sh`, `scripts/sandbox/sync.sh`, `scripts/sandbox/run.sh`, `scripts/sandbox/down.sh`, `scripts/check.sh`
- Create: `tools/py/pyproject.toml`, `tools/py/uv.lock` (generated in the sandbox), `tools/py/nx_tools/__init__.py`, `tools/py/tests/test_smoke.py`
- Create: `docs/results/.gitkeep`

**Interfaces:**
- Consumes: nothing.
- Produces: the workspace every later task builds in; `scripts/sandbox/run.sh '<cmd>'` (exit code of `<cmd>`); `scripts/check.sh` (the gate R0 and R1 run); `nx.formats.LIB_VERSION: u32`.

- [ ] **Step 1: Write the workspace and a smoke test that must fail first**

`workspace.blood`:
```blood
Workspace { members: ["pkg/*", "apps/*"], toolchain: "0.0.24" }
```

`pkg/formats/package.blood`:
```blood
Package { name: "nx.formats", caps: [] }
```

`pkg/formats/version_tests.blood`:
```blood
namespace nx.formats

test "library version is 1" { assert LIB_VERSION == 1u32 }
```

`apps/packer/package.blood`:
```blood
Package {
    name: "nx.packer"
    entry: "nx.packer.main"
    deps: [
        Dep { name: "nx.formats" }
        Dep { name: "arrow", source: .Blood }
    ]
}
```

`apps/packer/main.blood`:
```blood
namespace nx.packer

pub fn main() -> u8 needs { std.sys.Stdio } {
    std.sys.Stdio.eprintln("usage: nx-packer <dataset-dir> <pack-dir>")
    2u8
}
```

`.gitignore`:
```
worktrees/
data/
out/
.blood/
target/
tools/py/.venv/
node_modules/
*.wasm
!specs/fixtures/**/*.wasm
```

- [ ] **Step 2: Write the sandbox image**

`sandbox/Dockerfile`. One stage, because the toolchain is what the sandbox runs; the dependency layers come before anything project-specific so a code change never rebuilds them. Record each downloaded archive's SHA-256 in the file and verify it.

```dockerfile
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN --mount=type=cache,target=/var/cache/apt \
    apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git rsync xz-utils unzip jq \
      clang-19 lld-19 llvm-19 \
      libvulkan1 mesa-vulkan-drivers vulkan-tools \
      libwayland-dev libxcb1-dev libxkbcommon-dev libfreetype-dev libharfbuzz-dev libfontconfig-dev \
      ffmpeg caddy python3 \
    && ln -sf /usr/bin/clang-19 /usr/local/bin/clang && ln -sf /usr/bin/wasm-ld-19 /usr/local/bin/wasm-ld
# Blood 0.0.24, verified against the release SHA256SUMS.txt (manual archive install from skills/blood/SKILL.md).
ARG BLOOD_VER=0.0.24
RUN set -eu; base=https://github.com/anomalyco/blood/releases/download/v$BLOOD_VER; \
    a=blood-$BLOOD_VER-linux-x86_64.tar.gz; cd /tmp; \
    curl -fsSL "$base/$a" -o "$a"; curl -fsSL "$base/SHA256SUMS.txt" -o S; \
    grep "  $a\$" S | sha256sum -c -; mkdir -p /opt/blood; tar -xzf "$a" -C /opt/blood; \
    test -x /opt/blood/blood && test -s /opt/blood/std-store/sysroot.k2; rm -f "$a" S
ENV PATH=/opt/blood:$PATH
# wgpu-native v29: pin the exact release asset and its SHA-256 here (look it up on the release page in this step).
ARG WGPU_URL
ARG WGPU_SHA256
RUN set -eu; cd /tmp; curl -fsSL "$WGPU_URL" -o w.zip; echo "$WGPU_SHA256  w.zip" | sha256sum -c -; \
    mkdir -p /opt/wgpu-native; unzip -q w.zip -d /opt/wgpu-native; rm w.zip
COPY wgpu-cc /usr/local/bin/wgpu-cc
# uv and bun, pinned versions (record the versions you install).
RUN curl -LsSf https://astral.sh/uv/install.sh | sh && curl -fsSL https://bun.sh/install | bash
ENV PATH=/root/.local/bin:/root/.bun/bin:$PATH
ENV VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.x86_64.json
WORKDIR /work
```

Create `sandbox/wgpu-cc` (copied into the image), from `pkg/ui/README.md` at v0.0.24 with the prefix filled in:
```sh
#!/bin/sh
prefix=/opt/wgpu-native
exec clang -DUI_LINUX_HAS_WGPU=1 -I"$prefix/include" -L"$prefix/lib" -Wl,-rpath,"$prefix/lib" "$@"
```

Replace the `ARG WGPU_URL` / `ARG WGPU_SHA256` lines with fixed `ENV` values once you have looked up the v29 Linux x86_64 release asset on github.com/gfx-rs/wgpu-native/releases. Use `gh api repos/gfx-rs/wgpu-native/releases` to read asset names; compute the SHA-256 in the sandbox the first time and commit it.

- [ ] **Step 3: Write the sandbox scripts**

`scripts/sandbox/up.sh`:
```sh
#!/bin/sh
set -eu
. "$HOME/.secrets/daytona.env"
name="${NX_SANDBOX:-nx-dev}"
daytona volume list | grep -q nx-data || daytona volume create nx-data
daytona create --name "$name" -f sandbox/Dockerfile -c sandbox \
  --cpu 4 --memory 8192 --disk 20 --auto-stop 30 -v nx-data:/data
```

`scripts/sandbox/sync.sh` copies the working tree (tracked and untracked, minus ignored files) as a gzip tar, base64 encoded, in chunks small enough for one command line each:
```sh
#!/bin/sh
set -eu
name="${NX_SANDBOX:-nx-dev}"
tmp="$(mktemp -d "$PWD/.sync.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
git ls-files -co --exclude-standard -z | tar --null -T - -czf "$tmp/tree.tgz"
base64 -w0 "$tmp/tree.tgz" | split -b 60000 - "$tmp/part."
daytona exec "$name" -- sh -c 'rm -rf /work/.sync && mkdir -p /work/.sync'
for p in "$tmp"/part.*; do
  daytona exec "$name" -- sh -c "printf %s '$(cat "$p")' >> /work/.sync/tree.b64"
done
daytona exec "$name" -- sh -c 'rm -rf /work/repo && mkdir -p /work/repo && base64 -d /work/.sync/tree.b64 | tar -xzf - -C /work/repo'
```
The temporary directory is under the repo (gitignored by the `.sync.*` pattern; add `.sync.*` to `.gitignore`), not `/tmp`. If `daytona exec` turns out to cap argument length below 60 KB, lower the split size; record what you measured in the result file.

`scripts/sandbox/run.sh`:
```sh
#!/bin/sh
set -eu
name="${NX_SANDBOX:-nx-dev}"
exec daytona exec "$name" --cwd /work/repo --timeout 3600 -- sh -lc "$*"
```

`scripts/sandbox/down.sh`:
```sh
#!/bin/sh
set -eu
daytona delete "${NX_SANDBOX:-nx-dev}"
```

`scripts/check.sh` (runs inside the sandbox; later tasks append their suites to it):
```sh
#!/bin/sh
set -eu
blood --version | grep -q '0.0.24'
blood check
blood lint
blood test
( cd tools/py && uv sync --frozen && uv run pytest -q )
if [ -d web ] && ls web/*_test.js >/dev/null 2>&1; then bun test web/; fi
```

- [ ] **Step 4: Write the Python project**

`tools/py/pyproject.toml`:
```toml
[project]
name = "nx-tools"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["pyarrow", "numpy", "msgpack", "safetensors", "zstandard"]

[dependency-groups]
dev = ["pytest"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["nx_tools"]
```

`tools/py/tests/test_smoke.py`:
```python
import nx_tools

def test_package_imports():
    assert nx_tools.__name__ == "nx_tools"
```

- [ ] **Step 5: Bring up the sandbox and see the Blood smoke test fail**

Run (laptop): `scripts/sandbox/up.sh && scripts/sandbox/sync.sh && scripts/sandbox/run.sh 'blood --version && blood test pkg/formats'`
Expected: `blood --version` prints 0.0.24; the test fails because `LIB_VERSION` is not defined.

- [ ] **Step 6: Make it pass**

`pkg/formats/version.blood`:
```blood
namespace nx.formats

/// Version of the nx.formats library; bumped when a reader changes what it accepts.
pub const LIB_VERSION: u32 = 1u32
```

Run: `scripts/sandbox/sync.sh && scripts/sandbox/run.sh 'cd tools/py && uv lock && cd ../.. && sh scripts/check.sh'`
Expected: exit 0. Copy the generated `tools/py/uv.lock` back to the repo (`scripts/sandbox/run.sh 'cat tools/py/uv.lock'` and write it with the Write tool).

- [ ] **Step 7: Commit**

```bash
git add workspace.blood .gitignore pkg/formats apps/packer sandbox scripts tools/py docs/results/.gitkeep
git commit -s -m "build: workspace pinned to Blood 0.0.24, Daytona sandbox scripts, uv tools project"
```

**Done check:** `scripts/sandbox/run.sh 'sh scripts/check.sh'` exits 0 on a fresh sandbox created by `up.sh`, and `blood --version` in it prints 0.0.24. The result file records the wgpu-native asset and SHA-256, the uv and bun versions, and how long `up.sh` took.

---

### Task T2: Model descriptor spec

**Files:**
- Create: `specs/descriptor.md`
- Create: `descriptors/qwen3.5-4b/bf16.json`
- Create: `tools/py/nx_tools/descriptor.py`, `tools/py/tests/test_descriptor.py`
- Create: `specs/fixtures/descriptor/dense_min.json`, `specs/fixtures/descriptor/moe_min.json`, `specs/fixtures/descriptor/hashes.json`, `specs/fixtures/descriptor/compare_cases.json`

**Interfaces:**
- Consumes: T1 workspace and Python project.
- Produces (normative for A2, A3, A5, B1, B2):
  - Descriptor JSON object with exactly these members (spec 4.1):
    - `schema`: `"nx.descriptor/1"`
    - `identity`: `{ "repo": str, "revision": str (40-hex commit), "base_model": str, "variant": str }`
    - `precision`: `{ "dtype": str }` (`"bf16"`, `"f16"`, `"f32"`, or a quantization format name)
    - `tokenizer`: `{ "hash": str (SHA-256 hex of tokenizer.json bytes at the revision), "vocab_size": int }`
    - `topology`: `{ "layers": int, "hidden": int, "layer_specs": [ { "kinds": [str], "mlp_width": int, "experts": int, "expert_width": int, "activation": str } ] }` (one entry per layer)
    - `addressing`: `{ "neuron_count": int, "ranges": [ { "kind": str, "layer": int, "group": int, "count": int, "id_base": int } ] }`, ranges sorted by `id_base`, contiguous from 0, ids `id_base .. id_base + count - 1`
    - `sites`: `[str]` from the neutral vocabulary in spec 4.2
    - `meta`: `{ "licence": str, "hash": str }`
  - Hash rule: `hash = sha256(canonical_json(descriptor without meta.hash))`.
  - Comparison result: `exact`, `marked` (with any of `revision`, `dtype`, `tokenizer` listed) or `blocked` (topology or addressing differ). Base model or repo differences are `blocked`.
  - Python: `canonical_json(obj) -> bytes`, `descriptor_hash(d: dict) -> str`, `validate(d: dict) -> None` (raises `ValueError` with a path), `compare(a: dict, b: dict) -> dict` (`{"result": "exact"|"marked"|"blocked", "fields": [str]}`), `address_of(d, neuron_id) -> tuple[str, int, int, int]`, `neuron_id(d, kind, layer, group, index) -> int`.

- [ ] **Step 1: Write the failing Python tests**

`tools/py/tests/test_descriptor.py`:
```python
import json
from pathlib import Path
import pytest
from nx_tools import descriptor as D

FIX = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "descriptor"

def load(name):
    return json.loads((FIX / name).read_text())

def test_canonical_json_sorts_keys_and_drops_whitespace():
    assert D.canonical_json({"b": 1, "a": [2, "é"]}) == '{"a":[2,"é"],"b":1}'.encode()

def test_canonical_json_rejects_floats():
    with pytest.raises(ValueError):
        D.canonical_json({"x": 1.5})

def test_hash_ignores_meta_hash():
    d = load("dense_min.json")
    h = D.descriptor_hash(d)
    d2 = json.loads(json.dumps(d)); d2["meta"]["hash"] = "0" * 64
    assert D.descriptor_hash(d2) == h

def test_fixture_hashes_match():
    hashes = load("hashes.json")
    for name, want in hashes.items():
        assert D.descriptor_hash(load(name)) == want, name

@pytest.mark.parametrize("case", load("compare_cases.json"))
def test_compare_cases(case):
    got = D.compare(case["a"], case["b"])
    assert got == case["want"], case["name"]

def test_address_round_trip_dense():
    d = load("dense_min.json")
    for nid in range(d["addressing"]["neuron_count"]):
        kind, layer, group, index = D.address_of(d, nid)
        assert D.neuron_id(d, kind, layer, group, index) == nid

def test_validate_rejects_gap_in_ranges():
    d = load("dense_min.json")
    d["addressing"]["ranges"][1]["id_base"] += 1
    with pytest.raises(ValueError, match="addressing.ranges"):
        D.validate(d)

def test_real_descriptor_validates():
    real = json.loads((FIX.parents[2] / "descriptors" / "qwen3.5-4b" / "bf16.json").read_text())
    D.validate(real)
    assert real["meta"]["hash"] == D.descriptor_hash(real)
    assert real["addressing"]["neuron_count"] == 294912
```

Fixtures to write by hand: `dense_min.json` (2 layers, MLP width 8, `neuron_count` 16, ranges `[{"kind":"mlp","layer":0,"group":0,"count":8,"id_base":0},{"kind":"mlp","layer":1,"group":0,"count":8,"id_base":8}]`), `moe_min.json` (2 layers, 2 experts of width 4 each, 4 ranges, `neuron_count` 16). `compare_cases.json` holds at least: identical (exact), revision differs (marked, `["revision"]`), dtype differs (marked, `["dtype"]`), dtype and tokenizer differ (marked, `["dtype","tokenizer"]`, sorted), layer count differs (blocked, `["topology"]`), one range count differs (blocked, `["addressing"]`), base model differs (blocked, `["identity"]`). `hashes.json` is filled in Step 4 from the implementation and then frozen.

- [ ] **Step 2: Run the tests to see them fail**

Run: `scripts/sandbox/sync.sh && scripts/sandbox/run.sh 'cd tools/py && uv run pytest -q tests/test_descriptor.py'`
Expected: FAIL, `nx_tools.descriptor` has no attribute `canonical_json`.

- [ ] **Step 3: Write the reference implementation**

`tools/py/nx_tools/descriptor.py`:
```python
"""Reference implementation of specs/descriptor.md. The Blood port (pkg/formats) must agree with it on specs/fixtures/descriptor."""
import copy
import hashlib
import json

SCHEMA = "nx.descriptor/1"
SITES = {"resid_pre", "resid_post", "mlp_in", "mlp_act", "mlp_out", "attn_pattern", "router_logits"}


def _reject_floats(x, path="$"):
    if isinstance(x, bool) or x is None or isinstance(x, (int, str)):
        return
    if isinstance(x, float):
        raise ValueError(f"{path}: floats are not allowed in canonical JSON")
    if isinstance(x, list):
        for i, v in enumerate(x):
            _reject_floats(v, f"{path}[{i}]")
        return
    if isinstance(x, dict):
        for k, v in x.items():
            if not isinstance(k, str):
                raise ValueError(f"{path}: object keys must be strings")
            _reject_floats(v, f"{path}.{k}")
        return
    raise ValueError(f"{path}: unsupported type {type(x).__name__}")


def canonical_json(obj) -> bytes:
    _reject_floats(obj)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def descriptor_hash(d: dict) -> str:
    body = copy.deepcopy(d)
    body.get("meta", {}).pop("hash", None)
    return hashlib.sha256(canonical_json(body)).hexdigest()


def _need(d, path, kind):
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise ValueError(f"{path}: missing")
        cur = cur[part]
    if not isinstance(cur, kind) or (kind is int and isinstance(cur, bool)):
        raise ValueError(f"{path}: expected {kind.__name__}")
    return cur


def validate(d: dict) -> None:
    if _need(d, "schema", str) != SCHEMA:
        raise ValueError("schema: unknown descriptor schema")
    for p in ("identity.repo", "identity.base_model", "identity.variant", "precision.dtype", "tokenizer.hash", "meta.licence"):
        _need(d, p, str)
    if len(_need(d, "identity.revision", str)) != 40:
        raise ValueError("identity.revision: expected a 40-hex commit")
    if len(_need(d, "tokenizer.hash", str)) != 64:
        raise ValueError("tokenizer.hash: expected 64 hex characters")
    _need(d, "tokenizer.vocab_size", int)
    layers = _need(d, "topology.layers", int)
    _need(d, "topology.hidden", int)
    specs = _need(d, "topology.layer_specs", list)
    if len(specs) != layers:
        raise ValueError("topology.layer_specs: one entry per layer")
    total = _need(d, "addressing.neuron_count", int)
    ranges = _need(d, "addressing.ranges", list)
    nxt = 0
    for i, r in enumerate(ranges):
        if r.get("id_base") != nxt or not isinstance(r.get("count"), int) or r["count"] <= 0:
            raise ValueError(f"addressing.ranges[{i}]: ranges must be contiguous from 0 with positive counts")
        if not (0 <= r.get("layer", -1) < layers):
            raise ValueError(f"addressing.ranges[{i}].layer: out of range")
        nxt += r["count"]
    if nxt != total:
        raise ValueError("addressing.neuron_count: does not equal the sum of range counts")
    if total >= 2**32:
        raise ValueError("addressing.neuron_count: neuron ids must fit u32")
    unknown = set(_need(d, "sites", list)) - SITES
    if unknown:
        raise ValueError(f"sites: unknown site names {sorted(unknown)}")


def compare(a: dict, b: dict) -> dict:
    if (a["identity"]["repo"], a["identity"]["base_model"]) != (b["identity"]["repo"], b["identity"]["base_model"]):
        return {"result": "blocked", "fields": ["identity"]}
    blocked = []
    if a["topology"] != b["topology"]:
        blocked.append("topology")
    if a["addressing"] != b["addressing"]:
        blocked.append("addressing")
    if blocked:
        return {"result": "blocked", "fields": blocked}
    marked = []
    if a["identity"]["revision"] != b["identity"]["revision"]:
        marked.append("revision")
    if a["precision"] != b["precision"]:
        marked.append("dtype")
    if a["tokenizer"] != b["tokenizer"]:
        marked.append("tokenizer")
    if marked:
        return {"result": "marked", "fields": sorted(marked)}
    return {"result": "exact", "fields": []}


def neuron_id(d: dict, kind: str, layer: int, group: int, index: int) -> int:
    for r in d["addressing"]["ranges"]:
        if (r["kind"], r["layer"], r["group"]) == (kind, layer, group):
            if not 0 <= index < r["count"]:
                raise ValueError("index out of range")
            return r["id_base"] + index
    raise ValueError("no such range")


def address_of(d: dict, nid: int) -> tuple[str, int, int, int]:
    ranges = d["addressing"]["ranges"]
    lo, hi = 0, len(ranges) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        r = ranges[mid]
        if nid < r["id_base"]:
            hi = mid - 1
        elif nid >= r["id_base"] + r["count"]:
            lo = mid + 1
        else:
            return r["kind"], r["layer"], r["group"], nid - r["id_base"]
    raise ValueError("neuron id out of range")
```

- [ ] **Step 4: Write the real descriptor and freeze the fixture hashes**

In the sandbox, fetch `https://huggingface.co/Qwen/Qwen3.5-4B/resolve/851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a/tokenizer.json` and `config.json` (revision read on 2026-12-26; confirm it is still the model's main commit and use whatever commit you pin consistently). Compute `sha256sum tokenizer.json`. Build `descriptors/qwen3.5-4b/bf16.json` with: repo `Qwen/Qwen3.5-4B`, the revision, base model `qwen3.5-4b`, variant `bf16`, dtype `bf16`, vocab size 248,320 (from `config.json` `text_config.vocab_size`), 32 layers, hidden 2,560, per-layer `kinds` `["linear_attention","mlp"]` or `["full_attention","mlp"]` from `text_config.layer_types`, MLP width 9,216, experts 0, expert width 0, activation `silu_gated`, 32 ranges of 9,216 (`id_base = layer * 9216`), sites `["resid_pre","resid_post","mlp_in","mlp_act","mlp_out","attn_pattern"]`, licence `apache-2.0`, then `meta.hash` from `descriptor_hash`. Write `hashes.json` for the two fixtures from `descriptor_hash`.

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run pytest -q tests/test_descriptor.py'`
Expected: PASS.

- [ ] **Step 5: Write the spec**

`specs/descriptor.md` sections, each stating encoding, types and versioning at byte level:
1. Purpose and where copies live (datasets, packs, engine `hello`), from spec 4.1.
2. File encoding: UTF-8 JSON; the canonical form (the rule in Global constraints, with worked examples of key order and string escaping, including `"\u001f"` and a non-ASCII string); integers only, range 0 to 2^53 - 1.
3. Members table: every member, type, meaning, allowed values (copy the Interfaces block above).
4. Neuron addressing: ranges, the dense u32 id, how to map both ways, the MoE layout (ranges per layer and expert, sorted by layer then group), the 2^32 limit.
5. Hash: algorithm, what is excluded, why (the file can carry its own hash).
6. Comparison rule: the table from spec 4.1 plus the identity and addressing rows above, with each case's effect on live features.
7. Versioning: `schema` names a major version; readers refuse unknown majors; additive members need a new minor recorded as `nx.descriptor/1.1` and readers of `/1` ignore unknown members only inside `meta`.
8. Fixtures and the reference implementation, and the rule that any other implementation must reproduce `hashes.json` and `compare_cases.json`.

- [ ] **Step 6: Commit**

```bash
git add specs/descriptor.md specs/fixtures/descriptor descriptors tools/py/nx_tools/descriptor.py tools/py/tests/test_descriptor.py
git commit -s -m "spec: model descriptor at byte level, reference code, Qwen3.5-4B descriptor"
```

**Done check:** `uv run pytest tests/test_descriptor.py` passes in the sandbox; `descriptors/qwen3.5-4b/bf16.json` validates and its `meta.hash` matches; the spec covers every member and the comparison rule.

---

### Task T3: Engine API spec

**Files:**
- Create: `specs/engine-api.md`
- Create: `tools/py/nx_tools/engine_msgs.py`, `tools/py/nx_tools/recording.py`, `tools/py/tests/test_engine_msgs.py`
- Create: `tools/py/nx_tools/make_recordings.py`
- Create: `specs/fixtures/engine/hello_exact.nxr`, `specs/fixtures/engine/hello_dtype.nxr`, `specs/fixtures/engine/read_topk.nxr`, `specs/fixtures/engine/README.json`

**Interfaces:**
- Consumes: T1; descriptor rules from Global constraints (T2 runs in parallel; use the Qwen3.5-4B descriptor shape from T2's Interfaces block, and re-run `make_recordings.py` against `descriptors/qwen3.5-4b/bf16.json` after T2 merges if they land in either order).
- Produces (normative for A5, B2, D1, D2, and M3):
  - Every message is one MessagePack map with string keys. Requests: `{"v": 1, "id": uint, "op": str, ...op fields}`. Responses: `{"v": 1, "id": uint, "ok": true, "result": map}` or `{"v": 1, "id": uint, "ok": false, "error": {"code": str, "message": str}}`. Stream events (generate): `{"v": 1, "id": uint, "event": str, ...}`.
  - Tensor: `{"dtype": "f32"|"f16"|"bf16"|"u32"|"i32"|"u8", "shape": [uint], "data": bin}` (little-endian, C order, `len(data) == prod(shape) * size(dtype)`).
  - `hello` result: `{"descriptor": map, "descriptor_hash": str, "engine": {"name": str, "commit": str}, "sites": [str], "ops": [str], "reducers": [str], "limits": {"max_batch": uint, "max_capture_bytes": uint}}`.
  - Selector: `{"layers": [uint]|nil, "groups": [uint]|nil, "neurons": [uint]|nil, "positions": "all"|"last"|[uint]}`; `neurons` are dense neuron ids.
  - Reducer: `{"kind": "values"}`, `{"kind": "topk", "k": uint}`, `{"kind": "above", "t": float}`, `{"kind": "mean"}`, `{"kind": "max"}`.
  - `read` request fields: `"site": str, "selector": map, "reducer": map, "prompt": {"text": str}|{"tokens": [uint]}`; `topk` result: `{"tokens": [uint], "neurons": tensor u32 [P, k], "values": tensor f32 [P, k]}`.
  - `write`, `generate`, `cancel` defined in the spec text with the same conventions (arguments from spec 4.2); no M1 code depends on their fields.
  - Framing: WebSocket, one message per binary frame; local socket, `u32` LE byte length then the message.
  - Recording file `.nxr`: bytes `4E 58 52 31` ("NXR1"), then records `[u8 direction][u32 LE length][message bytes]`, direction 0 = request, 1 = response or event. Requests appear in the order sent, each followed by its responses and events.
  - Recorded engine rule: on a request, find the next unconsumed recorded request equal to it after removing `id` (maps compare as unordered key sets, other values exactly); answer with the recorded responses, `id` rewritten to the live request's id. No match: `{"ok": false, "error": {"code": "not_recorded", ...}}`.
  - Python: `encode(msg: dict) -> bytes`, `decode(b: bytes) -> dict`, `tensor(arr: np.ndarray) -> dict`, `untensor(t: dict) -> np.ndarray`, `validate_request(msg)`, `validate_response(msg)`; `recording.write(path, records: list[tuple[int, bytes]])`, `recording.read(path) -> list[tuple[int, bytes]]`.

- [ ] **Step 1: Write the failing tests**

`tools/py/tests/test_engine_msgs.py`:
```python
from pathlib import Path
import numpy as np
import pytest
from nx_tools import engine_msgs as E, recording as R

FIX = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "engine"

def test_tensor_round_trip():
    a = np.arange(12, dtype=np.float32).reshape(3, 4)
    t = E.tensor(a)
    assert t["dtype"] == "f32" and t["shape"] == [3, 4] and len(t["data"]) == 48
    assert np.array_equal(E.untensor(t), a)

def test_untensor_rejects_wrong_length():
    with pytest.raises(ValueError):
        E.untensor({"dtype": "f32", "shape": [2], "data": b"\0" * 7})

def test_request_needs_v_id_op():
    with pytest.raises(ValueError):
        E.validate_request({"v": 1, "op": "hello"})
    E.validate_request({"v": 1, "id": 7, "op": "hello"})

def test_read_topk_validates():
    msg = {"v": 1, "id": 2, "op": "read", "site": "mlp_act",
           "selector": {"layers": None, "groups": None, "neurons": None, "positions": "all"},
           "reducer": {"kind": "topk", "k": 8}, "prompt": {"text": "the cat sat"}}
    E.validate_request(msg)
    assert E.decode(E.encode(msg)) == msg

def test_recording_round_trip(tmp_path):
    recs = [(0, E.encode({"v": 1, "id": 1, "op": "hello"})), (1, E.encode({"v": 1, "id": 1, "ok": True, "result": {}}))]
    p = tmp_path / "x.nxr"
    R.write(p, recs)
    assert p.read_bytes()[:4] == b"NXR1"
    assert R.read(p) == recs

def test_recording_rejects_truncation(tmp_path):
    p = tmp_path / "t.nxr"
    R.write(p, [(0, b"\x80")])
    p.write_bytes(p.read_bytes()[:-1])
    with pytest.raises(ValueError):
        R.read(p)

@pytest.mark.parametrize("name", ["hello_exact.nxr", "hello_dtype.nxr", "read_topk.nxr"])
def test_fixtures_are_valid(name):
    for direction, raw in R.read(FIX / name):
        msg = E.decode(raw)
        (E.validate_request if direction == 0 else E.validate_response)(msg)
```

- [ ] **Step 2: Run to see failures**

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run pytest -q tests/test_engine_msgs.py'`
Expected: FAIL on import.

- [ ] **Step 3: Implement messages and recordings**

`tools/py/nx_tools/engine_msgs.py`:
```python
"""Reference encoder and validator for specs/engine-api.md."""
import msgpack
import numpy as np

DTYPES = {"f32": np.float32, "f16": np.float16, "u32": np.uint32, "i32": np.int32, "u8": np.uint8}
OPS = {"hello", "read", "write", "generate", "cancel"}
REDUCERS = {"values", "topk", "above", "mean", "max"}


def encode(msg: dict) -> bytes:
    return msgpack.packb(msg, use_bin_type=True)


def decode(b: bytes) -> dict:
    msg = msgpack.unpackb(b, raw=False, strict_map_key=True)
    if not isinstance(msg, dict):
        raise ValueError("message must be a map")
    return msg


def tensor(a: np.ndarray) -> dict:
    for name, dt in DTYPES.items():
        if a.dtype == dt:
            return {"dtype": name, "shape": list(a.shape), "data": np.ascontiguousarray(a).astype(a.dtype.newbyteorder("<")).tobytes()}
    raise ValueError(f"unsupported dtype {a.dtype}")


def untensor(t: dict) -> np.ndarray:
    if t.get("dtype") == "bf16":
        raw = np.frombuffer(t["data"], dtype="<u2").astype(np.uint32) << 16
        n = int(np.prod(t["shape"], dtype=np.int64))
        if raw.size != n:
            raise ValueError("tensor data length does not match shape")
        return raw.view(np.float32).reshape(t["shape"])
    dt = np.dtype(DTYPES[t["dtype"]]).newbyteorder("<")
    n = int(np.prod(t["shape"], dtype=np.int64))
    if len(t["data"]) != n * dt.itemsize:
        raise ValueError("tensor data length does not match shape")
    return np.frombuffer(t["data"], dtype=dt).reshape(t["shape"])


def _base(msg: dict):
    if msg.get("v") != 1:
        raise ValueError("v: must be 1")
    if not isinstance(msg.get("id"), int) or msg["id"] < 0:
        raise ValueError("id: must be a non-negative integer")


def validate_request(msg: dict) -> None:
    _base(msg)
    op = msg.get("op")
    if op not in OPS:
        raise ValueError(f"op: unknown {op!r}")
    if op == "read":
        for k in ("site", "selector", "reducer", "prompt"):
            if k not in msg:
                raise ValueError(f"read.{k}: missing")
        if msg["reducer"].get("kind") not in REDUCERS:
            raise ValueError("read.reducer.kind: unknown")
        if msg["reducer"]["kind"] == "topk" and not isinstance(msg["reducer"].get("k"), int):
            raise ValueError("read.reducer.k: required for topk")


def validate_response(msg: dict) -> None:
    _base(msg)
    if "event" in msg:
        return
    if msg.get("ok") is True:
        if not isinstance(msg.get("result"), dict):
            raise ValueError("result: must be a map")
        return
    if msg.get("ok") is False:
        e = msg.get("error")
        if not isinstance(e, dict) or not isinstance(e.get("code"), str):
            raise ValueError("error.code: required")
        return
    raise ValueError("ok: required")
```

`tools/py/nx_tools/recording.py`:
```python
"""Reader and writer for .nxr engine recordings (specs/engine-api.md, section Recordings)."""
import struct
from pathlib import Path

MAGIC = b"NXR1"


def write(path, records):
    out = bytearray(MAGIC)
    for direction, raw in records:
        if direction not in (0, 1):
            raise ValueError("direction must be 0 or 1")
        out += struct.pack("<BI", direction, len(raw)) + raw
    Path(path).write_bytes(bytes(out))


def read(path):
    b = Path(path).read_bytes()
    if b[:4] != MAGIC:
        raise ValueError("not an NXR1 recording")
    at, recs = 4, []
    while at < len(b):
        if at + 5 > len(b):
            raise ValueError("truncated record header")
        direction, n = struct.unpack_from("<BI", b, at)
        at += 5
        if direction not in (0, 1) or at + n > len(b):
            raise ValueError("truncated or invalid record")
        recs.append((direction, b[at:at + n]))
        at += n
    return recs
```

- [ ] **Step 4: Generate the fixture recordings**

`tools/py/nx_tools/make_recordings.py` builds three recordings from `descriptors/qwen3.5-4b/bf16.json` and writes `README.json` describing each (what request, what answer, `"synthetic": true`):
- `hello_exact.nxr`: `hello` request; response with the descriptor unchanged, engine `{"name": "synthetic", "commit": "none"}`, sites from the descriptor, ops `["hello","read"]`, reducers `["topk"]`, limits `{"max_batch": 1, "max_capture_bytes": 1048576}`.
- `hello_dtype.nxr`: same with `precision.dtype` set to `"q4_k_m"` and `meta.hash` recomputed, so the comparison is `marked` on `dtype`.
- `read_topk.nxr`: `hello` exchange, then a `read` on site `mlp_act`, positions `all`, reducer `topk` k 16, prompt text `"The cat sat on the mat."`; the response holds `tokens` (any 7 ids below the vocab size), `neurons` u32 [7, 16] and `values` f32 [7, 16] from `numpy.random.default_rng(20261226)`, neuron ids below 294,912. The values are synthetic and every surface that shows them labels them as a synthetic recording.

Keys are written in sorted order so the recordings are byte-stable. Run it: `scripts/sandbox/run.sh 'cd tools/py && uv run python -m nx_tools.make_recordings ../../specs/fixtures/engine'`, then copy the four files back into the repo (base64 through `run.sh` and the Write tool for the JSON; for binary files, `scripts/sandbox/run.sh 'base64 -w0 specs/fixtures/engine/x.nxr'` and decode locally with `base64 -d`).

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run pytest -q tests/test_engine_msgs.py'`
Expected: PASS.

- [ ] **Step 5: Write the spec**

`specs/engine-api.md` sections:
1. Scope: the engine-neutral operations from spec 4.2; message definitions are separate from transport.
2. Encoding decision: MessagePack, and why: Blood's `pkg/msgpack` has a zero-copy bounded reader and a `bin` type for tensors, Python and Rust readers are standard; CBOR's typed arrays are not needed because tensors are raw `bin`; protobuf needs schema compilation in three languages. Rejected: CBOR, protobuf.
3. Message envelope, ids, errors (codes: `bad_request`, `unsupported_site`, `unsupported_op`, `too_large`, `not_recorded`, `cancelled`, `internal`).
4. Tensors.
5. `hello`, `read`, `write`, `generate`, `cancel`: every field, type, and meaning; reducers; selectors; per-row interventions; streaming events (`token`, `reads`, `done`); backpressure (the client acknowledges events with `{"op": "ack", "id", "upto"}`), cancel semantics.
6. Site vocabulary from spec 4.2 and how an engine reports gaps in `hello`.
7. Transports: WebSocket binary frames through the box agent tunnel; local socket with u32 length prefix; limits (`max_capture_bytes`).
8. Handshake check against the pack descriptor, citing `specs/descriptor.md` comparison.
9. Recordings: the `.nxr` layout and the recorded-engine matching rule.
10. Versioning: `v` is the major version; unknown request fields are errors, unknown response fields are ignored.

- [ ] **Step 6: Commit**

```bash
git add specs/engine-api.md specs/fixtures/engine tools/py/nx_tools/engine_msgs.py tools/py/nx_tools/recording.py tools/py/nx_tools/make_recordings.py tools/py/tests/test_engine_msgs.py
git commit -s -m "spec: engine API messages, framing and recordings, with fixtures"
```

**Done check:** pytest passes; the three recordings exist and validate; the spec defines every operation in spec 4.2.

---

### Task T4: Canonical dataset spec

**Files:**
- Create: `specs/dataset.md`
- Create: `tools/py/nx_tools/dataset.py`, `tools/py/nx_tools/validate_dataset.py`, `tools/py/tests/test_dataset.py`
- Create: `tools/py/nx_tools/make_tiny_dataset.py`, `specs/fixtures/dataset/tiny/` (generated, a few KB)

**Interfaces:**
- Consumes: T1; descriptor rules (Global constraints, T2 Interfaces block).
- Produces (normative for A1, A2, B1):
  - Layout of one dataset directory:
    ```
    descriptor.json                      descriptor (specs/descriptor.md)
    manifest.json                        {"schema": "nx.dataset/1", "descriptor_hash": str, "params": {"link_window": 4},
                                          "enums": {name: [str]}, "shards": [shard], "sources": [source]}
    tables/neurons/L{ll}.arrow           one per (layer, group); ll = 2-digit layer, MoE adds G{ggg}
    arrays/layout/L{ll}.safetensors      "xy" f32 [n, 2] in [0, 1]; optional "cell" u32 [n]; metadata {"grid": "WxH", "method": str}
    tables/lenses.arrow                  one row per lens
    tables/lens/L{ll}.arrow
    tables/links/L{ll}.arrow             rows whose source is in layer ll
    tables/stats/L{ll}.arrow
    tables/vocab.arrow
    mirror/parquet/...                   same relative paths with .parquet, same rows
    ```
  - Shard entry: `{"table": str, "layer": int, "group": int, "path": str, "rows": int, "sha256": str, "provenance": {"schema": "nx.dataset/1", "descriptor_hash": str, "producer": str, "engine": {"name": str, "commit": str}|null, "dtype": str, "design": str, "prompt_set_hash": str|null, "seeds": [int]|null, "conformance": map|null}}`. A shard is finished when it is listed.
  - Arrow schemas (column: type):
    - `neurons`: `neuron: uint32, layer: uint32, group: uint32, index: uint32, kind: utf8`
    - `lenses`: `lens: uint32, name: utf8, kind: utf8, source: utf8, score: utf8` (`score` names what the lens score means, empty if none)
    - `lens`: `lens: uint32, neuron: uint32, pole: uint8, rank: uint16, token: uint32, score: float32 (nullable)`
    - `links`: `source: uint32, target: uint32, sign: int8, weight: float32, kind: utf8` (`kind` is `weights_only` or `routing_weighted`)
    - `stats`: `neuron: uint32, pole: uint8, stat: dictionary<int32, utf8>, value: float64`
    - `vocab`: `token: uint32, text: utf8`
  - Pole codes: 0 positive, 1 negative, 255 not pole-specific.
  - Rows sorted by `neuron` (then `lens`, `pole`, `rank` for `lens`; `source`, `target` for `links`; `stat` for `stats`).
  - Python: `SCHEMAS: dict[str, pa.Schema]`; `write_table(root, rel_path, table)` (Arrow IPC file, uncompressed, plus the parquet mirror); `write_layout(root, layer, xy, cell=None, grid=None, method=...)`; `write_manifest(root, manifest)`; `validate(root) -> list[str]` (empty list means valid; checks hashes, schemas, row counts, sort order, id ranges against the descriptor, `|layer(target) - layer(source)| <= link_window` and `!= 0` for `weights_only` links, token ids below `vocab_size`, poles in {0, 1, 255}).

- [ ] **Step 1: Write the failing tests**

`tools/py/tests/test_dataset.py`:
```python
import json, shutil
from pathlib import Path
import pyarrow as pa
import pyarrow.ipc as ipc
from nx_tools import dataset as DS
from nx_tools.make_tiny_dataset import build

def test_tiny_dataset_validates(tmp_path):
    root = tmp_path / "tiny"
    build(root)
    assert DS.validate(root) == []

def test_validator_catches_link_outside_window(tmp_path):
    root = tmp_path / "tiny"
    build(root, bad_link=True)
    errs = DS.validate(root)
    assert any("link_window" in e for e in errs)

def test_validator_catches_hash_mismatch(tmp_path):
    root = tmp_path / "tiny"
    build(root)
    p = root / "tables" / "vocab.arrow"
    p.write_bytes(p.read_bytes() + b"\0")
    assert any("sha256" in e for e in DS.validate(root))

def test_parquet_mirror_matches_arrow(tmp_path):
    import pyarrow.parquet as pq
    root = tmp_path / "tiny"
    build(root)
    a = ipc.open_file(root / "tables" / "lens" / "L00.arrow").read_all()
    b = pq.read_table(root / "mirror" / "parquet" / "tables" / "lens" / "L00.parquet")
    assert a.equals(b.cast(a.schema))

def test_committed_fixture_is_current(tmp_path):
    root = tmp_path / "tiny"
    build(root)
    fix = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "dataset" / "tiny"
    for f in sorted(p.relative_to(root) for p in root.rglob("*") if p.is_file()):
        assert (fix / f).read_bytes() == (root / f).read_bytes(), str(f)
```

- [ ] **Step 2: Run to see failures**

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run pytest -q tests/test_dataset.py'`
Expected: FAIL on import.

- [ ] **Step 3: Implement `dataset.py` and `make_tiny_dataset.py`**

`dataset.py` holds `SCHEMAS` exactly as in Interfaces, `write_table` (`pa.ipc.new_file` with `pa.ipc.IpcWriteOptions(compression=None)`, then `pyarrow.parquet.write_table` to the mirror path; returns `(rows, sha256)` of the Arrow file), `write_layout` (`safetensors.numpy.save_file({"xy": xy.astype("<f4"), "cell": cell.astype("<u4")}, path, metadata={"grid": ..., "method": ...})`), `write_manifest` (pretty JSON is fine here: the dataset manifest is not hashed), and `validate`. `validate` reads `descriptor.json` and checks it with `nx_tools.descriptor.validate`, compares `manifest.descriptor_hash` with the descriptor's hash, recomputes every shard's SHA-256, opens each table and compares the schema, row count and sort order, and applies the id, pole, token and window rules. Each failure is one string naming the file and rule (for example `"tables/links/L00.arrow: link_window: source layer 0 target layer 3 exceeds 2"`).

`make_tiny_dataset.py` builds a dataset for `specs/fixtures/descriptor/dense_min.json` (2 layers x 8 neurons) with deterministic content: layout `xy[i] = ((i % 4 + 0.5) / 4, (i // 4 + 0.5) / 2)`, cell `i`; lenses `steer` (id 0, 3 tokens per pole) and `measured_drivers` (id 1, 2 tokens per pole, scores); links from each layer-0 neuron to two layer-1 neurons with weights `±(i + 1) / 10`, `link_window` 1 (the tiny model has two layers); stats `steer_kl` per pole and `supported_BH` 0 or 1; a vocab of 32 tokens `tok0 .. tok31` with token 5 `" cat"` and token 6 `"\n"`. `bad_link=True` sets `link_window` to 0 so every link breaks it. All randomness is replaced by these formulas so the files are byte-stable; write the committed fixture with `build(Path("specs/fixtures/dataset/tiny"))`.

- [ ] **Step 4: Run the tests to pass, commit the fixture**

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run python -c "from pathlib import Path; from nx_tools.make_tiny_dataset import build; build(Path(\"../../specs/fixtures/dataset/tiny\"))" && uv run pytest -q tests/test_dataset.py'`
Expected: PASS. Copy the fixture tree back (tar plus base64 through `run.sh`).

- [ ] **Step 5: Write the spec**

`specs/dataset.md`: purpose (source of truth, packer input, spec 4.3); directory layout; every table with column types, sort order, nullability and examples; the safetensors layout (8-byte LE header length, JSON header with `dtype`, `shape`, `data_offsets`, `__metadata__`; dtypes used: `F32`, `U32`, `F16`, `BF16`); poles; lenses table and the lens kinds used so far (`steer`, `logit`, `s`, `r`, `jpp`, `catalog_s`, `measured_drivers`); stats names and `enums`; links and the window rule; sharding (per layer, per expert block for MoE) and resumption from the manifest; provenance fields; the parquet mirror; MoE notes (group ids, expert-blocked links); versioning (`nx.dataset/1`; readers refuse other majors; new tables and new lens kinds are additive).

- [ ] **Step 6: Commit**

```bash
git add specs/dataset.md specs/fixtures/dataset tools/py/nx_tools/dataset.py tools/py/nx_tools/validate_dataset.py tools/py/nx_tools/make_tiny_dataset.py tools/py/tests/test_dataset.py
git commit -s -m "spec: canonical dataset layout and tables, validator, tiny fixture"
```

`validate_dataset.py` is the CLI wrapper: `uv run python -m nx_tools.validate_dataset <dir>` prints each error and exits 1 if any.

**Done check:** pytest passes; the tiny fixture validates; the spec names every table, type and rule above.

---

### Task T5: App pack spec and non-Blood validator

**Files:**
- Create: `specs/pack-format.md`
- Create: `tools/py/nx_tools/pack_ref.py`, `tools/py/nx_tools/validate_pack.py`, `tools/py/tests/test_pack.py`
- Create: `tools/py/nx_tools/make_tiny_pack.py`, `specs/fixtures/pack/tiny_none/`, `specs/fixtures/pack/tiny_zstd/`, `specs/fixtures/pack/bad/` (damaged variants)

**Interfaces:**
- Consumes: T1; canonical JSON and descriptor rules (Global constraints, T2 Interfaces block); `specs/fixtures/descriptor/dense_min.json` (write it here first if T2 has not merged yet; T2 owns the file, so keep the content identical to T2's Interfaces block and let T2's version win on merge).
- Produces (normative for A3, B1, B2, D2):
  - Pack directory: `manifest.json` and `seg/NNNN.bin` (4-digit, from 0000). A web pack is the same files under a URL prefix.
  - `manifest.json` is canonical JSON (its bytes equal `canonical_json(parsed)`), members:
    `format` `"nx.pack"`, `version` int, `min_reader` int, `descriptor` object, `descriptor_hash` str,
    `params` `{"link_window", "map_tokens_per_pole", "map_links_per_direction", "lod_grid", "xy_scale"}` (ints; M1 values 4, 6, 6, 24, 65535),
    `lenses` `[{"id": int, "name": str, "kind": str, "score": str}]`, `default_lens` int, `stats` `[str]` (index = stat id), `enums` `{str: [str]}`,
    `vocab` `{"local_count": int, "block": int}`, `index` `{"block": int}`,
    `segments` `[{"path": str, "size": int, "sha256": str}]`,
    `chunks` `[{"tier": "overview"|"map"|"detail", "kind": str, "key": str, "seg": int, "offset": int, "length": int, "raw_length": int, "codec": "none"|"zstd", "sha256": str}]`,
    `sources` `[{"name": str, "revision": str, "licence": str}]`, `notices` `[str]`.
  - Chunk order in `chunks`: overview, map chunks by key, detail by key, vocab by key, token index by key. Keys: `overview`; `L{ll}` (dense) or `L{ll}G{ggg}` (MoE); `D{first:010}`; `V{first:08}`; `T{first:08}`.
  - `sha256` covers the stored bytes (`length` bytes at `offset` in segment `seg`); `raw_length` is the decoded length. A chunk never spans segments; a segment is at most 25,165,824 bytes.
  - Raw chunk encoding:
    ```
    0   4   magic "NXC1"
    4   2   u16 kind: 1 overview, 2 map_layer, 3 detail_block, 4 vocab_block, 5 token_index
    6   2   u16 reserved, 0
    8   4   u32 column count C
    12  4   u32 reserved, 0
    16  40*C column directory, per column:
            0..16  name, ASCII [a-z0-9_], NUL padded, unique in the chunk
            16     u8 dtype: 1 u8, 2 i8, 3 u16, 4 i16, 5 u32, 6 i32, 7 u64, 8 i64, 9 f32, 10 f64
            17..24 reserved, 0
            24..32 u64 element count
            32..40 u64 byte offset from chunk start, multiple of 8
    data    columns in directory order at their offsets, ascending, non-overlapping, zero padding to 8
    total   end of the last column rounded up to 8
    ```
  - Columns per kind (n = neurons in the range, K = `map_tokens_per_pole`, M = `map_links_per_direction`; pad value for ids is 0xFFFFFFFF):
    - overview: `r_supported` u32[R], `r_bright` u8[R] (R = descriptor ranges); `lod_range` u32[Q], `lod_x` u16[Q], `lod_y` u16[Q], `lod_n` u32[Q], `lod_b` u8[Q] (non-empty coarse cells of a `lod_grid` x `lod_grid` grid per range, sorted by range then y then x; x and y are cell centres scaled by `xy_scale`); `top_id` u32[B], `top_b` u8[B] (B <= 512 brightest neurons, by brightness descending then id).
    - map_layer: `x` u16[n], `y` u16[n] (layout x and y times `xy_scale`, rounded); `flags` u8[n] (bit 0 positive pole supported, bit 1 negative pole supported, bit 2 present in the catalog); `bright` u8[n]; `tok` u32[n*2*K] (local token ids of the default lens, index `(i*2 + pole)*K + rank`); `lnk` u32[n*2*M] (target neuron ids, index `(i*2 + dir)*M + rank`, dir 0 forward, 1 backward, ranked by absolute weight); `lnk_w` i8[n*2*M] (`round(127 * w / lnk_scale)`, signed); `lnk_scale` f32[1].
    - detail_block: `ids` u32[2] (first id, count m); `lens_nid` u32[r], `lens_id` u8[r], `lens_pole` u8[r], `lens_tok` u32[r] (local ids), `lens_score` f32[r] (NaN when the lens has no score), rows sorted by neuron, lens, pole, rank; `link_src` u32[l], `link_dst` u32[l], `link_w` f32[l] (signed weight), sorted by source, then absolute weight descending; `stat_nid` u32[s], `stat_pole` u8[s], `stat_id` u16[s], `stat_v` f32[s], sorted by neuron, stat, pole.
    - vocab_block: `ids` u32[2] (first local id, count); `global` u32[count] (tokenizer ids, ascending); `txt_off` u32[count+1]; `txt` u8[...] (UTF-8).
    - token_index: `ids` u32[2]; `post_off` u32[count+1]; `post_nid` u32[p]; `post_lens` u8[p]; `post_pole` u8[p]; postings of each token sorted by lens, then the token's rank in that neuron's list, then neuron id.
  - Local vocabulary: every token id referenced by any lens row, sorted by tokenizer id; local id = position.
  - Reader rules: refuse `min_reader` above the reader's version; refuse unknown `format`; ignore unknown manifest members; refuse unknown chunk kinds only when the app asks for them.
  - Python: `encode_chunk(kind: int, cols: list[tuple[str, np.ndarray]]) -> bytes`, `decode_chunk(raw: bytes) -> tuple[int, dict[str, np.ndarray]]`, `PackWriter(out_dir, seg_limit=25165824)` with `add(tier, kind_name, key, raw, codec) -> dict` and `finish(manifest_base: dict) -> dict`, `read_chunk(pack_dir, manifest, entry) -> bytes` (verifies), `validate(pack_dir) -> list[str]`.

- [ ] **Step 1: Write the failing tests**

`tools/py/tests/test_pack.py`:
```python
import json, shutil
from pathlib import Path
import numpy as np
import pytest
from nx_tools import pack_ref as P
from nx_tools.make_tiny_pack import build

def test_chunk_round_trip():
    cols = [("x", np.arange(5, dtype="<u2")), ("w", np.array([-1, 2], dtype="i1")), ("s", np.array([1.5], dtype="<f4"))]
    raw = P.encode_chunk(2, cols)
    assert raw[:4] == b"NXC1" and len(raw) % 8 == 0
    kind, got = P.decode_chunk(raw)
    assert kind == 2
    for name, arr in cols:
        assert np.array_equal(got[name], arr)

def test_decode_rejects_misaligned_offset():
    raw = bytearray(P.encode_chunk(1, [("a", np.zeros(3, dtype="<u4"))]))
    raw[16 + 32] += 1
    with pytest.raises(ValueError, match="offset"):
        P.decode_chunk(bytes(raw))

@pytest.mark.parametrize("codec", ["none", "zstd"])
def test_tiny_pack_validates(tmp_path, codec):
    out = tmp_path / codec
    build(out, codec=codec)
    assert P.validate(out) == []

def test_manifest_must_be_canonical(tmp_path):
    out = tmp_path / "p"
    build(out, codec="none")
    m = json.loads((out / "manifest.json").read_text())
    (out / "manifest.json").write_text(json.dumps(m, indent=1))
    assert any("canonical" in e for e in P.validate(out))

def test_flipped_byte_is_caught(tmp_path):
    out = tmp_path / "p"
    build(out, codec="zstd")
    seg = out / "seg" / "0000.bin"
    b = bytearray(seg.read_bytes()); b[40] ^= 0xFF; seg.write_bytes(bytes(b))
    assert any("sha256" in e for e in P.validate(out))

def test_segment_limit_splits(tmp_path):
    out = tmp_path / "p"
    build(out, codec="none", seg_limit=4096)
    assert len(list((out / "seg").iterdir())) > 1
    assert P.validate(out) == []

def test_committed_fixtures_are_current(tmp_path):
    root = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "pack"
    for codec in ("none", "zstd"):
        out = tmp_path / codec
        build(out, codec=codec)
        for f in sorted(p.relative_to(out) for p in out.rglob("*") if p.is_file()):
            assert (root / f"tiny_{codec}" / f).read_bytes() == (out / f).read_bytes(), f"{codec}/{f}"
```

- [ ] **Step 2: Run to see failures**

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run pytest -q tests/test_pack.py'`
Expected: FAIL on import.

- [ ] **Step 3: Implement the reference writer, reader and validator**

`tools/py/nx_tools/pack_ref.py`:
```python
"""Reference writer, reader and validator for specs/pack-format.md. Kept independent of Blood on purpose."""
import hashlib, json
from pathlib import Path
import numpy as np
import zstandard
from .descriptor import canonical_json, descriptor_hash

READER_VERSION = 1
MAGIC = b"NXC1"
KINDS = {"overview": 1, "map_layer": 2, "detail_block": 3, "vocab_block": 4, "token_index": 5}
DTYPES = {1: "u1", 2: "i1", 3: "<u2", 4: "<i2", 5: "<u4", 6: "<i4", 7: "<u8", 8: "<i8", 9: "<f4", 10: "<f8"}
CODE_OF = {np.dtype(v).str: k for k, v in DTYPES.items()}
SEG_LIMIT = 25_165_824


def _pad8(n):
    return (n + 7) & ~7


def encode_chunk(kind: int, cols) -> bytes:
    head = bytearray(MAGIC + kind.to_bytes(2, "little") + b"\0\0" + len(cols).to_bytes(4, "little") + b"\0" * 4)
    at = _pad8(16 + 40 * len(cols))
    body, entries = [], []
    for name, arr in cols:
        a = np.ascontiguousarray(arr)
        code = CODE_OF.get(a.dtype.newbyteorder("<").str if a.dtype.itemsize > 1 else a.dtype.str)
        if code is None or not name or len(name) > 16 or not all(c.isdigit() or c.islower() or c == "_" for c in name):
            raise ValueError(f"bad column {name!r} {a.dtype}")
        data = a.astype(np.dtype(DTYPES[code])).tobytes()
        entries.append(name.encode().ljust(16, b"\0") + bytes([code]) + b"\0" * 7 + a.size.to_bytes(8, "little") + at.to_bytes(8, "little"))
        body.append((at, data))
        at = _pad8(at + len(data))
    out = bytearray(head + b"".join(entries))
    out += b"\0" * (_pad8(len(out)) - len(out))
    for off, data in body:
        out += b"\0" * (off - len(out)) + data
    out += b"\0" * (_pad8(len(out)) - len(out))
    return bytes(out)


def decode_chunk(raw: bytes):
    if len(raw) < 16 or raw[:4] != MAGIC or len(raw) % 8:
        raise ValueError("chunk header: bad magic or length")
    kind = int.from_bytes(raw[4:6], "little")
    n = int.from_bytes(raw[8:12], "little")
    if 16 + 40 * n > len(raw):
        raise ValueError("chunk header: directory past end")
    cols, last_end = {}, _pad8(16 + 40 * n)
    for i in range(n):
        e = raw[16 + 40 * i: 56 + 40 * i]
        name = e[:16].rstrip(b"\0").decode("ascii")
        code, count, off = e[16], int.from_bytes(e[24:32], "little"), int.from_bytes(e[32:40], "little")
        if code not in DTYPES:
            raise ValueError(f"column {name}: unknown dtype {code}")
        if off % 8 or off < last_end:
            raise ValueError(f"column {name}: offset not aligned or overlapping")
        dt = np.dtype(DTYPES[code])
        end = off + count * dt.itemsize
        if end > len(raw):
            raise ValueError(f"column {name}: data past end")
        if name in cols:
            raise ValueError(f"column {name}: duplicate")
        cols[name] = np.frombuffer(raw, dtype=dt, count=count, offset=off)
        last_end = end
    return kind, cols


class PackWriter:
    def __init__(self, out_dir, seg_limit=SEG_LIMIT):
        self.out, self.limit = Path(out_dir), seg_limit
        (self.out / "seg").mkdir(parents=True, exist_ok=True)
        self.segs, self.cur, self.chunks = [], bytearray(), []

    def _flush(self):
        if self.cur:
            path = f"seg/{len(self.segs):04d}.bin"
            (self.out / path).write_bytes(bytes(self.cur))
            self.segs.append({"path": path, "size": len(self.cur), "sha256": hashlib.sha256(self.cur).hexdigest()})
            self.cur = bytearray()

    def add(self, tier, kind_name, key, raw, codec="zstd"):
        stored = zstandard.ZstdCompressor(level=9, write_content_size=True).compress(raw) if codec == "zstd" else raw
        if len(stored) > self.limit:
            raise ValueError(f"chunk {key} larger than the segment limit")
        if len(self.cur) + len(stored) > self.limit:
            self._flush()
        e = {"tier": tier, "kind": kind_name, "key": key, "seg": len(self.segs), "offset": len(self.cur),
             "length": len(stored), "raw_length": len(raw), "codec": codec, "sha256": hashlib.sha256(stored).hexdigest()}
        self.cur += stored
        self.chunks.append(e)
        return e

    def finish(self, manifest_base: dict) -> dict:
        self._flush()
        m = dict(manifest_base, format="nx.pack", version=1, min_reader=1, segments=self.segs, chunks=self.chunks)
        m["descriptor_hash"] = descriptor_hash(m["descriptor"])
        (self.out / "manifest.json").write_bytes(canonical_json(m))
        return m


def read_chunk(pack_dir, manifest, entry) -> bytes:
    seg = manifest["segments"][entry["seg"]]
    with open(Path(pack_dir) / seg["path"], "rb") as f:
        f.seek(entry["offset"]); stored = f.read(entry["length"])
    if len(stored) != entry["length"] or hashlib.sha256(stored).hexdigest() != entry["sha256"]:
        raise ValueError(f"chunk {entry['key']}: sha256 mismatch")
    raw = zstandard.ZstdDecompressor().decompress(stored, max_output_size=entry["raw_length"]) if entry["codec"] == "zstd" else stored
    if len(raw) != entry["raw_length"]:
        raise ValueError(f"chunk {entry['key']}: raw_length mismatch")
    return raw
```

`validate(pack_dir) -> list[str]` (in the same file) checks, in this order, and collects one string per failure: manifest bytes are canonical; `format`, `version`, `min_reader <= READER_VERSION`; `descriptor_hash` matches; every segment exists with the listed size and SHA-256 and is at most 25,165,824 bytes; chunks are in the specified order, inside their segment, non-overlapping; every chunk decodes (sha256, codec, raw_length, header); per kind, the columns listed in Interfaces are present with the listed dtypes and lengths (n from the descriptor range named by the key); every neuron id is below `neuron_count`; every local token id is below `vocab.local_count`; detail blocks cover every neuron exactly once; vocab and token-index blocks cover `0 .. local_count` exactly once; `lnk_w` and `lnk` pads agree (a pad target has weight 0). `validate_pack.py` is the CLI: prints errors, exits 1 if any, prints a size table per tier on success.

`make_tiny_pack.py` builds a pack for `specs/fixtures/descriptor/dense_min.json` from fixed arrays (2 ranges of 8 neurons; lenses `steer` and `measured_drivers`; 12 local tokens with strings `tok0 .. tok11`, local 3 = `" cat"`, local 4 = `"\n"`; vocab block size 8 and index block size 8 so both have two blocks; detail blocks of 4 neurons), with `build(out, codec, seg_limit=SEG_LIMIT)`. `bad/` holds variants written by `make_tiny_pack.py --bad`: `min_reader_2/` (manifest `min_reader` 2), `truncated_manifest/` (manifest cut at half its length), `flipped_chunk/` (one byte flipped in a map chunk), `unknown_dtype/` (a map chunk with dtype 11 and a matching SHA-256 so only the decoder catches it).

- [ ] **Step 4: Generate the fixtures and pass the tests**

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run python -m nx_tools.make_tiny_pack ../../specs/fixtures/pack && uv run pytest -q tests/test_pack.py'`
Expected: PASS. Copy `specs/fixtures/pack/` back.

- [ ] **Step 5: Write the spec**

`specs/pack-format.md`: purpose and tiers (spec 4.4); the directory and URL layout; the manifest member table; canonical JSON; segments and the size limit; chunk entries, ordering and keys; content addressing and caching by SHA-256 (a re-pack keeps unchanged chunks' hashes, so caches survive); codecs (`none`, `zstd` single frame with content size); the raw chunk byte layout above with offsets; the per-kind column tables above, each column with its meaning; the local vocabulary; brightness definition (`bright = round(255 * min(1, steer_kl_max / p99))`, with `steer_kl_max` the larger pole KL and `p99` the 99th percentile over the model; another dataset may define it differently and records that in `params`); loading order for the app (manifest, overview, map chunks near the camera, detail on demand, vocab and token index on search); reader rules (version refusal, verification, re-fetch once, then failed); the validator; versioning (`version` bumps for incompatible changes, `min_reader` says what an old app can still read).

- [ ] **Step 6: Commit**

```bash
git add specs/pack-format.md specs/fixtures/pack tools/py/nx_tools/pack_ref.py tools/py/nx_tools/validate_pack.py tools/py/nx_tools/make_tiny_pack.py tools/py/tests/test_pack.py
git commit -s -m "spec: app pack format at byte level, reference writer, validator, fixtures"
```

**Done check:** pytest passes; `uv run python -m nx_tools.validate_pack specs/fixtures/pack/tiny_zstd` exits 0 and each `bad/` variant exits 1 with the expected message.

---

### Task T6: `ui.web` spike: map canvas and JS bridge

**Files:**
- Create: `web/vendor/ui-web/{abi.js,trap.js,host.js,window.js,render.js,editor.js}` (copied from `pkg/ui/web/js/` at v0.0.24), `web/vendor/ui-web/UPSTREAM` (tag and SHA-256 of each original), `web/vendor/ui-web.patch`
- Create: `web/index.html`, `web/main.js`, `web/bridge.js`, `web/map_canvas.js`, `web/bridge_test.js`
- Create: `apps/web/package.blood`, `apps/web/exports.blood`, `apps/web/spike.blood`, `apps/web/spike_render.blood`, `apps/web/spike_tests.blood`
- Create: `scripts/web-build.sh`, `scripts/web-serve.sh`, `tools/py/nx_tools/web_smoke.py`
- Create: `docs/spikes/ui-web.md`

**Interfaces:**
- Consumes: T1.
- Produces (D2 builds on these; A6 extends `bridge.js`):
  - Vendored host with two hooks: `openWindow(bytes, width, height, reduced, hooks = {})` calls `hooks.onOpen?.(exports, handle)` once after `open_surface`; `start(opts)` forwards `opts.onOpen` and calls `opts.onFrame?.(frame)` after every painted frame (`frame.surfaces` carries `View.surface` placements).
  - Bridge wire (internal; documented in `web/bridge.js` and `apps/web/exports.blood` headers): Blood keeps an outbox of requests encoded as records `[u32 id][u8 kind][u8 0][u16 0][u32 url_len][url bytes][u64 offset][u64 length]`, padded to 4 bytes. Kind 1 = range fetch (`length` 0 means the whole file). JS answers with `nx_reply(handle, id, status, data)`, status 0 ok, 1 not found, 2 failed.
  - wasm exports (in addition to the surface exports copied from `tools/ui-preview/frame.blood`): `nx_requests_len(handle: u64) -> u32`, `nx_take_requests(handle: u64, mut out: [u8]) -> u32`, `nx_reply(handle: u64, id: u32, status: u32, data: [u8]) -> bool`, `nx_render(handle: u64, w: u32, h: u32) -> u32` (1 if a new frame exists), `nx_frame_copy(handle: u64, mut out: [u8]) -> u32` (bytes copied, RGBA8 straight alpha, row-major).
  - JS: `class Bridge { constructor(fetchImpl = fetch); async run(requests) -> replies }`, `parseRequests(u8: Uint8Array) -> Array<{id, kind, url, offset, length}>`, `class MapCanvas { place(rect, dpr); blit(rgba, w, h) }`.

- [ ] **Step 1: Vendor `ui.web` JS at v0.0.24 and apply the minimal patch**

Copy the six files from `gh api repos/anomalyco/blood/contents/pkg/ui/web/js/<f>?ref=v0.0.24 -H "Accept: application/vnd.github.raw"` into `web/vendor/ui-web/`, write `UPSTREAM` with the tag and `sha256sum` of each original, then change only:
- `window.js`: signature `export async function openWindow(bytes, width, height, reduced, hooks = {})`; after `const handle = guard(() => e.open_surface(width, height, reduced ? 1 : 0))` and its null check, add `hooks.onOpen?.(e, handle)`.
- `host.js` `start(opts)`: pass `{ onOpen: opts?.onOpen }` as the fifth argument to `openWindow`; in `send()`, right after `paint(frame)`, add `opts?.onFrame?.(frame)`.
Save `diff -u` of the originals against the patched files as `web/vendor/ui-web.patch`. Draft the upstream issue text (two hooks so an app can reach its own exports and portal placements) in the spike report for the owner to file; Blood takes issues, not pull requests.

- [ ] **Step 2: Write the failing bridge test**

`web/bridge_test.js` (bun test):
```js
import { test, expect } from 'bun:test'
import { Bridge, parseRequests, encodeRequestForTest } from './bridge.js'

test('parses one range request', () => {
  const u8 = encodeRequestForTest({ id: 7, kind: 1, url: 'seg/0000.bin', offset: 100n, length: 100n })
  expect(parseRequests(u8)).toEqual([{ id: 7, kind: 1, url: 'seg/0000.bin', offset: 100n, length: 100n }])
})

test('range fetch sends a Range header and returns the bytes', async () => {
  const seen = []
  const fake = async (url, init) => { seen.push(init.headers.Range); return new Response(new Uint8Array(100).fill(9), { status: 206 }) }
  const out = await new Bridge(fake).run([{ id: 1, kind: 1, url: 'x', offset: 100n, length: 100n }])
  expect(seen).toEqual(['bytes=100-199'])
  expect(out[0].status).toBe(0)
  expect(out[0].data.length).toBe(100)
})
```

Run: `scripts/sandbox/run.sh 'bun test web/'`
Expected: FAIL, `bridge.js` missing.

- [ ] **Step 3: Write `bridge.js`, `map_canvas.js` and `main.js`**

`web/bridge.js` (header comment states the wire format and that the bridge holds no app logic):
```js
const dec = new TextDecoder('utf-8', { fatal: true })
const enc = new TextEncoder()

export function parseRequests(u8) {
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength)
  const out = []
  let at = 0
  while (at < u8.byteLength) {
    const id = dv.getUint32(at, true), kind = dv.getUint8(at + 4), urlLen = dv.getUint32(at + 8, true)
    const url = dec.decode(u8.subarray(at + 12, at + 12 + urlLen))
    let p = at + 12 + urlLen
    const offset = dv.getBigUint64(p, true), length = dv.getBigUint64(p + 8, true)
    p += 16
    out.push({ id, kind, url, offset, length })
    at = (p + 3) & ~3
  }
  return out
}

export function encodeRequestForTest({ id, kind, url, offset, length }) {
  const u = enc.encode(url)
  const n = (12 + u.length + 16 + 3) & ~3
  const b = new Uint8Array(n), dv = new DataView(b.buffer)
  dv.setUint32(0, id, true); dv.setUint8(4, kind); dv.setUint32(8, u.length, true)
  b.set(u, 12); dv.setBigUint64(12 + u.length, offset, true); dv.setBigUint64(20 + u.length, length, true)
  return b
}

export class Bridge {
  constructor(fetchImpl = (...a) => fetch(...a)) { this.fetch = fetchImpl }
  async run(requests) { return Promise.all(requests.map(r => this.one(r))) }
  async one(r) {
    try {
      if (r.kind !== 1) return { id: r.id, status: 2, data: new Uint8Array(0) }
      const headers = r.length > 0n ? { Range: `bytes=${r.offset}-${r.offset + r.length - 1n}` } : {}
      const res = await this.fetch(r.url, { headers })
      if (res.status === 404) return { id: r.id, status: 1, data: new Uint8Array(0) }
      if (!res.ok) return { id: r.id, status: 2, data: new Uint8Array(0) }
      return { id: r.id, status: 0, data: new Uint8Array(await res.arrayBuffer()) }
    } catch {
      return { id: r.id, status: 2, data: new Uint8Array(0) }
    }
  }
}
```
(A6 hardens status and length checks and adds storage; the spike only needs the happy path.)

`web/map_canvas.js`:
```js
export class MapCanvas {
  constructor(canvas) { this.c = canvas; this.ctx = canvas.getContext('2d'); this.img = null }
  place(rect, dpr) {
    const [x, y, w, h] = rect
    Object.assign(this.c.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px`, display: w > 0 && h > 0 ? 'block' : 'none' })
    return [Math.max(1, Math.min(1920, Math.round(w * dpr))), Math.max(1, Math.min(1080, Math.round(h * dpr)))]
  }
  blit(rgba, w, h) {
    if (this.c.width !== w || this.c.height !== h) { this.c.width = w; this.c.height = h; this.img = null }
    this.img ??= new ImageData(w, h)
    this.img.data.set(rgba)
    this.ctx.putImageData(this.img, 0, 0)
  }
}
```

`web/main.js`: calls `start({ onOpen, onFrame })` from `./vendor/ui-web/host.js`; `onOpen(e, handle)` keeps the exports and handle; `onFrame(frame)` does, in order: (1) read requests (`n = e.nx_requests_len(handle) >>> 0`; if `n`, `p = e.blood_alloc(n, 16) >>> 0`, `e.nx_take_requests(handle, p, n)`, copy with `new Uint8Array(e.memory.buffer, p, n).slice()`, `e.blood_free(p, n)`), run them through `Bridge`, and for each reply allocate, copy, call `e.nx_reply(handle, id, status, p, len)`, free; (2) find the surface with `slotId === 1`, call `map.place(rect, devicePixelRatio)` to get the pixel size, call `e.nx_render(handle, w, h)`, and when it returns 1 allocate `w*h*4`, `e.nx_frame_copy(handle, p, w*h*4)`, blit, free. Re-read `e.memory.buffer` after every `blood_alloc`.

`web/index.html`: the element ids `host.js` requires (`surface`, `access`, `back`, `labels`, plus the optional toggles it reads), and `<canvas id="map">` absolutely positioned inside `#surface`. Decide the stacking in Step 6 (Q3).

- [ ] **Step 4: Write the Blood side**

`apps/web/package.blood`:
```blood
Package {
    name: "nx.web"
    deps: [
        Dep { name: "ui", source: .Blood, allow_ffi: true }
        Dep { name: "ui.web", source: .Blood }
    ]
    ffi: Ffi { symbols: ["open_surface", "close_surface", "step_surface", "edit_surface", "read_surface_*", "nx_*"] }
}
```

`apps/web/exports.blood`: copy `tools/ui-preview/frame.blood` from v0.0.24 (namespace `nx.web`, `State { model: Model, surface: ui.web.Surface<Msg> }` and every `read_surface_*` export unchanged), then add the five `nx_*` exports. Each follows the `try_box_take` / `defer box_put` pattern of `step_surface`:
```blood
@export("nx_requests_len")
pub fn nx_requests_len(handle: u64) -> u32 {
    let .Some(s) = std.hot.try_box_take<State>(handle) else { return 0u32 }
    defer { std.hot.box_put<State>(handle, move s) }
    encoded_len(s.model.outbox).to_u32()
}

@export("nx_take_requests")
pub fn nx_take_requests(handle: u64, mut out: [u8]) -> u32 {
    let .Some(s) = std.hot.try_box_take<State>(handle) else { return 0u32 }
    defer { std.hot.box_put<State>(handle, move s) }
    let n = encoded_len(s.model.outbox)
    if out.len() < n { return 0u32 }
    encode_requests(s.model.outbox, mut out[0u64..n])
    s.model.outbox.clear()
    n.to_u32()
}

@export("nx_reply")
pub fn nx_reply(handle: u64, id: u32, status: u32, data: [u8]) -> bool {
    let .Some(s) = std.hot.try_box_take<State>(handle) else { return false }
    defer { std.hot.box_put<State>(handle, move s) }
    s.model.inbox.push(SpikeReply { id, status, data: data.to_vec() })
    true
}
```
`encoded_len` and `encode_requests` write the record layout from Interfaces with `std.bytes.Bytes.push_u32_le` and friends, then copy into `out`. If `data.to_vec()` is not the name for copying a slice into a `Vec<u8>` in 0.0.24, find the right call with `blood map --sig 'std.vec.*'` and use it.

`apps/web/spike.blood`: `Model { status: str = "idle", outbox: Vec<SpikeRequest> = [], inbox: Vec<SpikeReply> = [], frame: SpikeFrame = SpikeFrame {}, next_id: u32 = 1u32 }`, `Msg { Fetch, Pump }`. `draw` shows a column with the status text, a button "Fetch bytes 100-199" sending `.Fetch`, and `v.surface("map", 1u32, .Fill, .Fixed { pt: 360.0 })`. `on(.Fetch)` pushes `SpikeRequest { id, url: "testdata/range.bin", offset: 100, length: 100 }` and `cmds.after(std.time.millis(16), .Pump)`; `on(.Pump)` drains `inbox`: for each reply, `status = "sha256 ${hex(std.crypto.sha256(data))}"`; if nothing arrived and a request is pending, schedule another `.Pump`.

`apps/web/spike_render.blood`: `SpikeFrame { w, h, rgba: Vec<u8>, rendered: bool }`; `render_points(mut f, w, h)` fills black and plots 10,000 points from an LCG (`x = (seed * 1103515245 + 12345) mod 2^31`) as 2 x 2 white squares. `nx_render` calls it when the size changed or nothing was rendered yet, and returns 1 then.

`apps/web/spike_tests.blood`:
```blood
namespace nx.web

test "request encoding matches the bridge layout" {
    let reqs = [SpikeRequest { id: 7u32, url: "seg/0000.bin", offset: 100u64, length: 100u64 }]
    let n = encoded_len(reqs)
    assert n == 40u64
    let out = Vec.filled<u8>(n, 0u8)
    encode_requests(reqs, mut out.items.slice_mut(0u64, n))
    assert out[0] == 7u8
    assert out[4] == 1u8
    assert out[8] == 12u8
}

test "render_points fills the frame" {
    let f = SpikeFrame {}
    render_points(mut f, 64u32, 32u32)
    assert f.rgba.len() == 64u64 * 32u64 * 4u64
}
```
The expected 40 is 12 header bytes + 12 URL bytes + 16, already a multiple of 4; the bun test in Step 2 encodes the same record, so both sides agree on the layout.

- [ ] **Step 5: Build, serve, and check in a headless browser**

`scripts/web-build.sh` (in the sandbox): `blood build nx.web --cdylib --target wasm32-unknown-unknown -o out/web/surface.wasm` (the package-build form used by `tools/ui-preview/build.sh`; if the command wants an entry instead, try `blood build apps/web ...` and record what worked), copy `web/index.html`, `web/*.js`, `web/vendor/` into `out/web/`, and write `out/web/testdata/range.bin` as 4,096 bytes `i % 251`. `scripts/web-serve.sh` runs `caddy file-server --root out/web --listen :8080` in the background and prints `daytona preview-url nx-dev 8080` (run from the laptop side). `tools/py/nx_tools/web_smoke.py` uses Playwright (`uv run --with playwright python -m playwright install chromium` first) to open `http://localhost:8080/`, click the button through the accessibility mirror (`role=button[name="Fetch bytes 100-199"]`), wait up to 10 s for text starting with `sha256 `, compare it with `sha256sum` of bytes 100..199 of `range.bin`, and save `out/web/smoke.png`.

Run: `scripts/sandbox/run.sh 'blood test apps/web && bun test web/ && sh scripts/web-build.sh && sh scripts/web-serve.sh && cd tools/py && uv run --with playwright python -m nx_tools.web_smoke'`
Expected: both test suites pass, the smoke prints `range sha256 ok` and the screenshot shows the points.

- [ ] **Step 6: Answer the spike questions in `docs/spikes/ui-web.md`**

| Question | How to answer | Fallback if no |
|---|---|---|
| Q1 Can an app reach its own exports without patching `ui.web` JS? | Read `window.js`: `openWindow` keeps `e` private. Expected answer: no, hence the two hooks. | Vendor-and-patch is the answer; record the patch size. |
| Q2 Does `frame.surfaces` give the slot rect in CSS pixels with the right clip? | Log it at two window sizes and DPR 1 and 2 (Playwright `deviceScaleFactor`). | Read the slot from the a11y `controls` plane (`Role.Embed`). |
| Q3 Which stacking works: map canvas under the transparent ui canvas, or over it with `pointer-events: none`? | Try both; screenshot. The ui root must not paint an opaque background on web. | Over with `pointer-events: none`; ui still receives input on `#surface`. |
| Q4 Do pointer moves, drags and wheel reach a `View.surface` node through `v.on_input` and `v.on_drag`? | Attach both in the spike, log the messages. | Wrap the surface in a `v.stack` with a transparent `v.rect` on top that carries the handlers. |
| Q5 Does a `cmds.after` timer wake the host while a fetch is in flight? | The smoke test passing shows it. | Add a third hook: JS calls `step` after `nx_reply`. |
| Q6 Does the server honour `Range` with 206 through the Daytona preview URL? | `curl -sI -H 'Range: bytes=100-199' <preview-url>/testdata/range.bin`. | Serve from the sandbox port directly for development; pack hosting is an owner question. |

Also record the wasm size, the median `step_surface` time over 100 frames, and the `nx_render` time at 960 x 540.

- [ ] **Step 7: Commit**

```bash
git add web apps/web scripts/web-build.sh scripts/web-serve.sh tools/py/nx_tools/web_smoke.py docs/spikes/ui-web.md
git commit -s -m "spike: ui.web map canvas at a View.surface slot and a generic JS range-fetch bridge"
```

**Done check:** in the sandbox, the Playwright smoke reports a matching SHA-256 for the fetched range and the screenshot shows the point canvas; the spike report answers Q1 to Q6. This is the M0 exit demo; the owner can open the preview URL to see it.

---

### Task T7: Native image-plane spike

**Files:**
- Create: `apps/native/package.blood`, `apps/native/spike.blood`, `apps/native/spike_tests.blood`
- Create: `scripts/native-build.sh`
- Create: `docs/spikes/native-image.md`

**Interfaces:**
- Consumes: T1 (sandbox with wgpu-native and lavapipe).
- Produces (D1 builds on these): a working `ui.app.Runner` loop that uploads a CPU buffer with `Window.replace_image` each turn and shows it with `v.image`; measured upload cost; a decision on headless composited frames (for video and composited goldens).

- [ ] **Step 1: Check the toolchain renders headless at all**

Run: `scripts/sandbox/run.sh 'cd /tmp && git clone --depth 1 --branch v0.0.24 https://github.com/anomalyco/blood.git b && cd b && BLOOD_CC=wgpu-cc blood build ui.smoke.main -o smoke && ./smoke --headless-render /work/smoke.png --frames 2 && ls -l /work/smoke.png'`
(The clone is inside the sandbox; the laptop rule against `/tmp` concerns the laptop's RAM-backed `/tmp`.) Expected: a non-empty PNG. If it fails, record the error; composited goldens and the headless video path then fall back to CPU-only frames (the map image itself is CPU-rendered, so golden tests still cover it).

- [ ] **Step 2: Write the failing test for the buffer generator**

`apps/native/package.blood`:
```blood
Package {
    name: "nx.native"
    entry: "nx.native.spike_main"
    deps: [
        Dep { name: "ui", source: .Blood, allow_ffi: true, allow_callbacks: ["blood_ui_live_relayout_cb"] }
        Dep { name: "ui.app", source: .Blood, allow_ffi: true }
    ]
}
```

`apps/native/spike_tests.blood`:
```blood
namespace nx.native

test "gradient buffer has the right size and changes per frame" {
    let a = Vec.filled<u8>(16u64 * 8u64 * 4u64, 0u8)
    let b = Vec.filled<u8>(16u64 * 8u64 * 4u64, 0u8)
    fill_test_frame(mut a.items.slice_mut(0u64, a.len()), 16u64, 8u64, 0u64)
    fill_test_frame(mut b.items.slice_mut(0u64, b.len()), 16u64, 8u64, 1u64)
    assert a.len() == 512u64
    assert a != b
    assert a[3] == 255u8
}
```

Run: `scripts/sandbox/run.sh 'blood test apps/native'`
Expected: FAIL, `fill_test_frame` undefined.

- [ ] **Step 3: Write the spike program**

`apps/native/spike.blood`: `fill_test_frame(mut px: [u8], w: u64, h: u64, frame: u64)` writes a moving gradient plus 20,000 LCG points, alpha 255. `spike_main` parses `--frames N` (default 600), `--size WxH` (default 1280x720), `--headless-out PATH`. It opens `ui.app.Runner.open<ui.app.Main, Msg>()` (or `open_headless` with `--headless-out`), and each turn: `r.next(mut state, shell, draw, update)` where `shell` declares `sh.window(ui.app.MAIN, "nx spike", w, h)` and `draw` places `v.image("map", ui.Size { w, h }, state.image)` filling the window and attaches `v.on_input` and `v.on_drag` that record pointer events into the state; then it fills the buffer, times `r.with_window(ui.app.MAIN) { mut sh => state.image = sh.replace_image(state.image, buf, w, h) }` with `std.perf.now_ns()`, calls `r.invalidate(ui.app.MAIN)`, and stops after N frames. It prints p50 and p95 upload times, the frame count, and the pointer events seen. With `--headless-out`, after the last frame it calls `read_pixels` into a `w*h*4` buffer and writes it raw to PATH. Check every `ui.app` and `ui.Window` name against `pkg/ui/app/runner.blood` and `pkg/ui/window/shell.blood` at v0.0.24 (`Runner.next`, `Runner.with_window`, `Runner.invalidate`, `Window.replace_image`, `Window.read_pixels` were read there on 2026-12-26).

`scripts/native-build.sh`: `blood build "$1" --release -o "$2"`; the image puts wgpu-native in system directories. The laptop has wgpu-native installed system-wide.

- [ ] **Step 4: Run in the sandbox under lavapipe**

Run: `scripts/sandbox/run.sh 'blood test apps/native && sh scripts/native-build.sh nx.native.spike_main out/native/nx-spike && cd out/native && ./nx-spike --frames 300 --size 1280x720 --headless-out /work/last.raw && ./nx-spike --frames 300 --size 1920x1080 --headless-out /work/last1080.raw'`
Expected: tests pass; both runs print upload p50 and p95; the raw files have `w*h*4` bytes and the last frame's pixels match `fill_test_frame` for that frame (compare a few pixels in a short script).

- [ ] **Step 5: Prepare the laptop run for the owner**

Copy `out/native/nx-spike` to the laptop (base64 through `run.sh`, or the Daytona preview URL and `curl`), into `/home/novusedge/Projects/blood-neurons/out/native/`. The laptop needs the AUR `wgpu-native` 29.0.1.1. The owner runs `./nx-spike --frames 600 --size 1280x720` and drags and scrolls over the window. Do not run it yourself unless the owner says so (laptop rule); put the exact command in the result file.

- [ ] **Step 6: Write `docs/spikes/native-image.md`**

| Question | Pass | Fallback |
|---|---|---|
| Q1 `replace_image` cost at 1280 x 720 and 1920 x 1080 (sandbox lavapipe now; laptop Iris Xe from the owner's run) | p95 at or under 2.5 ms at 720p on the laptop (the budget line in `spec.md` section 4) | Render at 960 x 540 and upscale; upload only when `rev` changed (always true anyway) |
| Q2 Headless composited frames and `read_pixels` under lavapipe | raw frame equals the generated buffer | Video from the laptop's on-screen recording; goldens stay CPU-only |
| Q3 Does the Daytona-built binary run on the owner's Arch laptop? | owner's run works | Build on the laptop is not allowed; try an older-glibc build image (Ubuntu 22.04) in the Dockerfile |
| Q4 Do pointer move, drag and wheel reach the image node? | events printed | Transparent `v.rect` over the image carrying the handlers |

- [ ] **Step 7: Commit**

```bash
git add apps/native scripts/native-build.sh docs/spikes/native-image.md
git commit -s -m "spike: native replace_image loop with timings and headless readback"
```

**Done check:** sandbox runs print timings for both sizes and the readback matches; the report answers Q1, Q2 and Q4 and lists Q3 as waiting for the owner's laptop run.

---

### Task R0: Milestone 0 review sweep

- [ ] **Step 1:** Run the full gate: `scripts/sandbox/sync.sh && scripts/sandbox/run.sh 'sh scripts/check.sh'`. Expected: exit 0.
- [ ] **Step 2:** Dispatch one Opus reviewer over the whole `m0` branch diff against `main`, with this plan, the spec and the four specs under `specs/`. The reviewer checks: every member and rule in each spec is unambiguous enough for an independent implementation; the reference code and fixtures agree with the spec text; the specs carry nothing Blood-specific; the spike reports answer their questions with evidence; Global constraints hold. Findings go to `docs/results/R0.md`.
- [ ] **Step 3:** One fix wave (Sonnet) for the findings; re-run Step 1.
- [ ] **Step 4:** Show the owner the four specs, the two spike reports and the preview URL. Merge `m0` into `main` after the owner's review, then start M1 from `main`.

---

# Milestone 1: the map

Exit (spec section 11): fly through all 294,912 neurons natively and in a browser, hover lens tokens, open a neuron, search a token, see its links; a replayed take renders identical frames; first video possible. The recorded engine is part of M1: the app connects to a recording, runs the descriptor handshake and draws a recorded `read` on the map.

M1 starts from `main` after R0 merged. If a spike in M0 failed a question, its fallback replaces the matching step below; the R0 result file lists which.

**Package layout.** `nx.formats`, `nx.pack`, `nx.render`, `nx.engine` and `nx.app` have `caps: []` and no `ui` dependency, so they test fast and stay portable. `nx.view` is the only library that depends on `ui`. Tests that read fixture files declare `test_caps: [.Fs]` and wrap reads in `provide { std.sys.Host }`; fixture paths are relative to the workspace root (`specs/fixtures/...`). If `blood test` runs from another directory, the A0 implementer finds out and records the rule in `docs/results/A0.md`; every later fixture test copies that rule.

Fixture helper used in Blood test files (copy it into each test file that needs it, adjusting nothing):
```blood
fn fixture(rel: str) -> Vec<u8> needs { std.sys.Fs } fails { std.sys.IoError } {
    std.sys.Fs.read("specs/fixtures/$rel")
}
```

### Task A0: Shared byte helpers

**Files:**
- Create: `pkg/formats/le.blood`, `pkg/formats/hex.blood`, `pkg/formats/sha.blood`, `pkg/formats/cjson.blood`
- Create: `pkg/formats/le_tests.blood`, `pkg/formats/cjson_tests.blood`
- Create: `tools/py/nx_tools/make_cjson_vectors.py`, `specs/fixtures/cjson/vectors.json`
- Modify: `pkg/formats/package.blood` (add `test_caps: [.Fs]`, `test_deps: [Dep { name: "verify", source: .Blood }]`)

**Interfaces:**
- Consumes: T1, T2 fixtures.
- Produces:
  - `nx.formats.Truncated { at: u64, need: u64 }` (error struct, `@derive(Copy, Show)`)
  - `pub fn read_u8(b: [u8], at: u64) -> u8 fails { Truncated }`, and the same for `read_u16`, `read_u32`, `read_u64`, `read_i8`, `read_f32` (little-endian)
  - `pub fn put_f32(mut out: std.bytes.Bytes, v: f32)` (the integer cases use `Bytes.push_u16_le` / `push_u32_le` / `push_u64_le` directly)
  - `pub fn hex_lower(b: [u8]) -> str`, `pub fn sha256_hex(b: [u8]) -> str`
  - `nx.formats.NotCanonical { why: str }` (error struct)
  - `pub fn canonical_json(v: std.json.Value) -> Vec<u8> fails { NotCanonical }` (the Global constraints rule)

- [ ] **Step 1: Generate the canonical JSON vectors**

`make_cjson_vectors.py` writes `specs/fixtures/cjson/vectors.json`: a list of `{"input": str, "canonical": str, "sha256": str}` built with `nx_tools.descriptor.canonical_json` from these inputs: `{"b":1,"a":2}`, `{"a":[3,{"z":null,"y":true}]}`, `{"s":"\u001f\"\\/"}`, `{"é":"ü","e":"x"}`, `{"n":-12}`, `[]`, and `{"k":"line\nbreak\ttab"}`. Plus `{"bad": ["1.5", "1e3", "-12"]}` listing inputs that must be refused (canonical JSON holds integers 0 to 2^53-1 only, so `{"n":-12}` above is `{"n":12}`). Run it in the sandbox and copy the file back. `specs/fixtures/descriptor/canonical_cases.json` is frozen and already covers key order above U+FFFF, the escape rules and every control character.

- [ ] **Step 2: Write the failing tests**

`pkg/formats/le_tests.blood`:
```blood
namespace nx.formats

test "little-endian reads" {
    let b = [0x01u8, 0x02u8, 0x03u8, 0x04u8, 0x05u8, 0x06u8, 0x07u8, 0x08u8]
    assert read_u16(b, 0u64)? == 0x0201u16
    assert read_u32(b, 0u64)? == 0x04030201u32
    assert read_u64(b, 0u64)? == 0x0807060504030201u64
}

test "reads past the end fail" {
    let b = [0x01u8, 0x02u8]
    let r = try read_u32(b, 0u64)
    assert r.is_err()
}

test "f32 round trip" (seed: u64, mut t: std.Tape) {
    let bits = t.draw<u32>()
    let out = std.bytes.Bytes.new()
    out.push_u32_le(bits)
    assert std.f32.to_bits(read_f32(out.view_of(), 0u64)?) == bits
}

test "sha256 of abc" {
    assert sha256_hex(std.bytes.of_str("abc")) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
}
```
If `std.f32.to_bits` / `std.f32.from_bits` have other names in 0.0.24, find them with `blood map --sig 'std.*bits*'` and use those.

`pkg/formats/cjson_tests.blood`:
```blood
namespace nx.formats

fn fixture(rel: str) -> Vec<u8> needs { std.sys.Fs } fails { std.sys.IoError } {
    std.sys.Fs.read("specs/fixtures/$rel")
}

test "canonical JSON matches the Python reference" {
    provide { std.sys.Host } {
        let doc = std.json.Value.parse_bytes(fixture("cjson/vectors.json")?)?
        let list = doc.get_view("vectors") ?? fail_msg("no vectors")
        for i in 0..list.len() {
            let v = list.at_view(i) ?? fail_msg("vector")
            let input = std.json.Value.parse(v.get_view("input")?.as_str()?)?
            let got = canonical_json(input)?
            assert std.text.from_utf8(move got)? == v.get_view("canonical")?.as_str()?
        }
    }
}

test "canonical JSON matches the frozen descriptor cases" {
    provide { std.sys.Host } {
        let cases = std.json.Value.parse_bytes(fixture("descriptor/canonical_cases.json")?)?
        for i in 0..cases.len() {
            let c = cases.at_view(i) ?? fail_msg("case")
            let got = canonical_json(c.get_view("input")?.clone())?
            assert hex_lower(got) == c.get_view("canonical_hex")?.as_str()?
        }
    }
}

test "floats are refused" {
    let r = try canonical_json(std.json.Value.parse("{\"x\":1.5}")?)
    assert r.is_err()
}
```
Make `vectors.json` an object `{"vectors": [...], "bad": [...]}` so the test can address it. Adjust the `Option` unwrapping style to whatever `blood check` accepts (`??`, `let .Some(x) = .. else { .. }`); the assertions stay.

Run: `scripts/sandbox/run.sh 'blood test pkg/formats'`
Expected: FAIL, undefined functions.

- [ ] **Step 3: Implement**

`pkg/formats/le.blood`:
```blood
namespace nx.formats

/// A read needed `need` bytes at `at` but the input ended first.
@derive(Copy, Show)
pub struct Truncated { at: u64, need: u64 }

fn check(b: [u8], at: u64, need: u64) fails { Truncated } {
    if at > b.len() || b.len() - at < need { fail Truncated { at, need } }
}

pub fn read_u8(b: [u8], at: u64) -> u8 fails { Truncated } { check(b, at, 1u64)?; b[at] }

pub fn read_u16(b: [u8], at: u64) -> u16 fails { Truncated } {
    check(b, at, 2u64)?
    b[at].to_u16() | (b[at + 1].to_u16() << 8)
}

pub fn read_u32(b: [u8], at: u64) -> u32 fails { Truncated } {
    check(b, at, 4u64)?
    b[at].to_u32() | (b[at + 1].to_u32() << 8) | (b[at + 2].to_u32() << 16) | (b[at + 3].to_u32() << 24)
}

pub fn read_u64(b: [u8], at: u64) -> u64 fails { Truncated } {
    read_u32(b, at)?.to_u64() | (read_u32(b, at + 4)?.to_u64() << 32)
}

pub fn read_i8(b: [u8], at: u64) -> i8 fails { Truncated } { read_u8(b, at)?.to_i8() }

pub fn read_f32(b: [u8], at: u64) -> f32 fails { Truncated } { std.f32.from_bits(read_u32(b, at)?) }

pub fn put_f32(mut out: std.bytes.Bytes, v: f32) { out.push_u32_le(std.f32.to_bits(v)) }
```
(`to_i8` must reinterpret, not range-check; if Blood's `to_i8` traps above 127, use `@overflow(wrap)` or the bit-cast helper `blood map --sig 'std.*i8*'` finds.)

`pkg/formats/hex.blood` and `sha.blood`: `hex_lower` maps each byte to two characters from `"0123456789abcdef"`; `sha256_hex(b) = hex_lower(std.crypto.sha256(b))`.

`pkg/formats/cjson.blood`: a recursive writer over `std.json.Value` (`Null`, `Bool { value }`, `Number { value }`, `Str { value }`, `List { items }`, `Object { keys, values }`, as defined in `std/json/dom.blood`): numbers must match `0|[1-9][0-9]*` on their exact text, at most 2^53-1 (`-0` is read as 0) (get the text with `std.text.show(...)` of the number value, which prints compact JSON); objects sort member indices by key bytes and refuse duplicate keys; strings escape `"` and `\` with a backslash, `\b \f \n \r \t` with their short forms, other bytes below 0x20 as `\u00xx` (lowercase hex), and copy everything else as UTF-8. Depth is bounded by `std.json.MAX_DEPTH`.

Run: `scripts/sandbox/run.sh 'blood test pkg/formats'`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add pkg/formats tools/py/nx_tools/make_cjson_vectors.py specs/fixtures/cjson
git commit -s -m "feat(formats): little-endian reads, hex, sha256, canonical JSON"
```

**Done check:** `blood test pkg/formats` passes, including every Python vector.

---

### Task A1: Catalog and upstream importer

**Files:**
- Create: `scripts/data/fetch-sources.sh`, `scripts/data/SOURCES` (pinned revisions and SHA-256 of every input file)
- Create: `tools/py/nx_tools/importer/__init__.py`, `probe.py`, `catalog.py`, `upstream.py`, `build.py`
- Create: `tools/py/tests/test_importer.py`, `tools/py/tests/fake_sources.py`

**Interfaces:**
- Consumes: T2 descriptor (`descriptors/qwen3.5-4b/bf16.json`), T4 `nx_tools.dataset` (schemas, writers, validator).
- Produces: `uv run python -m nx_tools.importer.build --src /data/src --descriptor descriptors/qwen3.5-4b/bf16.json --out /data/datasets/qwen3.5-4b/bf16 --link-window 4` writing a dataset that passes `validate_dataset`. Lenses: `steer` (id 0, from `steer_index.npz`), `logit` (`lens_index.npz`), `s` (`s_index.npz`), `r` (`r_index.npz`), `jpp` (`jpp_index.npz`), `catalog_s` (catalog `s_lens_top_token_ids`), `measured_drivers` (catalog `measured_driver_token_ids`, score = `measured_driver_mean_signed_activations`). Stats: `steer_kl` (poles 0 and 1), `act_scale` (pole 255, if the probe confirms shape [32, 9216]), and per catalog pole `supported_BH`, `supported_BY`, `sampling_stable` (1.0 or 0.0), `joint_q_BH`, `joint_q_BY`, `driver_q_BH`, `heldout_read_q_BH`, `sampling_cosine`, `confidence_flag` (index into `enums.confidence_flag`).

- [ ] **Step 1: Pin and fetch the sources in the sandbox**

`scripts/data/fetch-sources.sh` downloads into `/data/src` (the persistent volume):
- Catalog, revision: the tag `v0.1-1024docs-behavioral` if `curl -sI https://huggingface.co/datasets/bubskee/qwen3.5-4b-neuron-catalog/resolve/v0.1-1024docs-behavioral/README.md` returns 200, else commit `30257a4b4200d851bcabc74343076488e67c3aea` (main on 2026-12-26). Files: `data/full/L00.parquet` .. `L31.parquet`, `vocabulary.json`, `schema.json`, `SHA256SUMS`, `LICENSE`, `NOTICE`. Verify with `SHA256SUMS`.
- Upstream `lyramakesmusic/neuron-explorer` at commit `7ec363d2d9686802a1b4aa7c6d8a2627b1759159`: `explorer/cache/{layout_writes,steer_index,connections,lens_index,s_index,r_index,jpp_index,act_scale}.npz`, `explorer/cache/vocab.json`, `LICENSE`, from `https://raw.githubusercontent.com/lyramakesmusic/neuron-explorer/<commit>/<path>`.
- Writes `scripts/data/SOURCES` lines `<sha256>  <relative path>  <url>` and refuses to continue if a re-run sees a different hash.

Run: `scripts/sandbox/run.sh 'sh scripts/data/fetch-sources.sh'`
Expected: about 480 MB in `/data/src`; catalog checksums OK. Copy `SOURCES` back.

- [ ] **Step 2: Probe the inputs and pin the mapping**

`probe.py` prints, for every npz, each key with dtype and shape, and for the catalog the row count, the count of `supported_BH`, uniqueness of `(layer, neuron, sign)`, the distinct `confidence_flag` values, and whether every layer's `cell` values are a permutation of 0..9215. For the connection caches it also records, before the importer is written, how many (source, target) pairs appear both in one neuron's `down` list and in the other's `up` list, and whether sign and weight agree for them. It also reads upstream `explorer/server.py` (fetch it at the pinned commit) to confirm which of `up`/`down` means the positive steering pole and how `connections.npz` encodes padding and `k`. Write the output into `docs/results/A1.md`.

Expected facts (from `docs/spec.md` section 3): `layout_writes.npz` `cell` int16 [32, 9216]; `steer_index.npz` `up`, `down` int32 [32, 9216, 12], `up_kl`, `down_kl` f32 [32, 9216]; `connections.npz` `{down,up}_{z,layer,n,sign}` [32, 9216, 24] f16, i8, i16, i8, plus `k`; catalog 589,824 rows, 41,963 with `supported_BH`. If `lens_index`, `s_index`, `r_index` or `jpp_index` do not share steer's `up`/`down` layout, write their actual layout in the result file and map them by what the probe shows (token ids per pole and rank, plus any score arrays as lens scores); if one carries no per-pole token ids at all, import it as stats and say so in the result file.

- [ ] **Step 3: Write the failing tests on fake sources**

`tests/fake_sources.py` writes a miniature source tree for a 2-layer, 8-neuron model (descriptor `specs/fixtures/descriptor/dense_min.json`): catalog parquet shards with the real column names from `schema.json` that the importer reads (`layer`, `neuron`, `sign`, `supported_BH`, `supported_BY`, `sampling_stable`, `joint_q_BH`, `joint_q_BY`, `driver_q_BH`, `heldout_read_q_BH`, `sampling_cosine`, `confidence_flag`, `s_lens_top_token_ids`, `measured_driver_token_ids`, `measured_driver_mean_signed_activations`), npz files with the probed key layouts scaled to [2, 8, k] and a 4 x 2 grid of cells, and a 32-entry `vocab.json`.

`tests/test_importer.py`:
```python
from pathlib import Path
import pyarrow.ipc as ipc
import pytest
from nx_tools import dataset as DS
from nx_tools.importer import build
from fake_sources import write_fake_sources

DESC = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "descriptor" / "dense_min.json"

def test_import_fake_sources_validates(tmp_path):
    src = write_fake_sources(tmp_path / "src")
    out = tmp_path / "ds"
    build.run(src=src, descriptor=DESC, out=out, link_window=1, expect_rows=None)
    assert DS.validate(out) == []

def test_up_maps_to_positive_pole(tmp_path):
    src = write_fake_sources(tmp_path / "src")
    out = tmp_path / "ds"
    build.run(src=src, descriptor=DESC, out=out, link_window=1, expect_rows=None)
    t = ipc.open_file(out / "tables" / "lens" / "L00.arrow").read_all().to_pydict()
    steer_pos = [tok for lens, pole, tok in zip(t["lens"], t["pole"], t["token"]) if lens == 0 and pole == 0]
    assert steer_pos[:3] == [1, 2, 3]  # fake_sources puts up = [1, 2, 3] for neuron 0

def test_links_outside_window_are_dropped(tmp_path):
    src = write_fake_sources(tmp_path / "src", far_link=True)
    out = tmp_path / "ds"
    build.run(src=src, descriptor=DESC, out=out, link_window=1, expect_rows=None)
    assert DS.validate(out) == []

def test_row_count_assertion(tmp_path):
    src = write_fake_sources(tmp_path / "src")
    with pytest.raises(AssertionError, match="catalog rows"):
        build.run(src=src, descriptor=DESC, out=tmp_path / "ds", link_window=1, expect_rows=(589824, 41963))
```
Run: `scripts/sandbox/run.sh 'cd tools/py && uv run pytest -q tests/test_importer.py'`
Expected: FAIL on import.

- [ ] **Step 4: Implement the importer**

`catalog.py`: reads one shard at a time with `pyarrow.parquet.read_table(path, columns=[...])`, yields per-layer arrays; `sign` +1 maps to pole 0 and -1 to pole 1; asserts `(layer, neuron, sign)` unique. `upstream.py`: loads each npz with `numpy.load(..., allow_pickle=False)`, maps `up` to pole 0 and `down` to pole 1 (or as the probe in Step 2 decided), converts cells to `x = (cell % 96) / 95`, `y = (cell // 96) / 95` (so `x` and `y` are exactly upstream's `i / (gridSide - 1)` and `j / (gridSide - 1)` from `explorer/static/map3d.js` lines 73-79 at the pinned commit, and the app's sheet geometry reproduces upstream positions), and stores `cell` too, turns connections into link rows with `weight = float(z)` and `sign = sign`, where `source` is the neuron of the earlier layer (`specs/dataset.md`, Links): with `other = layer_of_entry * 9216 + n_of_entry`, a `down` entry of neuron n gives (n, other) and an `up` entry gives (other, n). It skips padding entries, keeps a link only when `0 < layer(target) - layer(source) <= link_window`, and deduplicates on (source, target) after both lists are read. A pair found in both lists must have the same sign and weight; if it does not, record the count of mismatches in `docs/results/A1.md` and keep the `down` value. Rows are written to the shard of their source, so an `up` entry can belong to an earlier layer's shard. `build.py` `run(src, descriptor, out, link_window, expect_rows)`: copies the descriptor, writes per layer `neurons`, `layout`, `lens`, `links`, `stats` with `nx_tools.dataset` writers (which also write the parquet mirror), writes `lenses.arrow` and `vocab.arrow` (from upstream `vocab.json`, asserting that every catalog `vocabulary.json` entry has the same string at the same id), then the manifest with provenance per shard (`producer` = `nx-importer@<git describe>`, `engine` null, `dtype` `bf16`, `design` naming the catalog revision or upstream commit, other fields null) and `sources` (name, revision, licence). `expect_rows=(589824, 41963)` asserts the catalog row count and supported count with messages containing `catalog rows`. The `__main__` entry passes `expect_rows=(589824, 41963)` when the descriptor is Qwen3.5-4B.

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run pytest -q tests/test_importer.py'`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/data tools/py/nx_tools/importer tools/py/tests/test_importer.py tools/py/tests/fake_sources.py
git commit -s -m "feat(importer): catalog and upstream caches to the canonical dataset"
```

**Done check:** tests pass; `docs/results/A1.md` holds the probe output and the pole and link decisions with their evidence from upstream code.

---

### Task A2: Descriptor and safetensors in Blood

**Files:**
- Create: `pkg/formats/descriptor.blood`, `pkg/formats/descriptor_tests.blood`
- Create: `pkg/formats/safetensors.blood`, `pkg/formats/safetensors_tests.blood`
- Create: `specs/fixtures/safetensors/` (small files written by `safetensors.numpy.save_file` from a new `tools/py/nx_tools/make_safetensors_fixtures.py`)

**Interfaces:**
- Consumes: A0 (`canonical_json`, `sha256_hex`, `read_u64`), T2 fixtures, T4 tiny dataset.
- Produces:
  ```blood
  pub struct Range { kind: str, layer: u32, group: u32, count: u32, id_base: u32 }
  pub struct LayerSpec { kinds: Vec<str>, mlp_width: u32, experts: u32, expert_width: u32, activation: str }
  pub struct Descriptor {
      repo: str, revision: str, base_model: str, variant: str, dtype: str,
      tokenizer_hash: str, vocab_size: u32, layers: u32, hidden: u32,
      layer_specs: Vec<LayerSpec>, neuron_count: u32, ranges: Vec<Range>,
      sites: Vec<str>, licence: str, hash: str, json: std.json.Value
  }
  @derive(Show) pub enum DescriptorError { Json { why: str }, Missing { path: str }, Invalid { path: str, why: str }, HashMismatch }
  pub fn parse_descriptor(v: std.json.Value) -> Descriptor fails { DescriptorError }   // validates like the Python reference
  pub fn descriptor_hash(v: std.json.Value) -> str fails { DescriptorError }          // canonical JSON without meta.hash
  @derive(Copy, Eq) pub enum MatchKind { Exact, Marked, Blocked }
  pub struct Match { kind: MatchKind, fields: Vec<str> }
  pub fn compare(a: Descriptor, b: Descriptor) -> Match
  pub fn Descriptor.neuron_id(d: Descriptor, layer: u32, group: u32, index: u32) -> Option<u32>
  pub fn Descriptor.address_of(d: Descriptor, id: u32) -> Option<(u32, u32, u32)>   // (range index, layer, index) by binary search
  pub fn Descriptor.label(d: Descriptor, id: u32) -> str   // "L07 N0628" dense, "L07 E012 N0628" MoE

  @derive(Copy, Eq) pub enum SDType { F32, F16, BF16, U32, I32, U8 }
  pub struct STensor { name: str, dtype: SDType, shape: Vec<u64>, start: u64, end: u64 }
  pub struct SafeFile { tensors: Vec<STensor>, metadata: Vec<(str, str)>, data_start: u64 }
  @derive(Show) pub enum SafeError { Header { why: str }, Bounds { name: str }, DType { name: str }, Missing { name: str } }
  pub fn parse_safetensors(b: [u8]) -> SafeFile fails { SafeError }
  pub fn SafeFile.f32s(f: SafeFile, b: [u8], name: str) -> Vec<f32> fails { SafeError }   // F32, or F16/BF16 widened
  pub fn SafeFile.u32s(f: SafeFile, b: [u8], name: str) -> Vec<u32> fails { SafeError }
  pub fn SafeFile.meta(f: SafeFile, key: str) -> Option<str>
  ```

- [ ] **Step 1: Write the failing tests**

`descriptor_tests.blood` (with the `fixture` helper): parse `descriptor/dense_min.json`, assert `neuron_count == 16`, `ranges.len() == 2`; `descriptor_hash` equals each entry of `descriptor/hashes.json`; for every case in `descriptor/compare_cases.json`, `compare(a, b)` gives the expected kind and fields; `address_of(neuron_id(l, 0, i)) == (l, i)` for all 16 ids; `parse_descriptor` refuses a copy with a gap in `id_base` (build it by editing the JSON text) with `Invalid { path: "addressing.ranges[1]", .. }`; `label` of id 9 is `"L01 N0001"`; the real descriptor `../descriptors/qwen3.5-4b/bf16.json` (path from the workspace root: `descriptors/qwen3.5-4b/bf16.json`) parses with 294,912 neurons and a matching hash.

`safetensors_tests.blood`: `make_safetensors_fixtures.py` writes `a.safetensors` (`xy` f32 [3, 2] = 0..5, `cell` u32 [3] = 7, 8, 9, metadata `{"grid": "4x2"}`), `half.safetensors` (`h` f16 [2] = 1.5, -2.0; `b` bf16 [2] = 1.0, 3.0), and damaged copies: `overlap.safetensors` (two tensors with overlapping `data_offsets`), `short.safetensors` (data cut by 4 bytes), `hugeheader.safetensors` (header length field 2^40). Tests: values read back exactly; `meta("grid") == .Some("4x2")`; each damaged file fails with the matching `SafeError`; reading `layout/L00.safetensors` from the tiny dataset gives 8 x 2 values equal to the formula in T4.

Run: `scripts/sandbox/run.sh 'blood test pkg/formats'`
Expected: FAIL, undefined.

- [ ] **Step 2: Implement**

`descriptor.blood`: navigate the `std.json.Value` with `get_view`, `at_view`, `as_str`, `as_u64`; every missing or mistyped member fails with its dotted path; apply the same checks as `nx_tools.descriptor.validate` (schema string, 40-hex revision, 64-hex tokenizer hash, one layer spec per layer, contiguous ranges, sum equals `neuron_count`, count below 2^32, known sites, and `meta.hash` optional but 64 lowercase hex when present; it is not compared here). `descriptor_hash` removes `meta.hash` (rebuild the `Object` without that key) and hashes `canonical_json`. `compare` follows the Python reference exactly, including field order (`identity`; then `topology`, `addressing`; marked fields sorted). Only `base_model` gives `identity`; a different `repo` is `Marked` with `repo`. The parser also refuses a `base_model` or `variant` that does not match `[a-z0-9][a-z0-9._-]{0,63}`.

`safetensors.blood`: `n = read_u64(b, 0)`; refuse `n > 100 * 1024 * 1024` or `8 + n > b.len()`; parse the header JSON with `std.json.Value.parse_bytes(b[8..8+n])`; each member except `__metadata__` needs `dtype` in the known set, `shape` (u64 list), `data_offsets` `[start, end]` with `start <= end`, `end <= b.len() - data_start`, `end - start == product(shape) * size(dtype)`; sort by `start` and refuse overlaps. F16 to f32: decode sign, exponent and mantissa by hand (subnormals and infinities included); BF16 to f32: `from_bits(u16 << 16)`.

Run: `scripts/sandbox/run.sh 'blood test pkg/formats'`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add pkg/formats specs/fixtures/safetensors tools/py/nx_tools/make_safetensors_fixtures.py
git commit -s -m "feat(formats): model descriptor parse, hash, compare; safetensors reader"
```

**Done check:** `blood test pkg/formats` passes; the Blood hash of every descriptor fixture equals the Python hash.

---

### Task A3: Pack library

**Files:**
- Create: `pkg/pack/package.blood` (`Package { name: "nx.pack", caps: [], deps: [Dep { name: "nx.formats" }], test_caps: [.Fs], test_deps: [Dep { name: "verify", source: .Blood }] }`)
- Create: `pkg/pack/error.blood`, `chunk.blood`, `manifest.blood`, `writer.blood`, `reader.blood`, `kinds.blood`
- Create: `pkg/pack/chunk_tests.blood`, `manifest_tests.blood`, `kinds_tests.blood`, `fixture_tests.blood`

**Interfaces:**
- Consumes: A0, A2 (`Descriptor`, `parse_descriptor`), T5 spec and fixtures.
- Produces:
  ```blood
  pub const READER_VERSION: u32 = 1u32
  pub const SEGMENT_LIMIT: u64 = 25165824u64
  @derive(Show) pub enum PackError {
      Magic, Truncated { what: str }, Column { name: str, why: str }, Missing { name: str },
      DType { name: str }, Sha { key: str }, Codec { key: str }, TooNew { min_reader: u32 },
      Manifest { why: str }, Kind { key: str }
  }
  @derive(Copy, Eq) pub enum DType { U8, I8, U16, I16, U32, I32, U64, I64, F32, F64 }
  pub struct Column { name: str, dtype: DType, count: u64, bytes: Vec<u8> }
  pub fn Column.u8s(name: str, v: [u8]) -> Column      // and i8s, u16s, u32s, f32s
  pub fn encode_chunk(kind: u16, cols: [Column]) -> Vec<u8> fails { PackError }
  pub struct ColumnRef { name: str, dtype: DType, count: u64, offset: u64 }
  pub struct Chunk { kind: u16, raw: Vec<u8>, cols: Vec<ColumnRef> }
  pub fn decode_chunk(move raw: Vec<u8>) -> Chunk fails { PackError }
  pub fn Chunk.u8s(c: Chunk, name: str) -> Vec<u8> fails { PackError }  // and i8s, u16s, u32s, f32s; dtype checked

  pub struct ChunkEntry { tier: str, kind: str, key: str, seg: u32, offset: u64, length: u64, raw_length: u64, codec: str, sha256: str }
  pub struct SegmentEntry { path: str, size: u64, sha256: str }
  pub struct LensInfo { id: u32, name: str, kind: str, score: str }
  pub struct Params { link_window: u32, map_tokens_per_pole: u32, map_links_per_direction: u32, lod_grid: u32, xy_scale: u32 }
  pub struct Manifest {
      version: u32, min_reader: u32, descriptor: nx.formats.Descriptor, descriptor_hash: str, params: Params,
      lenses: Vec<LensInfo>, default_lens: u32, stats: Vec<str>, enums: Vec<(str, Vec<str>)>,
      vocab_local_count: u32, vocab_block: u32, index_block: u32,
      segments: Vec<SegmentEntry>, chunks: Vec<ChunkEntry>, sources: Vec<(str, str, str)>, notices: Vec<str>
  }
  pub fn parse_manifest(b: [u8]) -> Manifest fails { PackError }     // refuses min_reader > READER_VERSION, unknown format, bad descriptor hash
  pub fn Manifest.find(m: Manifest, key: str) -> Option<ChunkEntry>
  pub fn Manifest.detail_key_for(m: Manifest, id: u32) -> Option<str>   // binary search over D-keys
  pub fn open_chunk(e: ChunkEntry, move stored: Vec<u8>) -> Chunk fails { PackError }   // sha256, codec, raw_length, decode

  pub struct ManifestBase { descriptor_json: std.json.Value, params: Params, lenses: Vec<LensInfo>, default_lens: u32, stats: Vec<str>,
                            enums: Vec<(str, Vec<str>)>, vocab_local_count: u32, vocab_block: u32, index_block: u32,
                            sources: Vec<(str, str, str)>, notices: Vec<str> }
  pub struct PackFiles { manifest: Vec<u8>, segments: Vec<(str, Vec<u8>)> }
  pub struct PackWriter { ... }
  pub fn PackWriter.new(seg_limit: u64) -> PackWriter
  pub fn PackWriter.add(mut w: PackWriter, tier: str, kind: str, key: str, raw: [u8], zstd: bool) fails { PackError }
  pub fn PackWriter.finish(move w: PackWriter, base: ManifestBase) -> PackFiles fails { PackError }

  pub struct Overview { r_supported: Vec<u32>, r_bright: Vec<u8>, lod_range: Vec<u32>, lod_x: Vec<u16>, lod_y: Vec<u16>, lod_n: Vec<u32>, lod_b: Vec<u8>, top_id: Vec<u32>, top_b: Vec<u8> }
  pub struct MapLayer { block: u32, id_base: u32, n: u32, x: Vec<u16>, y: Vec<u16>, flags: Vec<u8>, bright: Vec<u8>, tok: Vec<u32>, lnk: Vec<u32>, lnk_w: Vec<i8>, lnk_scale: f32 }
  pub struct DetailBlock { first: u32, count: u32, lens_nid: Vec<u32>, lens_id: Vec<u8>, lens_pole: Vec<u8>, lens_tok: Vec<u32>, lens_score: Vec<f32>,
                           link_nid: Vec<u32>, link_dir: Vec<u8>, link_other: Vec<u32>, link_w: Vec<f32>, link_kind: Vec<u8>,
                           stat_nid: Vec<u32>, stat_pole: Vec<u8>, stat_id: Vec<u16>, stat_v: Vec<f32> }
  pub struct VocabBlock { first: u32, global: Vec<u32>, txt_off: Vec<u32>, txt: Vec<u8> }
  pub struct TokenIndexBlock { first: u32, post_off: Vec<u32>, post_nid: Vec<u32>, post_lens: Vec<u8>, post_pole: Vec<u8> }
  pub fn Overview.from_chunk(c: Chunk, m: Manifest) -> Overview fails { PackError }        // and to_columns(o) -> Vec<Column>
  pub fn MapLayer.from_chunk(c: Chunk, m: Manifest, block: u32) -> MapLayer fails { PackError }   // block: one (layer, group), counted in id order
  pub fn DetailBlock.from_chunk(c: Chunk, m: Manifest) -> DetailBlock fails { PackError }
  pub fn VocabBlock.from_chunk(c: Chunk) -> VocabBlock fails { PackError }                  // validates UTF-8 of every entry
  pub fn TokenIndexBlock.from_chunk(c: Chunk, m: Manifest) -> TokenIndexBlock fails { PackError }
  pub fn VocabBlock.text(b: VocabBlock, local: u32) -> str
  pub fn DetailBlock.rows_of(b: DetailBlock, id: u32) -> (u64, u64)   // lens row range for a neuron, by binary search; same for links and stats via links_of (one range per neuron, both directions), stats_of
  ```
  Each `from_chunk` checks the chunk kind code and every column's dtype and length against the spec and fails with `PackError.Column` naming the column; each type has `to_columns` for the packer.

- [ ] **Step 1: Write the failing tests**

`chunk_tests.blood`:
```blood
namespace nx.pack

test "chunk round trip is byte-identical" (seed: u64, mut t: std.Tape) {
    let n = t.pick(50u64)
    let xs = Vec.new<u32>()
    for _ in 0..n { xs.push(t.draw<u32>()) }
    let ws = Vec.new<i8>()
    for _ in 0..t.pick(9u64) { ws.push(t.draw<i8>()) }
    let raw = encode_chunk(2u16, [Column.u32s("lnk", xs), Column.i8s("lnk_w", ws)])?
    assert raw.len() % 8u64 == 0u64
    let c = decode_chunk(raw.clone())?
    assert c.kind == 2u16
    assert c.u32s("lnk")? == xs
    assert c.i8s("lnk_w")? == ws
    let again = encode_chunk(2u16, [Column.u32s("lnk", c.u32s("lnk")?), Column.i8s("lnk_w", c.i8s("lnk_w")?)])?
    assert again == raw
}

test "misaligned offset is refused" {
    let raw = encode_chunk(1u16, [Column.u32s("a", [1u32, 2u32])])?
    raw[16u64 + 32u64] = raw[16u64 + 32u64] + 1u8
    let r = try decode_chunk(move raw)
    assert r.is_err()
}

test "wrong dtype read fails" {
    let c = decode_chunk(encode_chunk(1u16, [Column.u16s("x", [1u16])])?)?
    let r = try c.u32s("x")
    assert r.is_err()
}
```
`fixture_tests.blood`: for `pack/tiny_none` and `pack/tiny_zstd`, parse the manifest, open every chunk from the segment files (read with `std.sys.Fs.read` and slice by offset), decode each by its kind, and check: map layer 0 has `n == 8` and `x.len() == 8`; `VocabBlock.text` of local 3 is `" cat"` and local 4 is `"\n"`; detail blocks cover ids 0..15 once. The `bad/` fixtures: `min_reader_2` fails with `TooNew { min_reader: 2 }`; `truncated_manifest` fails with `Manifest`; `flipped_chunk` fails with `Sha`; `unknown_dtype` fails with `Column` or `DType`.
`manifest_tests.blood`: a writer round trip: build three chunks with `PackWriter` at `seg_limit` 64, finish, assert more than one segment, re-parse the manifest bytes, open each chunk and get the raw bytes back; the manifest bytes equal `canonical_json` of their own parse (canonical output).
`kinds_tests.blood`: for each kind, `to_columns` then `encode_chunk` then `decode_chunk` then `from_chunk` returns an equal value, on generated data (property test with `std.Tape`), and a map layer whose `tok` column has the wrong length fails with `Column { name: "tok", .. }`.

Run: `scripts/sandbox/run.sh 'blood test pkg/pack'`
Expected: FAIL.

- [ ] **Step 2: Implement**

`chunk.blood` follows the byte layout in T5 Interfaces exactly (header 16 bytes, 40-byte directory entries, offsets aligned to 8, zero padding). `decode_chunk` checks magic, length multiple of 8, directory inside the buffer, names ASCII `[a-z0-9_]` NUL-padded and unique, dtype known, offsets aligned, ascending, non-overlapping, data inside the buffer.

`manifest.blood`: parse with `std.json.Value.parse_bytes`, navigate members, `parse_descriptor` on `descriptor`, compare its hash with `descriptor_hash`; check `format == "nx.pack"` and `min_reader <= READER_VERSION` before anything else so a newer pack gives `TooNew` and nothing partial. The writer builds the manifest as a `std.json.Value` and serialises it with `nx.formats.canonical_json`.

`reader.blood` `open_chunk`: SHA-256 of `stored` against `e.sha256` (fail `Sha`), then for `zstd` decompress with a maximum output of `e.raw_length` (fail `Codec` on error or a different length), then `decode_chunk`. Find the zstd one-shot functions with `blood map --sig 'std.compress.zstd.*'`; the writer compresses at level 9 with the content size in the frame header so the Python validator's `zstandard` decoder accepts it.

`writer.blood`: segments as `Vec<u8>` buffers; a chunk goes into the current segment unless it would pass `seg_limit`; a chunk above the limit fails.

Run: `scripts/sandbox/run.sh 'blood test pkg/pack'`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add pkg/pack
git commit -s -m "feat(pack): chunk codec, manifest, writer, verified reader, typed chunk kinds"
```

**Done check:** `blood test pkg/pack` passes, including the Python-built fixtures and the four damaged packs (Review focus 2).

---

### Task A4: CPU splat renderer

**Files:**
- Create: `pkg/render/package.blood` (`Package { name: "nx.render", caps: [], deps: [Dep { name: "nx.formats" }], test_deps: [Dep { name: "verify", source: .Blood }] }`)
- Create: `pkg/render/math.blood`, `camera.blood`, `frame.blood`, `splat.blood`, `lines.blood`, `tonemap.blood`, `pick.blood`
- Create: `pkg/render/splat_tests.blood`, `pkg/render/pick_tests.blood`, `pkg/render/camera_tests.blood`

**Interfaces:**
- Consumes: A0 (`sha256_hex`).
- Produces (the renderer boundary: visible points, camera and style in; frame and pick out):
  ```blood
  @derive(Copy, Eq) pub struct Vec3 { x: f32, y: f32, z: f32 }
  @derive(Copy, Eq) pub struct Rgb { r: u8, g: u8, b: u8 }
  @derive(Copy, Eq) pub struct Camera { target: Vec3, distance: f32, yaw: f32, pitch: f32, fov_deg: f32 = 32.0 }
  pub struct Points { pos: Vec<Vec3> = [], color: Vec<Rgb> = [], size: Vec<u8> = [] }   // size class 0, 1, 2
  pub fn Points.clear(mut p: Points)                                                      // keeps capacity
  pub fn Points.push(mut p: Points, pos: Vec3, color: Rgb, size: u8)
  @derive(Copy, Eq) pub struct Line { a: Vec3, b: Vec3, color: Rgb }
  pub const MAX_W: u32 = 1280u32     // 720p until 1080p is measured on the owner's laptop (D1)
  pub const MAX_H: u32 = 720u32
  pub struct Frame { w: u32, h: u32, rgba: Vec<u8>, ... private scratch ... }
  pub fn Frame.new() -> Frame
  pub fn Frame.resize(mut f: Frame, w: u32, h: u32) -> bool      // clamps to 1..MAX; reallocates only on change
  pub fn Frame.reserve_points(mut f: Frame, n: u64)               // grows scratch once
  pub fn render(mut f: Frame, cam: Camera, pts: Points, lines: [Line])
  pub fn render_bands(mut f: Frame, cam: Camera, pts: Points, lines: [Line], bands: u32)   // for the band-invariance test
  pub fn pick(f: Frame, pts: Points, x: f32, y: f32, radius_px: f32) -> Option<u32>       // index into pts, nearest within radius, nearer depth wins ties
  pub fn frame_sha256(f: Frame) -> str
  pub fn Camera.orbit(c: Camera, dyaw: f32, dpitch: f32) -> Camera      // pitch clamped to (-89, 89) degrees
  pub fn Camera.zoom(c: Camera, factor: f32) -> Camera                   // distance * factor, clamped to [0.5, 500]
  pub fn Camera.lerp(a: Camera, b: Camera, t: f32) -> Camera
  ```

The pipeline (from `docs/spec.md` section 4, kept integer where order could matter):
1. **Project:** compute the view-projection matrix in f32 from the camera; per point, clip-space transform; cull behind the near plane (0.05) or outside the screen by more than the kernel radius; store screen x and y in fixed point (1/4 pixel, `i32`), depth (`f32`) and the index in `vis`.
2. **Bin:** split rows into `bands` horizontal bands; count points per band (a point whose kernel crosses a band edge counts in both), prefix sum, scatter indices.
3. **Splat:** per band, for each point add a precomputed integer Gaussian kernel (3 radii by size class, 4 x 4 sub-pixel offset variants from the fractional quarter pixel) times the point colour into `acc` (`u32` per channel, three per pixel), clipped to the band. Integer adds make the result independent of point order and band count.
4. **Lines:** additive, antialiased (Xiaolin Wu) into the same accumulators, integer weights.
5. **Tonemap:** per channel `out = round(255 * (1 - exp(-k * acc / S)))` through a 4,096-entry lookup table built once in `Frame.new` (index `min(acc >> SHIFT, 4095)`), alpha 255.

All scratch (`acc`, screen arrays, band lists) lives in `Frame` and is sized by `resize` and `reserve_points`; `render` allocates nothing when the size and point count did not grow.

- [ ] **Step 1: Write the failing tests**

`splat_tests.blood`:
```blood
namespace nx.render

// The LCG relies on wrapping multiplication; Blood traps on overflow without this.
@overflow(wrap)
fn cloud(n: u64, seed: u64) -> Points {
    let p = Points {}
    let s = seed
    for i in 0..n {
        s = (s * 6364136223846793005u64 + 1442695040888963407u64)
        let x = ((s >> 40).to_f32() / 16777216.0) * 8.0 - 4.0
        s = (s * 6364136223846793005u64 + 1442695040888963407u64)
        let y = ((s >> 40).to_f32() / 16777216.0) * 8.0 - 4.0
        s = (s * 6364136223846793005u64 + 1442695040888963407u64)
        let z = ((s >> 40).to_f32() / 16777216.0) * 8.0 - 4.0
        p.push(Vec3 { x, y, z }, Rgb { r: (i % 256).to_u8(), g: 128u8, b: 255u8 }, (i % 3).to_u8())
    }
    p
}

fn cam() -> Camera { Camera { target: Vec3 { x: 0.0, y: 0.0, z: 0.0 }, distance: 14.0, yaw: 0.6, pitch: 0.3 } }

test "golden frame" {
    let f = Frame.new()
    let _ = f.resize(320u32, 180u32)
    render(mut f, cam(), cloud(2000u64, 1u64), [])
    assert frame_sha256(f) == GOLDEN_320
}

test "band count does not change the image" (seed: u64, mut t: std.Tape) {
    let pts = cloud(500u64, seed)
    let a = Frame.new()
    let b = Frame.new()
    let _ = a.resize(160u32, 90u32)
    let _ = b.resize(160u32, 90u32)
    render_bands(mut a, cam(), pts, [], 1u32)
    render_bands(mut b, cam(), pts, [], 1u32 + t.pick(16u64).to_u32())
    assert a.rgba == b.rgba
}

test "point order does not change the image" (seed: u64) {
    let pts = cloud(400u64, seed)
    let rev = Points {}
    for i in 0..pts.pos.len() {
        let j = pts.pos.len() - 1u64 - i
        rev.push(pts.pos[j], pts.color[j], pts.size[j])
    }
    let a = Frame.new()
    let b = Frame.new()
    let _ = a.resize(160u32, 90u32)
    let _ = b.resize(160u32, 90u32)
    render(mut a, cam(), pts, [])
    render(mut b, cam(), rev, [])
    assert a.rgba == b.rgba
}

test "points behind the camera draw nothing" {
    let p = Points {}
    p.push(Vec3 { x: 0.0, y: 0.0, z: 100.0 }, Rgb { r: 255u8, g: 255u8, b: 255u8 }, 2u8)
    let f = Frame.new()
    let _ = f.resize(64u32, 64u32)
    let c = Camera { target: Vec3 { x: 0.0, y: 0.0, z: 0.0 }, distance: 5.0, yaw: 0.0, pitch: 0.0 }
    render(mut f, c, p, [])
    let empty = Frame.new()
    let _ = empty.resize(64u32, 64u32)
    render(mut empty, c, Points {}, [])
    assert f.rgba == empty.rgba
}

test "extreme sizes clamp and never trap" {
    let f = Frame.new()
    let _ = f.resize(0u32, 0u32)
    assert f.w == 1u32 && f.h == 1u32
    render(mut f, cam(), cloud(100u64, 3u64), [])
    let _ = f.resize(7680u32, 4320u32)
    assert f.w == MAX_W && f.h == MAX_H
    assert f.rgba.len() == MAX_W.to_u64() * MAX_H.to_u64() * 4u64
}

test "tonemap is monotonic" {
    let f = Frame.new()
    assert tonemap_monotonic(f)
}

@budget(max_heap_allocs: 0)
fn warm_render(mut f: Frame, pts: Points) { render(mut f, cam(), pts, []) }

test "warm frames allocate nothing" {
    let f = Frame.new()
    let pts = cloud(3000u64, 9u64)
    let _ = f.resize(320u32, 180u32)
    f.reserve_points(pts.pos.len())
    render(mut f, cam(), pts, [])
    let before = std.perf.heap_allocs()
    warm_render(mut f, pts)
    warm_render(mut f, pts)
    assert std.perf.heap_allocs() == before
}
```
`GOLDEN_320` starts as `pub const GOLDEN_320: str = ""` in `splat_tests.blood`; Step 3 fills it in.

`pick_tests.blood`: on random clouds (property test), `pick(f, pts, x, y, 8.0)` equals a brute-force oracle that scans every visible point's projected position (exposed by a test-only accessor `Frame.screen_of(f, i) -> Option<(f32, f32, f32)>`) for the nearest within 8 px, ties to smaller depth then smaller index; `pick` on an empty frame is `.None`.

`camera_tests.blood`: `orbit` clamps pitch at 89 degrees; `zoom` clamps distance; `lerp(a, b, 0) == a`, `lerp(a, b, 1) == b`; lerp is continuous (difference between t and t + 1e-3 below 1e-2 in every field).

Run: `scripts/sandbox/run.sh 'blood test pkg/render'`
Expected: FAIL.

- [ ] **Step 2: Implement**

Write the five stages as described above. Kernel tables: for radius r in {1, 2, 3} pixels and sub-pixel offset (ox, oy) in quarters, weights `round(255 * exp(-((dx - ox)^2 + (dy - oy)^2) / (2 * (r / 2)^2)))` over `(2r + 1)^2` taps, computed once in `Frame.new`. The constants `k` and `S` in the tonemap are chosen so a single size-1 point at full colour lands near 200 and dense regions saturate gently; record the values. `tonemap_monotonic` (a `pub fn` for the test) checks the lookup table never decreases.

Rendering stays single-threaded in A4. E1 measures it against the frame budget and, if native p95 is over budget, parallelises bands with `std.tasks.par_for_chunks_mut` (signature at v0.0.24: `par_for_chunks_mut<T: std.Portable>(mut items: [T], chunk_len: u64, f: |u64, mut [T]| -> () from {}) needs { Tasks }`); the band structure exists now so that change touches only the splat loop.

- [ ] **Step 3: Pin the golden hash**

Run: `scripts/sandbox/run.sh 'blood test pkg/render -k golden --show-output'`
Expected: FAIL with the actual hash shown in the assertion. Check the frame is sane first: add a temporary test that writes `f.rgba` as a binary PPM to `/work/golden.ppm`, look at it (`scripts/sandbox/run.sh 'base64 -w0 /work/golden.ppm'`, decode locally under `out/`, open with the Read tool), remove the temporary test, then set `GOLDEN_320` to the printed hash and re-run.
Expected: PASS for the whole package.

- [ ] **Step 4: Commit**

```bash
git add pkg/render
git commit -s -m "feat(render): deterministic integer CPU splat with picking and golden frame"
```

**Done check:** `blood test pkg/render` passes: golden, band and order invariance, culling, clamped sizes (Review focus 4), monotonic tonemap, zero warm allocations, pick oracle.

---

### Task A5: Engine messages and recorded engine

**Files:**
- Create: `pkg/engine/package.blood` (`Package { name: "nx.engine", caps: [], deps: [Dep { name: "nx.formats" }, Dep { name: "msgpack", source: .Blood }], test_caps: [.Fs] }`)
- Create: `pkg/engine/messages.blood`, `pkg/engine/recording.blood`, `pkg/engine/recorded.blood`
- Create: `pkg/engine/messages_tests.blood`, `pkg/engine/recorded_tests.blood`

**Interfaces:**
- Consumes: A0, A2 (`parse_descriptor`, `Descriptor`), T3 spec and fixtures.
- Produces:
  ```blood
  @derive(Show) pub enum EngineError { Decode { why: str }, Remote { code: str, message: str }, NotRecorded, BadRecording { why: str } }
  pub struct Hello { descriptor: nx.formats.Descriptor, descriptor_hash: str, engine_name: str, engine_commit: str,
                     sites: Vec<str>, ops: Vec<str>, reducers: Vec<str>, max_batch: u64, max_capture_bytes: u64 }
  pub struct TopK { tokens: Vec<u32>, positions: u64, k: u64, neurons: Vec<u32>, values: Vec<f32> }   // neurons and values are [positions * k]
  pub fn hello_request(id: u64) -> Vec<u8>
  pub fn read_topk_request(id: u64, site: str, k: u64, text: str) -> Vec<u8>     // selector all layers, all positions
  pub fn response_id(b: [u8]) -> u64 fails { EngineError }
  pub fn decode_hello(b: [u8]) -> Hello fails { EngineError }
  pub fn decode_topk(b: [u8]) -> TopK fails { EngineError }
  pub struct Recorded { ... }
  pub fn Recorded.open(b: [u8]) -> Recorded fails { EngineError }
  pub fn Recorded.request(mut r: Recorded, req: [u8]) -> Vec<Vec<u8>> fails { EngineError }   // responses with the id rewritten
  ```

- [ ] **Step 1: Write the failing tests**

`messages_tests.blood`: `hello_request(7)` decodes (with `msgpack.decode_value`) to a map with `v` 1, `id` 7, `op` `"hello"`; `read_topk_request` carries `reducer.kind == "topk"`, `reducer.k == 16`, `prompt.text`; `decode_hello` on the response record of `engine/hello_exact.nxr` gives the Qwen3.5-4B descriptor with 294,912 neurons and ops containing `"read"`; on `hello_dtype.nxr` the descriptor's dtype is `q4_k_m` and `nx.formats.compare` with the real descriptor gives `Marked` with `["dtype"]`; an error response gives `EngineError.Remote`; a tensor whose `data` length disagrees with its shape gives `Decode`.

`recorded_tests.blood`: open `engine/read_topk.nxr`; send `hello_request(41)`: one response whose `response_id` is 41; send `read_topk_request(42, "mlp_act", 16, "The cat sat on the mat.")`: one response, id 42, `decode_topk` gives 7 positions x 16 with every neuron below 294,912; a second identical read fails with `NotRecorded` (each recorded request is used once); a read with different text fails with `NotRecorded`; a recording cut mid-record fails with `BadRecording`.

Run: `scripts/sandbox/run.sh 'blood test pkg/engine'`
Expected: FAIL.

- [ ] **Step 2: Implement**

`messages.blood` encodes requests with `msgpack.Writer` (`write_map_len`, `write_str`, `write_uint64`, `write_bool`, `write_nil`; keys written in sorted order so requests are byte-stable) and decodes responses with `msgpack.decode_value` then `Value.get_view`. Tensors: check `dtype`, `shape` and `len(data)`, then read little-endian values with `nx.formats.read_u32` / `read_f32`. The descriptor inside `hello` arrives as a msgpack map; convert it to `std.json.Value` (a small recursive converter: maps to `Object`, arrays to `List`, strings, integers, booleans, nil) and call `parse_descriptor`, so one parser serves files and the wire. Read `pkg/msgpack/value.blood` at v0.0.24 for the `Value` variant names before writing the converter.

`recording.blood` parses `NXR1` records (direction byte, u32 length, bytes) with bounds checks. `recorded.blood` keeps each recorded request with a `used` flag and its responses; `request` decodes the live request, removes `id`, and finds the first unused recorded request that is equal under the rule in T3 (maps as unordered key sets, other values exactly), marks it used (a recorded request's responses are the direction 1 records after it that carry its `id`, not simply the records that follow it), and re-encodes each response with the live `id` (decode to `Value`, replace `id`, `msgpack.encode_value`).

Run: `scripts/sandbox/run.sh 'blood test pkg/engine'`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add pkg/engine
git commit -s -m "feat(engine): engine API messages and the recorded engine"
```

**Done check:** `blood test pkg/engine` passes on all three recordings.

---

### Task A6: Bridge storage and range hardening

**Files:**
- Modify: `web/bridge.js`, `web/bridge_test.js`

**Interfaces:**
- Consumes: T6 `bridge.js`.
- Produces (B2's `nx.app` wire encoder and D2's `main.js` follow this exactly):
  - Request record, padded to 4 bytes: `[u32 id][u8 kind][u8 0][u16 0][u32 key_len][key bytes][u64 offset][u64 length][u32 data_len][data bytes]`. Kinds: 1 read (key = URL; `length` 0 = whole resource), 2 cache get (key = SHA-256 hex), 3 cache put (key, data), 4 cache delete (key), 5 cache list.
  - Reply: `{ id, status, data }`, status 0 ok, 1 not found, 2 failed. A list reply's data is records `[u32 key_len][key][u64 size]`.
  - `export function takeRequests(e, handle) -> Array<request>` and `export async function deliverReplies(e, handle, replies)`: allocate with `e.blood_alloc(n, 16)`, re-read `e.memory.buffer` after the call, copy, call `e.nx_take_requests` / `e.nx_reply`, then `e.blood_free`.
  - `class Bridge { constructor({ fetchImpl, cache }) }` where `cache` implements `get(key) -> Uint8Array|null`, `put(key, bytes)`, `delete(key)`, `list() -> [{key, size}]`; the default is a Cache API store under the same-origin path `/__nx_cache/<key>` (never fetched over the network).

- [ ] **Step 1: Write the failing tests**

Add to `web/bridge_test.js`:
```js
import { Bridge, parseRequests, encodeRequestForTest, takeRequests, deliverReplies, MemoryCache } from './bridge.js'

const read = (id, offset, length) => ({ id, kind: 1, key: 'seg/0000.bin', offset, length, data: new Uint8Array(0) })

test('200 with the whole file is sliced to the range', async () => {
  const whole = Uint8Array.from({ length: 300 }, (_, i) => i % 256)
  const b = new Bridge({ fetchImpl: async () => new Response(whole, { status: 200 }), cache: new MemoryCache() })
  const [r] = await b.run([read(1, 100n, 100n)])
  expect(r.status).toBe(0)
  expect(Array.from(r.data.slice(0, 3))).toEqual([100, 101, 102])
  expect(r.data.length).toBe(100)
})

test('206 of the wrong length fails', async () => {
  const b = new Bridge({ fetchImpl: async () => new Response(new Uint8Array(99), { status: 206 }), cache: new MemoryCache() })
  const [r] = await b.run([read(1, 100n, 100n)])
  expect(r.status).toBe(2)
})

test('200 that is neither the range nor the whole file fails', async () => {
  const b = new Bridge({ fetchImpl: async () => new Response('<html>oops</html>', { status: 200 }), cache: new MemoryCache() })
  const [r] = await b.run([read(1, 100n, 100n)])
  expect(r.status).toBe(2)
})

test('cache put, get, list, delete', async () => {
  const cache = new MemoryCache()
  const b = new Bridge({ fetchImpl: async () => { throw Error('no network') }, cache })
  const put = { id: 1, kind: 3, key: 'ab'.repeat(32), offset: 0n, length: 0n, data: new Uint8Array([1, 2, 3]) }
  const get = { ...put, id: 2, kind: 2, data: new Uint8Array(0) }
  const list = { ...put, id: 3, kind: 5, key: '', data: new Uint8Array(0) }
  const del = { ...put, id: 4, kind: 4, data: new Uint8Array(0) }
  const [p, g, l, d] = await b.run([put, get, list, del])
  expect([p.status, g.status, l.status, d.status]).toEqual([0, 0, 0, 0])
  expect(Array.from(g.data)).toEqual([1, 2, 3])
  expect(l.data.length).toBe(4 + 64 + 8)
  const [miss] = await b.run([get])
  expect(miss.status).toBe(1)
})

test('deliverReplies survives memory.grow inside blood_alloc', async () => {
  let mem = new ArrayBuffer(64 * 1024)
  const got = []
  const e = {
    get memory() { return { buffer: mem } },
    blood_alloc(n) { mem = new ArrayBuffer(mem.byteLength * 2); return 1024 },
    blood_free() {},
    nx_reply(handle, id, status, ptr, len) { got.push(Array.from(new Uint8Array(mem, ptr, len))); return 1 },
  }
  await deliverReplies(e, 1n, [{ id: 9, status: 0, data: new Uint8Array([5, 6, 7]) }])
  expect(got).toEqual([[5, 6, 7]])
})

test('round trip of the request record with data', () => {
  const r = { id: 3, kind: 3, key: 'k', offset: 0n, length: 0n, data: new Uint8Array([9, 8]) }
  expect(parseRequests(encodeRequestForTest(r))).toEqual([r])
})
```
Update the two T6 tests to the new record shape (`key` instead of `url`, plus `data`).

Run: `scripts/sandbox/run.sh 'bun test web/'`
Expected: FAIL.

- [ ] **Step 2: Implement**

In `bridge.js`: extend `parseRequests` and `encodeRequestForTest` with `data_len` and `data`; `Bridge.one` dispatches on kind; for reads with `length > 0`: a 206 must carry exactly `length` bytes; a 200 is accepted only if its body is at least `offset + length` bytes long, and is then sliced; anything else is status 2; 404 is status 1. `MemoryCache` (for tests) and `CacheApiCache` (default) implement the four storage methods; `list` returns sizes from the stored bodies' lengths. `takeRequests` and `deliverReplies` as in Interfaces. No eviction logic here: Blood decides what to delete.

Run: `scripts/sandbox/run.sh 'bun test web/'`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add web/bridge.js web/bridge_test.js
git commit -s -m "feat(web): bridge storage primitives and strict range handling"
```

**Done check:** `bun test web/` passes, covering Review focus 1 (bridge side) and 5.

---

### Task B1: Packer

**Files:**
- Modify: `apps/packer/package.blood` (deps `nx.formats`, `nx.pack`, `arrow`; `test_caps: [.Fs]`), `apps/packer/main.blood`
- Create: `apps/packer/dataset.blood` (read the canonical dataset), `apps/packer/vocab.blood` (local vocabulary), `apps/packer/tiers.blood` (overview, map, detail, vocab, token index), `apps/packer/check.blood` (input validation)
- Create: `apps/packer/packer_tests.blood`

**Interfaces:**
- Consumes: A2 (`parse_descriptor`, `parse_safetensors`), A3 (`PackWriter`, chunk kinds and `to_columns`), T4 dataset spec, T5 pack spec, `pkg/arrow` (`FileReader.new(src)`, `num_batches`, `read_batch(mut r, src, i) -> RecordBatch`, `RecordBatch.column_by_name(name) -> Option<view Array>`, `Array.Primitive(p)` with `p.u32_at(i)`, `p.f32_at(i)`, `p.u8_at(i)`, `p.i8_at(i)`, `Array.Binary(b)` with `b.get_str(i)`, `Array.Dictionary(..)` for `stat`: read `DictionaryArray` in `pkg/arrow/array.blood` at v0.0.24 for its accessors).
- Produces: `nx-packer <dataset-dir> <pack-dir> [--codec zstd|none] [--seg-limit BYTES] [--vocab-block N] [--index-block N] [--detail-neurons N]`, exit 0 with a per-tier size table on stdout, exit 1 with one line per validation failure. The last three options fix block sizes so the output can be compared with the reference packer's. Library entry for tests (with the same three block options as further parameters): `pub fn pack_dataset(src: str, out: str, zstd: bool, seg_limit: u64) -> PackReport fails { PackerError } needs { std.sys.Fs }`, `pub struct PackReport { tiers: Vec<(str, u64)>, chunks: u64, segments: u64, local_vocab: u32 }`.

Build rules (normative): follow "Derivation from `nx.dataset/1`" and the column rules in `specs/pack-format.md`. Specific to this packer:
- Detail blocks: contiguous neuron ids; close a block when its estimated raw size reaches 196,608 bytes (14 bytes per lens row, 14 per link row with two rows per dataset link, 11 per stat row, plus headers) or at the last neuron; every neuron in exactly one block. `--detail-neurons N` replaces the size rule with N neurons per block.
- Vocab blocks of 8,192 local tokens; token-index blocks of 4,096 local tokens.
- `notices` holds one line per source and the licence notices (catalog Apache-2.0 NOTICE text summary, upstream MIT copyright line).
- The reference for every rule is `tools/py/nx_tools/pack_from_dataset.py`. All real arithmetic is binary64 and `p99` is nearest-rank.
- The Arrow reader refuses a compressed body or a dictionary delta: the Python dataset validator does not detect either.
- A map chunk covers one block, so map links need the link shards of every layer within `link_window` of it, not only the block's own shard.
- Determinism: the same dataset gives byte-identical packs.

- [ ] **Step 1: Write the failing tests**

`apps/packer/packer_tests.blood`:
```blood
namespace nx.packer

test "tiny dataset packs and every chunk opens" {
    provide { std.sys.Host } {
        let out = std.r#test.TempDir.with_prefix("nxpack")?
        let rep = pack_dataset("specs/fixtures/dataset/tiny", out.path(), true, 25165824u64)?
        assert rep.chunks > 0u64
        let m = nx.pack.parse_manifest(std.sys.Fs.read(std.path.join(out.path(), "manifest.json"))?)?
        assert m.descriptor.neuron_count == 16u32
        for e in m.chunks {
            let seg = std.sys.Fs.read(std.path.join(out.path(), m.segments[e.seg.to_u64()].path))?
            let stored = seg.slice(e.offset, e.offset + e.length)
            let _ = nx.pack.open_chunk(e, move stored)?
        }
        out.close()?
    }
}

test "packing twice gives identical bytes" {
    provide { std.sys.Host } {
        let a = std.r#test.TempDir.with_prefix("nxa")?
        let b = std.r#test.TempDir.with_prefix("nxb")?
        let _ = pack_dataset("specs/fixtures/dataset/tiny", a.path(), true, 4096u64)?
        let _ = pack_dataset("specs/fixtures/dataset/tiny", b.path(), true, 4096u64)?
        assert std.sys.Fs.read(std.path.join(a.path(), "manifest.json"))? == std.sys.Fs.read(std.path.join(b.path(), "manifest.json"))?
        a.close()?
        b.close()?
    }
}

test "map tokens come from the steer lens in rank order" {
    provide { std.sys.Host } {
        let out = std.r#test.TempDir.with_prefix("nxt")?
        let _ = pack_dataset("specs/fixtures/dataset/tiny", out.path(), false, 25165824u64)?
        let layer0 = load_map_layer_for_test(out.path(), 0u32)?
        let vocab = load_vocab_for_test(out.path())?
        // make_tiny_dataset puts steer tokens tok1, tok3, tok4 on neuron 0, pole 0
        assert vocab.text(layer0.tok[0]) == "tok1"
        out.close()?
    }
}
```
Add a fourth test: a copy of the tiny dataset with one `lens` shard whose rows are out of order (write it in the test with `pkg/arrow` builders, or ship a pre-made broken copy under `specs/fixtures/dataset/tiny_unsorted/` generated by a `--unsorted` flag on `make_tiny_dataset.py`) must make `pack_dataset` fail with a `PackerError.Input` naming the file. `load_map_layer_for_test` and `load_vocab_for_test` are small helpers in the test file that open the manifest and decode one chunk.

Add the derivation test, the one that shows the packer is correct: pack `specs/fixtures/dataset/tiny` with codec `none`, `vocab_block` 8, `index_block` 8 and 4 neurons per detail block. The overview, every map chunk, every vocab block and every token index block must have the same `sha256` as in `specs/fixtures/pack/tiny_none/manifest.json`, and the detail columns, concatenated over blocks in key order, must equal the fixture's. Compare with codec `none` only, because zstd output differs between implementations.

Run: `scripts/sandbox/run.sh 'blood test apps/packer'`
Expected: FAIL.

- [ ] **Step 2: Implement**

`dataset.blood` reads `descriptor.json` (parse and check the hash), `manifest.json`, and per block (one (layer, group)): `neurons`, `layout` (safetensors `xy`), `lens`, `links`, `stats` shards, checking each shard's SHA-256 against the manifest before parsing. `check.blood` applies the dataset rules the packer relies on (sort orders, id ranges, token ids below `vocab_size`, poles, link direction `source < target`, link window) and collects `PackerError.Input { file, why }`. `vocab.blood` collects every token id from every lens shard in a first pass (a sorted, deduplicated `Vec<u32>`), then maps global to local ids by binary search, and reads texts from `vocab.arrow`. `tiers.blood` builds each chunk with the A3 `to_columns` functions and adds it to the `PackWriter` in the T5 order. `main.blood` parses arguments, runs `pack_dataset` inside `provide { std.sys.Host }`, writes the segments and manifest, prints the size table. Memory: process one block at a time for map and detail, with the link shards inside its window; keep only the vocabulary, postings and brightness arrays model-wide.

Add the Python validator to the gate: in `scripts/check.sh`, after `blood test`, build the tiny pack with the packer (`blood run nx.packer.main -- specs/fixtures/dataset/tiny out/tiny-pack`) and run `uv run python -m nx_tools.validate_pack ../../out/tiny-pack` from `tools/py`.

Run: `scripts/sandbox/run.sh 'blood test apps/packer && sh scripts/check.sh'`
Expected: PASS; the validator prints its size table for the Blood-built tiny pack.

- [ ] **Step 3: Commit**

```bash
git add apps/packer scripts/check.sh specs/fixtures/dataset tools/py/nx_tools/make_tiny_dataset.py
git commit -s -m "feat(packer): canonical dataset to three-tier pack, validated by the Python reader"
```

**Done check:** `blood test apps/packer` passes; the Blood-built tiny pack passes `validate_pack`; two runs are byte-identical.

---

### Task B2: App core (state, commands, platform, loader, cache, engine link)

**Files:**
- Create: `pkg/app/package.blood` (`Package { name: "nx.app", caps: [], deps: [Dep { name: "nx.formats" }, Dep { name: "nx.pack" }, Dep { name: "nx.render" }, Dep { name: "nx.engine" }], test_caps: [.Fs], test_deps: [Dep { name: "verify", source: .Blood }] }`)
- Create: `pkg/app/limits.blood`, `platform.blood`, `wire.blood`, `state.blood`, `command.blood`, `update.blood`, `loader.blood`, `cache.blood`, `geometry.blood`, `engine_link.blood`
- Create: `pkg/app/loader_tests.blood`, `cache_tests.blood`, `wire_tests.blood`, `command_tests.blood`, `geometry_tests.blood`, `engine_tests.blood`, `test_support.blood` (the `serve` helper, test-only)

**Interfaces:**
- Consumes: A2, A3, A4 (`Camera`, `Vec3`), A5, A6 wire layout, T5 fixtures, T3 recordings.
- Produces (C1, C2, D1, D2 rely on these names):
  ```blood
  // limits.blood: values from Global constraints, moved to the config file once q5 is designed
  pub const LINK_WINDOW: u32 = 4u32
  pub const WEB_CACHE_CAP: u64 = 536870912u64
  pub const POINT_BUDGET_NATIVE: u64 = 500000u64
  pub const POINT_BUDGET_WEB: u64 = 150000u64
  pub const MAP_CONCURRENCY: u64 = 4u64
  pub const PUMP_MS: u64 = 16u64
  pub const TICK_MS: u64 = 16u64
  pub const CHUNK_RETRIES: u8 = 1u8
  pub const DETAIL_BLOCKS_IN_MEMORY: u64 = 64u64   // LRU; keeps wasm memory bounded on long sessions
  pub const NEURON_CAP: u64 = 9000000u64           // upper end of the spec's 7-9M range until the default is decided
  pub const CLICK_SLOP: f32 = 4.0f32               // a drag that ends within this many points of the press, on both axes, is a click
  pub const ZOOM_PER_POINT: f32 = 0.003f32         // camera distance factor is exp(dy * this); a native wheel notch is 36 points

  // platform.blood
  @derive(Copy, Eq) pub enum Status { Ok, NotFound, Failed }
  pub enum Request {
      Read { id: u32, url: str, offset: u64, length: u64 }      // length 0 = whole resource
      CacheGet { id: u32, key: str }
      CachePut { id: u32, key: str, data: Vec<u8> }
      CacheDelete { id: u32, key: str }
      CacheList { id: u32 }
  }
  pub struct Reply { id: u32, status: Status, data: Vec<u8> }
  /// Executes platform requests natively. On web the outbox is drained by the JS bridge instead,
  /// because ui.web wasm modules cannot import host functions.
  pub service nx.app.Platform { fn submit(move req: nx.app.Request) -> Option<nx.app.Reply>; }
  pub fn pump(mut s: State) needs { nx.app.Platform }      // drains outbox through the service into inbox

  // wire.blood (A6 record layout)
  pub fn encoded_len(reqs: [Request]) -> u64
  pub fn encode_requests(reqs: [Request], mut out: [u8])
  pub fn decode_listing(b: [u8]) -> Vec<(str, u64)> fails { nx.formats.Truncated }

  // state.blood
  @derive(Copy, Eq) pub enum Target { Native, Web }
  @derive(Copy, Eq) pub enum Mode { Plain, Supported }
  @derive(Copy, Eq) pub enum Slot { Absent, Loading, Ready, Failed }
  pub enum Phase { NoPack, Manifest, Overview, Ready, Error { message: str } }
  pub enum EngineState {
      None, Loading,
      Connected { kind: nx.formats.MatchKind, fields: Vec<str>, synthetic: bool },
      Failed { message: str }
  }
  pub struct State {
      target: Target, pack_url: str, phase: Phase,
      manifest: Option<nx.pack.Manifest>, overview: Option<nx.pack.Overview>,
      maps: Vec<Option<nx.pack.MapLayer>>, map_slots: Vec<Slot>,          // one per block: one (layer, group), see specs/pack-format.md
      details: Map<u32, nx.pack.DetailBlock>, detail_slots: Map<u32, Slot>,  // key: block first id
      vocab: Map<u32, nx.pack.VocabBlock>, index: Map<u32, nx.pack.TokenIndexBlock>,
      cam: nx.render.Camera, cam_goal: Option<nx.render.Camera>, view_w: u32, view_h: u32,
      mode: Mode, lens: u32, hover: Option<u32>, selected: Option<u32>, pointer: Option<(f32, f32)>,
      query: str, hits: Vec<u32>, search_tokens: Vec<u32>, search_wait: bool,
      engine: EngineState, recorded: Option<nx.engine.Recorded>, highlight: Vec<(u32, f32)>,
      outbox: Vec<Request>, inbox: Vec<Reply>, next_id: u32,
      cache: CacheIndex, rev: u64, log: Vec<str>
  }
  pub fn State.new(target: Target) -> State
  pub fn State.ready(s: State) -> bool                                     // phase is Ready
  pub fn State.detail_for(s: State, id: u32) -> Option<view nx.pack.DetailBlock>
  pub fn State.map_for(s: State, id: u32) -> Option<(view nx.pack.MapLayer, u32)>   // layer chunk and index within it
  pub fn State.token_text(s: State, local: u32) -> Option<str>             // from loaded vocab blocks; requests the block if missing

  // command.blood
  pub enum Command {
      OpenPack { url: str }, Resize { w: u32, h: u32 },
      SetCamera { cam: nx.render.Camera }, Orbit { dyaw: f32, dpitch: f32 }, Zoom { factor: f32 },
      FlyToLayer { layer: u32 }, FlyToNeuron { id: u32 }, Home,
      Hover { id: Option<u32> }, Select { id: Option<u32> }, PointerAt { x: f32, y: f32 },
      SetLens { lens: u32 }, SetMode { mode: Mode },
      Search { query: str }, ClearSearch,
      ConnectRecorded { url: str }, RunRecordedRead
  }
  pub enum Outcome { Done, Rejected { reason: str } }
  pub fn apply(mut s: State, move c: Command) -> Outcome

  // update.blood
  pub enum Msg { Cmd { c: Command }, Pump, Tick }
  pub struct Effects { pump_in_ms: Option<u64> = .None, tick_in_ms: Option<u64> = .None }
  pub fn update(mut s: State, move m: Msg) -> Effects

  // cache.blood (web only; LRU by last use, policy in Blood)
  pub struct CacheIndex { entries: Map<str, CacheEntry>, total: u64, cap: u64, clock: u64, loaded: bool }
  pub struct CacheEntry { size: u64, last_use: u64 }
  pub fn CacheIndex.touch(mut c: CacheIndex, key: str)
  pub fn CacheIndex.admit(mut c: CacheIndex, key: str, size: u64) -> Vec<str>   // keys to delete so total stays <= cap

  // geometry.blood: upstream explorer/static/map3d.js lines 9 and 73-79 at commit 7ec363d2
  pub const SHEET: f32 = 4.2
  pub const GAP: f32 = 1.9
  pub const SHEET_Y0: f32 = 0.7
  pub const MLP_DX: f32 = 0.18
  pub fn world(layer: u32, x: f32, y: f32) -> nx.render.Vec3       // (layer*GAP + MLP_DX, SHEET_Y0 + y*SHEET, (x - 0.5)*SHEET)
  pub fn sheet_center(layer: u32) -> nx.render.Vec3
  pub fn home_camera(layers: u32) -> nx.render.Camera              // target ((L-1)*GAP/2, SHEET_Y0 + SHEET/2 - 0.4, 0), direction (0.62, 0.4, 1)
  ```

Behaviour (normative):
- **Every action is a `Command`.** `apply` validates first and returns `Rejected` with a reason the UI can show (`"no pack open"`, `"neuron 300000 is outside this model (294912 neurons)"`, `"engine model differs from the pack: topology"`), and changes nothing on rejection. Any visible change increments `rev`.
- **Loading.** `OpenPack` resets the state and queues `Read` of `<url>/manifest.json` (whole). On the reply: `parse_manifest`; `TooNew` sets `Error { message: "this pack needs a newer app (min_reader N)" }`, any other manifest failure sets `Error { message: "pack manifest is damaged: <why>" }`; otherwise `phase = Overview`, `cam = home_camera`, queue the overview chunk. Chunk fetch: on web, first `CacheGet { key: sha256 }`; on `NotFound`, `Read { url: <url>/<segment path>, offset, length }`. Every chunk goes through `nx.pack.open_chunk`; a failure retries the fetch once (`CHUNK_RETRIES`, skipping the cache), then marks the slot `Failed`, appends to `log`, and keeps the rest of the map. On web a verified chunk is stored with `CachePut` and admitted to `CacheIndex`; evicted keys get `CacheDelete`. At start on web, `CacheList` loads the index.
- **Map tier scheduling.** After each camera change and each `Pump`, order blocks by distance from the camera target to `sheet_center(layer)`; keep at most `MAP_CONCURRENCY` map chunks loading; request the nearest `Absent` ones. All 32 layers of Qwen3.5-4B end up loaded once the camera has visited them, and the overview's LOD cells stand in until then.
- **Detail.** `Select { id }` requests the detail block for `id` (`Manifest.detail_key_for`) if absent, and the vocab blocks for that neuron's tokens.
- **Pump.** `update(.Pump)` applies every reply in `inbox` to its pending request (by `id`); `Effects.pump_in_ms = Some(PUMP_MS)` while any request is pending.
- **Camera motion.** `FlyToLayer`, `FlyToNeuron`, `Home` set `cam_goal`; `update(.Tick)` moves `cam` 20% of the way to the goal per tick and clears the goal when every field is within 1e-3; `tick_in_ms` is set while a goal exists. `SetCamera` (used by replay) sets `cam` directly and clears the goal.
- **Recorded engine.** `ConnectRecorded { url }` reads the recording, `Recorded.open`, sends `hello_request`, `decode_hello`, compares its descriptor with the pack's (`nx.formats.compare`) and sets `Connected { kind, fields, synthetic: true }` (the T3 fixtures are synthetic; a recording whose `hello` engine name is not `synthetic` sets `synthetic: false`). `RunRecordedRead` is rejected unless connected and not `Blocked`; it sends `read_topk_request(id, "mlp_act", 16, "The cat sat on the mat.")`, decodes the top-k, and sets `highlight` to each neuron's maximum value across positions (at most 112 entries), sorted by neuron id.
- **Pointer.** `PointerAt { x, y }` stores `pointer`; the host picks after rendering and applies `Hover`.
- **Hover with another lens.** The map tier carries only the default lens. When `lens` is not the default, `Hover { id }` and `Select { id }` request the neuron's detail block (and its vocab blocks) so the tooltip can show the chosen lens; until it arrives the tooltip shows the default lens, labelled as such.
- **Caps.** A manifest whose `descriptor.neuron_count` is above `NEURON_CAP` sets `Error { message: "this model has N neurons; the cap is 9000000" }` before any chunk is fetched.
- **Memory.** Detail blocks are kept in an LRU of `DETAIL_BLOCKS_IN_MEMORY`; vocab and token-index blocks stay once loaded (about 1.3 MB of vocabulary text for Qwen3.5-4B's 248,320 tokens at most).

- [ ] **Step 1: Write the failing tests**

`test_support.blood` (compiled only into tests: name it `*_tests.blood` if Blood requires that for test-only code, for example `support_tests.blood`):
```blood
namespace nx.app

/// Answers every queued request from files under `root`, as the native disk layer would.
/// `corrupt_key` flips one byte in the first fetch of that chunk key.
fn serve(mut s: State, root: str, corrupt_key: str) needs { std.sys.Fs } fails { std.sys.IoError } {
    let reqs = std.mem.take(mut s.outbox)
    for r in reqs {
        match r {
            .Read { id, url, offset, length } => {
                let path = url.replace(s.pack_url, root)
                let all = std.sys.Fs.read(path)?
                let data = if length == 0u64 { all } else { all.slice(offset, offset + length) }
                if corrupt_key.len() > 0u64 && is_chunk_of(s, id, corrupt_key) { data[0] = data[0] ^ 0xFFu8 }
                s.inbox.push(Reply { id, status: .Ok, data })
            }
            .CacheGet { id, .. } => s.inbox.push(Reply { id, status: .NotFound, data: [] })
            .CacheList { id } => s.inbox.push(Reply { id, status: .Ok, data: [] })
            .CachePut { id, .. } | .CacheDelete { id, .. } => s.inbox.push(Reply { id, status: .Ok, data: [] })
        }
    }
}

fn settle(mut s: State, root: str) needs { std.sys.Fs } fails { std.sys.IoError } {
    for _ in 0..50 {
        if s.outbox.is_empty() { return }
        serve(mut s, root, "")?
        let _ = update(mut s, .Pump)
    }
}
```
`is_chunk_of(s, id, key)` looks up the pending request's chunk key; expose a small test accessor in `loader.blood` for it.

`loader_tests.blood`:
```blood
namespace nx.app

test "open, overview, then map chunks near the camera" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        assert apply(mut s, .OpenPack { url: "pack://tiny" }) is .Done
        settle(mut s, "specs/fixtures/pack/tiny_zstd")?
        assert s.ready()
        assert s.overview.is_some()
        assert s.map_slots[0] == .Ready
        assert s.map_slots[1] == .Ready
    }
}

test "a corrupt chunk is retried once, then marked failed" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://tiny" })
        for _ in 0..50 {
            if s.outbox.is_empty() { break }
            serve(mut s, "specs/fixtures/pack/tiny_zstd", "L00")?
            let _ = update(mut s, .Pump)
        }
        assert s.map_slots[0] == .Ready          // the retry fetched clean bytes
    }
}

test "a chunk that stays corrupt fails without stopping the map" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://bad" })
        settle(mut s, "specs/fixtures/pack/bad/flipped_chunk")?
        assert s.ready()
        assert s.map_slots.contains(.Failed)
        assert s.log.len() > 0u64
    }
}

test "a newer pack is refused with a clear message" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://new" })
        settle(mut s, "specs/fixtures/pack/bad/min_reader_2")?
        assert s.phase is .Error { message } && message.contains("needs a newer app")
        assert s.overview.is_none()
    }
}

test "a truncated manifest is refused" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://cut" })
        settle(mut s, "specs/fixtures/pack/bad/truncated_manifest")?
        assert s.phase is .Error { message } && message.contains("damaged")
    }
}

test "selecting a neuron loads its detail block" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://tiny" })
        settle(mut s, "specs/fixtures/pack/tiny_none")?
        assert apply(mut s, .Select { id: .Some(9u32) }) is .Done
        settle(mut s, "specs/fixtures/pack/tiny_none")?
        assert s.detail_for(9u32).is_some()
    }
}

test "web target goes cache first and stores verified chunks" {
    provide { std.sys.Host } {
        let s = State.new(.Web)
        let _ = apply(mut s, .OpenPack { url: "https://x/pack" })
        assert s.outbox.iter().any { r => r is .CacheList { .. } }
        settle(mut s, "specs/fixtures/pack/tiny_zstd")?
        assert s.cache.entries.len() > 0u64
    }
}
```
If `iter().any` is not the 0.0.24 spelling, use a `for` loop with a flag. The `"pack://tiny"` prefix is replaced by the fixture root in `serve`.

`cache_tests.blood`: `admit` past the cap returns the least recently used keys until `total <= cap`; `touch` moves a key to most recent; a single entry larger than the cap is admitted alone and everything else is evicted; property test: after any sequence of `admit` and `touch` on random keys and sizes, `total` equals the sum of sizes and `total <= cap` unless one entry is larger than the cap.

`wire_tests.blood`: `encode_requests([Request.CachePut { id: 3, key: "k", data: [9, 8] }])` gives exactly the bytes `03 00 00 00 | 03 00 00 00 | 01 00 00 00 | 6b | 00 x8 | 00 x8 | 02 00 00 00 | 09 08` padded to a multiple of 4 (the record from A6's `round trip` test, so JS and Blood agree); `decode_listing` reads two entries and refuses a truncated one.

`command_tests.blood`: commands before `OpenPack` are rejected with `"no pack open"` (except `OpenPack`, `Resize`, `SetCamera`, `Orbit`, `Zoom`); `Select` of an id at or past `neuron_count` is rejected with the count in the message; `SetLens` of an unknown lens is rejected; `Orbit` changes `cam` and `rev`; a rejected command leaves `rev` unchanged; `FlyToLayer` then 200 `Tick`s reaches the goal and clears it.

`geometry_tests.blood`: `world(0, 0, 0) == (0.18, 0.7, -2.1)`; `world(31, 1, 1) == (31 * 1.9 + 0.18, 4.9, 2.1)` within 1e-5; for cell 9215 of a 96-grid (`x = 95/95`, `y = 95/95`) the position equals upstream's `neuronPos` formula evaluated by hand in the test.

`engine_tests.blood`: with the tiny pack open, `ConnectRecorded` on `specs/fixtures/engine/hello_exact.nxr` ends `Connected { kind: .Blocked, .. }` (the tiny pack's descriptor is not Qwen) and `RunRecordedRead` is rejected with a reason containing `"differs"`. With a pack whose manifest descriptor is the Qwen3.5-4B descriptor (build one in the test: `PackWriter` with an overview chunk only and `descriptors/qwen3.5-4b/bf16.json` as `descriptor_json`), `hello_exact.nxr` gives `Exact`, `hello_dtype.nxr` gives `Marked` with `["dtype"]`, and with `read_topk.nxr` `RunRecordedRead` fills `highlight` with at most 112 entries, all ids below 294,912.

Run: `scripts/sandbox/run.sh 'blood test pkg/app'`
Expected: FAIL.

- [ ] **Step 2: Implement**

Write the files to the behaviour above. Keep `apply` a `match` that calls one small function per command; keep request bookkeeping (`next_id`, `pending` purpose per id) in `loader.blood`. `pump` for the native host:
```blood
pub fn pump(mut s: State) needs { nx.app.Platform } {
    let reqs = std.mem.take(mut s.outbox)
    for r in reqs {
        if nx.app.Platform.submit(move r) is .Some(rep) { s.inbox.push(move rep) }
    }
}
```

Run: `scripts/sandbox/run.sh 'blood test pkg/app'`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add pkg/app
git commit -s -m "feat(app): command layer, platform requests, verified pack loading, cache policy, recorded engine link"
```

**Done check:** `blood test pkg/app` passes, including corrupt and newer-pack cases (Review focus 1 and 2, app side).

---

### Task B3: Search and token text

**Files:**
- Create: `pkg/search/package.blood` (`Package { name: "nx.search", caps: [], deps: [Dep { name: "nx.pack" }], test_deps: [Dep { name: "verify", source: .Blood }] }`)
- Create: `pkg/search/search.blood`, `pkg/search/token_text.blood`, `pkg/search/search_tests.blood`

**Interfaces:**
- Consumes: A3 (`VocabBlock`, `TokenIndexBlock`).
- Produces:
  ```blood
  pub const MAX_QUERY_BYTES: u64 = 256u64
  pub const MAX_TOKENS: u64 = 4096u64
  pub const MAX_HITS: u64 = 2000u64
  @derive(Copy, Eq) pub enum Tier { Exact, Prefix, Substring }
  @derive(Copy, Eq) pub struct TokenMatch { local: u32, tier: Tier }
  @derive(Copy, Eq) pub struct Hit { neuron: u32, tier: Tier, lens: u8, pole: u8, rank: u32 }
  pub fn match_tokens(vocab: [nx.pack.VocabBlock], query: str) -> Vec<TokenMatch>
  pub fn neuron_hits(index: [nx.pack.TokenIndexBlock], tokens: [TokenMatch]) -> Vec<Hit>
  pub fn index_blocks_needed(tokens: [TokenMatch], block: u32) -> Vec<u32>      // first ids of the index blocks to load
  pub fn escape_token(s: str) -> str
  ```

Rules:
- The query is cut to `MAX_QUERY_BYTES` at a character boundary (`floor_char_boundary`). `q` is the query with surrounding whitespace removed and ASCII letters lowered. If `q` is empty and the query is empty, there are no matches; if `q` is empty but the query is whitespace (for example `"\n"`), match tokens whose text equals the query exactly.
- A token's comparison text is its text with leading whitespace removed and ASCII letters lowered. Exact: equal to `q`. Prefix: starts with `q`. Substring: contains `q`. Each token gets its best tier. Results are ordered by tier, then by tokenizer id, cut at `MAX_TOKENS`.
- `neuron_hits` reads each matched token's postings, keeps per neuron the best `(tier, rank)` (rank = the posting's position order, lower is better), sorts by tier, then rank, then neuron id, cut at `MAX_HITS`. Work is bounded by `MAX_TOKENS` postings lists.
- `escape_token`: leading and trailing spaces become `␣`, `\n` becomes `\n` written as two characters, `\t` likewise, other characters below 0x20 and 0x7F become `\xNN`; everything else, including emoji and combining marks, is unchanged. The result is shown inside quotes by the view.

- [ ] **Step 1: Write the failing tests**

`search_tests.blood` builds `VocabBlock` and `TokenIndexBlock` values directly (no files) with texts `["the", " the", " The", "theme", " other", " cat", "\n", "a+b", "日本", "e\u0301"]` and postings that put neuron 5 on `" cat"` at rank 0 and neuron 2 on `"theme"`:
```blood
namespace nx.search

test "tiers: exact before prefix before substring" {
    let v = sample_vocab()
    let m = match_tokens([v], "the")
    assert m[0].tier == .Exact
    assert m.iter().any { t => t.tier == .Prefix }      // "theme"
    assert m.iter().any { t => t.tier == .Substring }   // " other"
}

test "leading space and case are ignored" {
    let m = match_tokens([sample_vocab()], " The ")
    assert m.len() >= 3u64
}

test "odd queries never trap and stay bounded" (seed: u64, mut t: std.Tape) {
    let v = sample_vocab()
    let q = std.text.from_utf8(random_bytes(mut t, 12000u64)) ?? ""
    let m = match_tokens([v], q)
    assert m.len() <= MAX_TOKENS
}

test "empty and whitespace queries" {
    assert match_tokens([sample_vocab()], "").is_empty()
    let nl = match_tokens([sample_vocab()], "\n")
    assert nl.len() == 1u64
}

test "regex metacharacters are literal" {
    let m = match_tokens([sample_vocab()], "a+b")
    assert m.len() == 1u64 && m[0].tier == .Exact
}

test "hits are ranked and deduplicated" {
    let hits = neuron_hits([sample_index()], match_tokens([sample_vocab()], "cat"))
    assert hits[0].neuron == 5u32
}

test "escape shows spaces and control characters" {
    assert escape_token(" cat") == "␣cat"
    assert escape_token("\n") == "\\n"
    assert escape_token("a\u0007") == "a\\x07"
    assert escape_token("日本") == "日本"
}
```
`random_bytes` draws bytes from the tape, mixing ASCII, multi-byte UTF-8 sequences and invalid bytes; the test falls back to an empty query only when the bytes are not UTF-8.

Run: `scripts/sandbox/run.sh 'blood test pkg/search'`
Expected: FAIL.

- [ ] **Step 2: Implement to the rules above.** Run the tests to PASS.

- [ ] **Step 3: Commit**

```bash
git add pkg/search
git commit -s -m "feat(search): tiered token search over the pack index, escaped token text"
```

**Done check:** `blood test pkg/search` passes (Review focus 3).

---

### Task B5: Real canonical dataset run

**Files:**
- Modify: `docs/results/B5.md` (run log)

**Interfaces:**
- Consumes: A1 importer, T4 validator, sources in `/data/src` (A1 Step 1).
- Produces: `/data/datasets/qwen3.5-4b/bf16/` on the sandbox volume, valid, with the parquet mirror.

- [ ] **Step 1: Run the importer on the real sources**

Run: `scripts/sandbox/run.sh 'cd tools/py && /usr/bin/time -v uv run python -m nx_tools.importer.build --src /data/src --descriptor ../../descriptors/qwen3.5-4b/bf16.json --out /data/datasets/qwen3.5-4b/bf16 --link-window 4 2>&1 | tail -40'`
Expected: exit 0; the catalog assertions (589,824 rows, 41,963 supported) pass; peak memory under 6 GB (`Maximum resident set size`). If memory is higher, the importer is holding more than one layer at a time; fix that before going on.

- [ ] **Step 2: Validate**

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run python -m nx_tools.validate_dataset /data/datasets/qwen3.5-4b/bf16 && du -sh /data/datasets/qwen3.5-4b/bf16/{tables,arrays,mirror}'`
Expected: no errors. Record sizes, row counts per table, number of links kept after the window filter, and wall time in `docs/results/B5.md`. The detail tier holds two 14-byte rows per link. If it comes out larger than the owner wants to host, C3 packs only the top N incoming rows per neuron and records N in the manifest's `params` (a spec change); keep both directions.

- [ ] **Step 3: Commit the run log**

```bash
git add docs/results/B5.md
git commit -s -m "data: Qwen3.5-4B canonical dataset built and validated (run log)"
```

**Done check:** the dataset validates; the run log has sizes and counts. Publishing it to Hugging Face waits for the owner (result file question).

---

### Task C1: Scene, registry and views

**Files:**
- Create: `pkg/app/scene.blood`, `pkg/app/scene_tests.blood`, `pkg/app/registry.blood`, `pkg/app/registry_tests.blood`
- Create: `pkg/view/package.blood` (`Package { name: "nx.view", deps: [Dep { name: "ui", source: .Blood }, Dep { name: "nx.app" }, Dep { name: "nx.search" }, Dep { name: "nx.render" }, Dep { name: "nx.pack" }] }`)
- Create: `pkg/view/view.blood`, `pkg/view/topbar.blood`, `pkg/view/panel.blood`, `pkg/view/tooltip.blood`, `pkg/view/hud.blood`, `pkg/view/style.blood`, `pkg/view/view_tests.blood`
- Create: `specs/fixtures/registry/one.json`

**Interfaces:**
- Consumes: B2 (`State`, `Command`, `Msg`, `apply`, `geometry.world`), B3 (`match_tokens`, `neuron_hits`, `escape_token`), A4 (`Points`, `Line`, `Rgb`, `Frame`, `pick`).
- Produces:
  ```blood
  // scene.blood
  pub struct Scene { pts: nx.render.Points = Points {}, lines: Vec<nx.render.Line> = [], ids: Vec<u32> = [], built_rev: u64 = u64.MAX }
  pub fn build_scene(mut sc: Scene, s: State, budget: u64)            // no-op when s.rev == sc.built_rev; reuses capacity
  pub fn Scene.neuron_at(sc: Scene, point_index: u32) -> Option<u32>  // .None for LOD cells
  pub fn hover_at(mut s: State, sc: Scene, f: nx.render.Frame, x: f32, y: f32)   // pick within 8 px, then apply .Hover

  // registry.blood
  pub struct RegistryEntry { name: str, variant: str, descriptor_hash: str, neurons: u32, pack: str }   // pack: URL relative to the registry
  pub fn parse_registry(b: [u8]) -> Vec<RegistryEntry> fails { nx.pack.PackError }
  ```
  `nx.view`:
  ```blood
  pub enum MapSlot { Image { id: ui.ImageId }, Surface }         // native shows a replace_image image; web reserves View.surface slot 1
  pub enum ViewMsg { Cmd { c: nx.app.Command }, Pointer { x: f32, y: f32 }, DragStart { x: f32, y: f32 }, Drag { x: f32, y: f32 }, Wheel { dy: f32 }, Click, PickModel { i: u32 } }
  pub struct UiState { registry: Vec<nx.app.RegistryEntry> = [], query_draft: str = "", hud: bool = false, fps: f32 = 0.0, drag_last: Option<(f32, f32)> = .None }
  pub fn draw(s: nx.app.State, u: UiState, map: MapSlot, mut v: ui.View<ViewMsg>)
  pub fn to_commands(s: nx.app.State, u: UiState, m: ViewMsg) -> Vec<nx.app.Command>   // the only place UI input becomes commands
  pub fn track(mut u: UiState, m: ViewMsg)   // every host calls it after to_commands; sets drag_last on DragStart and Drag
  pub fn zoom_step(zoom_in: bool) -> nx.app.Command   // one notch, for the +/- keys and buttons
  ```

Scene rules:
- One point per neuron of every `Ready` map layer at `world(layer, x / xy_scale, y / xy_scale)`; for blocks without a loaded map layer, one point per overview LOD cell at its centre, size class 2, brightness `lod_b`.
- Colour: `Plain` mode maps `bright` through a 256-entry ramp (deep blue to warm white, fixed in `style.blood`); `Supported` mode draws neurons with flag bit 0 or 1 in the ramp and others at a quarter of their brightness. Neurons in `highlight` (recorded engine read) draw in amber at size class 2, scaled by value. Hovered and selected neurons draw white, size class 2. Search hits draw in green, size class 1.
- Points over `budget` are thinned by a fixed per-neuron hash (`id * 2654435761 mod 2^32` below `budget / total * 2^32`, in an `@overflow(wrap)` function) so the same neurons stay visible frame to frame; selected, hovered, hit and highlighted neurons are always kept.
- Lines: the selected neuron's links, from the detail block when loaded (all rows, both directions, no merge with `lnk`), else from the map tier `lnk`; colour by sign (positive teal, negative rose), intensity by absolute weight.
- `ids[i]` is the neuron of point `i`, or `u32.MAX` for LOD cells.

View layout (all drawn with `ui.View` from `pkg/ui` at v0.0.24; look up container, text, button and text-field names with `blood map --sig 'ui.View.*'` and the `tools/ui-preview` sources before writing, and record them in `docs/results/C1.md`):
- Top bar: model picker (registry entries, `PickModel`), search field (`query_draft`; Enter sends `Search`), lens picker (manifest `lenses`), mode toggle (Plain, Supported), engine status (none, connecting, connected exact, connected with a mismatch mark listing the fields, blocked, failed; plus "recorded" when `synthetic`).
- Centre: `MapSlot` filling the remaining space, with `on_input` and `on_drag` on the same node. `on_input` sends `Pointer` for a move and `Wheel` for a wheel event, and returns `.Pass` for `Down` and `Up`: a consumed `Down` captures the pointer and no drag starts, and with `on_drag` attached `on_input` never sees `Down` or `Up`. `on_drag` owns the press: `Start` sends `DragStart`, `Move` sends `Drag`, and an `End` with `|dx|` and `|dy|` (measured from the press) at or below `nx.app.CLICK_SLOP` sends `Click`.
- Tooltip near the pointer while hovering: neuron label (`Descriptor.label`), both poles' top tokens for the current lens, each through `escape_token` and in quotes, with a "default lens" note when it falls back.
- Right panel when a neuron is selected: label; per pole and per lens, ranked tokens with scores; stats with their names (`confidence_flag` shown as its enum string; no more digits than f32 holds); links from the detail block only, grouped by `link_dir` with the other neuron's label and weight, each a button sending `FlyToNeuron` then `Select`; a "loading" row while the detail block is pending; a "failed to load" row if it failed.
- Search results list under the bar: up to 50 hits with label, tier and matched token; a hit sends `FlyToNeuron` and `Select`.
- HUD (toggle): frame time, points drawn, map chunks loaded of total, cache bytes, last `log` line.
- Error phase: a centred message with the error text and the pack URL.
- Fonts: use the font `ui` bundles at v0.0.24 if it is not Inter, Geist or Source Serif; otherwise self-host a less common open face and record which in `docs/results/C1.md`.

`to_commands` maps: `Drag` to `Orbit { dyaw: dx * 0.005, dpitch: dy * 0.005 }`, where `dx` and `dy` are the step from `u.drag_last` (the `ui.DragEvent` offsets are cumulative); `Wheel` to `Zoom { factor: exp(dy * nx.app.ZOOM_PER_POINT) }`; `Pointer` to `PointerAt`; `Click` to `Select { id: s.hover }`; `PickModel { i }` to `OpenPack` with the entry's pack URL resolved against the registry URL.

Input rules from the owner's laptop run on Blood 0.0.24 (2026-12-26):
- Drag works through `on_drag`.
- Wheel events arrive with `dx` 0 and `dy` in multiples of 36, one notch being 36. The wheel is the main zoom.
- Sign: `pkg/ui` defines `+dy` as scrolling down (the `Wheel` event's doc comment in `pkg/ui/step.blood`), and `Zoom.factor` multiplies the camera distance, so negative `dy` (wheel rolled up) zooms in. The owner's log has both signs and does not record which way the wheel turned.
- `ZOOM_PER_POINT` is 0.003, so one notch changes the distance by about 11% and the whole `[0.5, 500]` range takes about 64 notches. At 0.001 a notch is 3.7% and the range takes about 192.
- `+` and `-` keys and two buttons in the top bar also zoom, each sending `zoom_step`, the command for one notch (`+` zooms in). `+` and `-` typed into the search field do not zoom.
- No held-key state: stock `pkg/ui` never emits KeyUp on Linux (upstream #3340). Each KeyDown, auto-repeat included, sends one `Orbit` or `Zoom` step. Check that a modifier does not stick after a shortcut in the search field.

`specs/registry.md` (new): the `nx.registry` version 1 format that `parse_registry` reads. It is a public contract from M4.

- [x] **Step 0: Re-run the input spike before writing the views** (done 2026-12-26)

The owner ran the command in `docs/results/U1.md`; the logs are saved in `docs/results/U1-input-logs.md`. Copy their summary lines into `docs/results/C1.md`. `on_drag` reported moves and wheel events arrived, so the rules above apply.

- [ ] **Step 1: Write the failing tests**

`scene_tests.blood` (uses the B2 `settle` helper and the tiny pack):
```blood
namespace nx.app

test "scene has one point per loaded neuron" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://tiny" })
        settle(mut s, "specs/fixtures/pack/tiny_zstd")?
        let sc = Scene {}
        build_scene(mut sc, s, POINT_BUDGET_NATIVE)
        assert sc.pts.pos.len() == 16u64
        assert sc.neuron_at(3u32) == .Some(3u32)
    }
}

test "rebuild is skipped when nothing changed" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://tiny" })
        settle(mut s, "specs/fixtures/pack/tiny_zstd")?
        let sc = Scene {}
        build_scene(mut sc, s, POINT_BUDGET_NATIVE)
        let before = std.perf.heap_allocs()
        build_scene(mut sc, s, POINT_BUDGET_NATIVE)
        assert std.perf.heap_allocs() == before
    }
}

test "budget thins points but keeps the selection" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://tiny" })
        settle(mut s, "specs/fixtures/pack/tiny_zstd")?
        let _ = apply(mut s, .Select { id: .Some(13u32) })
        settle(mut s, "specs/fixtures/pack/tiny_zstd")?
        let sc = Scene {}
        build_scene(mut sc, s, 4u64)
        assert sc.pts.pos.len() <= 6u64
        assert sc.ids.contains(13u32)
    }
}

test "selected neuron links become lines" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://tiny" })
        settle(mut s, "specs/fixtures/pack/tiny_zstd")?
        let _ = apply(mut s, .Select { id: .Some(0u32) })
        settle(mut s, "specs/fixtures/pack/tiny_zstd")?
        let sc = Scene {}
        build_scene(mut sc, s, POINT_BUDGET_NATIVE)
        assert sc.lines.len() > 0u64          // make_tiny_dataset gives neuron 0 links to layer 1
    }
}

test "hover picks the neuron under the pointer" {
    provide { std.sys.Host } {
        let s = State.new(.Native)
        let _ = apply(mut s, .OpenPack { url: "pack://tiny" })
        settle(mut s, "specs/fixtures/pack/tiny_zstd")?
        let _ = apply(mut s, .Resize { w: 320u32, h: 180u32 })
        let sc = Scene {}
        build_scene(mut sc, s, POINT_BUDGET_NATIVE)
        let f = nx.render.Frame.new()
        let _ = f.resize(320u32, 180u32)
        nx.render.render(mut f, s.cam, sc.pts, sc.lines)
        let .Some((x, y, _)) = f.screen_of(5u32) else { fail_msg("point 5 off screen") }
        hover_at(mut s, sc, f, x, y)
        assert s.hover == .Some(sc.neuron_at(5u32) ?? 99u32)
    }
}
```
`registry_tests.blood`: `specs/fixtures/registry/one.json` (`{"format": "nx.registry", "version": 1, "models": [{"name": "Qwen3.5-4B", "variant": "bf16", "descriptor_hash": "<64 hex>", "neurons": 294912, "pack": "qwen3.5-4b/bf16/"}]}`) parses to one entry; an unknown `format`, a `version` above 1 and a missing member each fail.

These tests link `ui`'s C sources, which compile with the image's plain clang and its wgpu-native headers, so `blood test` in `scripts/check.sh` covers them and no extra gate line is needed.

`view_tests.blood` (headless, no window):
```blood
namespace nx.view

test "drag orbits and wheel zooms" {
    let s = nx.app.State.new(.Native)
    let u = UiState {}
    track(mut u, .DragStart { x: 100.0, y: 100.0 })
    assert to_commands(s, u, .Drag { x: 110.0, y: 100.0 })[0] is .Orbit { .. }
    let zoom = to_commands(s, u, .Wheel { dy: -36.0 })[0]
    assert zoom is .Zoom { factor } && factor < 1.0              // wheel up zooms in
}

test "the + key and button zoom in, - zooms out" {
    assert zoom_step(true) is .Zoom { factor: near } && near < 1.0
    assert zoom_step(false) is .Zoom { factor: far } && far > 1.0
}

test "a second drag step orbits by the step, not by the total" {
    let s = nx.app.State.new(.Native)
    let u = UiState {}
    track(mut u, .DragStart { x: 100.0, y: 100.0 })
    track(mut u, .Drag { x: 110.0, y: 100.0 })
    assert to_commands(s, u, .Drag { x: 112.0, y: 100.0 })[0] is .Orbit { dyaw: 0.01, .. }
}

test "click selects the hovered neuron" {
    let s = nx.app.State.new(.Native)
    s.hover = .Some(42u32)
    let c = to_commands(s, UiState {}, .Click)
    assert c[0] is .Select { id: .Some(42u32) }
}

test "draw does not trap in any phase" {
    let s = nx.app.State.new(.Native)
    let tree = ui.View.headless_tree<ViewMsg>(800.0, 600.0) { mut v => draw(s, UiState {}, .Surface, mut v) }
    assert tree.node_count() > 0u64
}
```
`ui.View.headless_tree` stands for whatever `pkg/ui` at v0.0.24 offers to build a view tree in a test (look for the helper `pkg/ui`'s own `*_tests.blood` files use, for example in `pkg/ui/view_tests.blood`); use that helper with the same three assertions, and add the same check for the `Error` phase and for a selected neuron whose detail block is missing.

Run: `scripts/sandbox/run.sh 'blood test pkg/app pkg/view'`
Expected: FAIL.

- [ ] **Step 2: Implement** to the rules above. `style.blood` holds the colour ramp and the five accent colours as constants with their RGB values; nothing else in the code names a colour.

Run: `scripts/sandbox/run.sh 'blood test pkg/app pkg/view'`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add pkg/app/scene.blood pkg/app/scene_tests.blood pkg/app/registry.blood pkg/app/registry_tests.blood pkg/view specs/fixtures/registry specs/registry.md
git commit -s -m "feat(view): scene builder, registry, and the shared Blood UI"
```

**Done check:** `blood test pkg/app pkg/view` passes; `docs/results/C1.md` lists the `ui` names used and the font.

---

### Task C2: Command JSON and take replay

**Files:**
- Create: `pkg/app/command_json.blood`, `pkg/app/replay.blood`, `pkg/app/replay_tests.blood`
- Create: `specs/take-format.md`, `replay/tiny_orbit.json`, `replay/flythrough.json`

**Interfaces:**
- Consumes: B2 (`Command`, `apply`, `update`, `Msg`, `State`).
- Produces:
  ```blood
  pub fn command_to_json(c: Command) -> std.json.Value
  pub fn command_from_json(v: std.json.Value) -> Command fails { CommandJsonError }
  @derive(Show) pub struct CommandJsonError { path: str, why: str }
  pub struct Take { pack: str, w: u32, h: u32, fps: u32, frames: u32, steps: Vec<(u32, Command)> }   // steps sorted by frame
  pub fn parse_take(b: [u8]) -> Take fails { CommandJsonError }
  /// Advances one fixed step: applies the commands for `frame`, settles I/O with `serve`, then one Tick.
  pub fn step_take(mut s: State, t: Take, frame: u32, mut cursor: u64, serve: |mut State| -> ()) -> Vec<Outcome>
  ```

Take format (`specs/take-format.md`, version 1): `{"format": "nx.take", "version": 1, "pack": "<url or path>", "size": [w, h], "fps": 30, "frames": N, "steps": [{"frame": 0, "cmd": {"OpenPack": {"url": "..."}}}, ...]}`. A command is a one-member object, the variant name to its fields, field names as in `Command`; `Option` fields are `null` or the value; `Mode` is `"Plain"` or `"Supported"`. Frames run at a fixed step: real time never enters a take. Before each frame's `Tick`, all pending I/O is settled by the host-supplied `serve`, so frames do not depend on load timing. The command JSON is the same one the agent panel uses later (spec section 10).

- [ ] **Step 1: Write the failing tests**

`replay_tests.blood`:
```blood
namespace nx.app

test "every command survives a JSON round trip" (seed: u64, mut t: std.Tape) {
    let c = random_command(mut t)
    let back = command_from_json(command_to_json(c))?
    assert command_to_json(back) == command_to_json(c)
}

test "unknown command names and bad fields are refused with a path" {
    let r = try command_from_json(std.json.Value.parse("{\"Teleport\":{}}")?)
    assert r.is_err()
    let r2 = try command_from_json(std.json.Value.parse("{\"Zoom\":{\"factor\":\"big\"}}")?)
    assert r2 is .Err(e) && e.path == "Zoom.factor"
}

test "replaying a take twice gives the same camera and state at every frame" {
    provide { std.sys.Host } {
        let take = parse_take(std.sys.Fs.read("replay/tiny_orbit.json")?)?
        let a = run_cameras(take)?
        let b = run_cameras(take)?
        assert a == b
        assert a.len() == take.frames.to_u64()
    }
}
```
`random_command` draws a variant and its fields from the tape. `run_cameras` (in the test file) runs `State.new(.Native)` through every frame with `step_take`, `serve` answering from `specs/fixtures/pack/tiny_zstd` as in B2's test helper, and collects `(frame, cam, rev, hover, selected)` per frame.

`replay/tiny_orbit.json`: 90 frames against `pack://tiny`: frame 0 `OpenPack`, frame 1 `Resize` 320 x 180, frames 10 to 60 `Orbit` 0.02 each frame, frame 40 `Select` 9, frame 70 `FlyToLayer` 1. `replay/flythrough.json`: 600 frames at 1280 x 720 against the real pack (path filled by C3): open, `Home`, `FlyToLayer` 0, 8, 16, 24, 31 every 90 frames with `Orbit` in between, `SetMode Supported` at 300, `Search " the"` at 360, `Select` of a fixed supported neuron id (pick one from the B5 dataset: the first neuron of layer 16 with `supported_BH` on pole 0; write its id into the file), `FlyToNeuron` to it.

Run: `scripts/sandbox/run.sh 'blood test pkg/app'`
Expected: FAIL.

- [ ] **Step 2: Implement** `command_json.blood` (one `match` arm per variant each way; the error path is `Variant.field`) and `replay.blood`. Run the tests to PASS.

- [ ] **Step 3: Commit**

```bash
git add pkg/app/command_json.blood pkg/app/replay.blood pkg/app/replay_tests.blood specs/take-format.md replay
git commit -s -m "feat(app): command JSON and fixed-step take replay"
```

**Done check:** `blood test pkg/app` passes; the take spec is written.

---

### Task C3: Real pack build, registry and notices

**Files:**
- Create: `NOTICE`, `docs/results/C3.md`, `registry/registry.json`
- Modify: `specs/pack-format.md`, `tools/py/nx_tools/pack_ref.py` if it needs it, and the packer: an optional manifest member `dataset` (`{"repo": str, "revision": str}`) naming the dataset revision the pack was built from. It is additive, so `min_reader` stays 1
- Consumes `specs/registry.md` (written in C1)

**Interfaces:**
- Consumes: B1 packer, B5 dataset on the volume.
- Produces: `/data/packs/qwen3.5-4b/bf16/` (manifest and segments), validated; `registry/registry.json` with one entry whose `pack` is `qwen3.5-4b/bf16/`; `/data/packs/registry.json` (same file) so the web host can serve `/data/packs` as its root.

- [ ] **Step 1: Build the pack**

Run: `scripts/sandbox/run.sh 'blood build nx.packer.main -o out/nx-packer && /usr/bin/time -v out/nx-packer /data/datasets/qwen3.5-4b/bf16 /data/packs/qwen3.5-4b/bf16 --codec zstd 2>&1 | tail -40'`
Expected: exit 0, a size table. Overview tier a few MB at most (spec 4.4); each detail chunk 64 to 256 KB raw; peak memory under 6 GB.

- [ ] **Step 2: Validate with the non-Blood reader and check determinism**

Run: `scripts/sandbox/run.sh 'cd tools/py && uv run python -m nx_tools.validate_pack /data/packs/qwen3.5-4b/bf16 && cd /work/repo && out/nx-packer /data/datasets/qwen3.5-4b/bf16 /work/pack2 --codec zstd >/dev/null && cmp /data/packs/qwen3.5-4b/bf16/manifest.json /work/pack2/manifest.json && rm -r /work/pack2'`
Expected: no validator errors; `cmp` silent.

- [ ] **Step 3: Registry and notices**

Write `registry/registry.json` with the real descriptor hash, copy it to `/data/packs/registry.json`. Write `NOTICE`: the catalog (`bubskee/qwen3.5-4b-neuron-catalog`, revision from `scripts/data/SOURCES`, Apache-2.0, its NOTICE text), upstream neuron-explorer caches (commit `7ec363d2d9686802a1b4aa7c6d8a2627b1759159`, MIT, its copyright line from `LICENSE`), Qwen3.5-4B tokenizer vocabulary (model licence from the model card at the pinned revision). The pack manifest's `notices` carry the same lines (B1 copies them from the dataset manifest; check they match). Record tier sizes, chunk counts, segment count, wall time and memory in `docs/results/C3.md`.

- [ ] **Step 4: Commit**

```bash
git add NOTICE registry specs/pack-format.md apps/packer docs/results/C3.md replay/flythrough.json
git commit -s -m "data: Qwen3.5-4B app pack built and validated, registry and notices"
```

**Done check:** the real pack validates and rebuilds byte-identically; `NOTICE` names every source and licence. Publishing the pack to a CDN waits for the owner (result file question).

---

### Task D1: Native host

**Files:**
- Create: `apps/native/main.blood`, `apps/native/platform_native.blood`, `apps/native/args.blood`, `apps/native/take_render.blood`, `apps/native/native_tests.blood`
- Modify, only if `std` has an HTTP client (see "Remote packs on native" below): `pkg/app/loader.blood`, `pkg/app/loader_tests.blood`
- Modify: `apps/native/package.blood` (entry `nx.native.main`; deps add `nx.app`, `nx.view`, `nx.render`, `nx.search`; `caps: [.Fs, .Time]` as `blood check` requires); keep `spike.blood` for comparison until E1, then delete it in E1

**Interfaces:**
- Consumes: C1 (`draw`, `to_commands`, `Scene`, `build_scene`, `hover_at`), C2 (`parse_take`, `step_take`), B2 (`Platform`, `pump`, `update`, `Effects`), T7 spike (Runner loop, `replace_image`, `read_pixels`).
- Produces: `nx-native [--pack DIR | --registry FILE] [--size WxH] [--hud] [--bench FRAMES] [--take FILE --out DIR [--frame-hashes FILE]]`.
  - Interactive: opens the window, loads the pack, runs the UI.
  - `--bench N`: runs `replay/flythrough.json`'s camera path for N frames with all layers loaded first, prints p50, p95 and max for scene build, splat, upload, UI draw, present and whole frame, each timed as its own phase, and the point count. The loop's idle wait is 0 while a frame is pending, so waiting is not counted as cost.
  - `--take FILE --out DIR`: headless; for each frame, settles I/O, renders the map with `nx.render` at the take size, and writes `DIR/f%05d.rgba` (raw RGBA8). With `--frame-hashes FILE`, writes one `frame sha256` line per frame instead of the images. `--frame-hashes` always hashes the CPU map frame, never `read_pixels` (composited readback is exact at 720p only). The `.rgba` images may be composited (UI included) through `read_pixels`, for video; the result file says which.

Native platform layer (`platform_native.blood`):
```blood
namespace nx.native

/// Serves pack reads from a local directory; the pack URL is that directory's path.
pub layer DiskPlatform: nx.app.Platform {
    fn submit(move req: nx.app.Request) -> Option<nx.app.Reply> {
        match req {
            .Read { id, url, offset, length } => .Some(read_range(id, url, offset, length))
            _ => .None
        }
    }
}
```
`read_range` opens the file, checks `offset + length` against its size (status `Failed` if past the end, `NotFound` if missing), reads with `std.sys.Fs.read_exact_at` when `length > 0`, the whole file otherwise. Adapt the layer syntax to how `pkg/ui/app` or `std` define layers at v0.0.24 (the service and layer forms were read in `std` on 2026-12-26).

Remote packs on native: check whether `std` at v0.0.24 has an HTTP client (`blood map --sig 'std.net.http.*'`, `blood map --sig 'std.*fetch*'`).
- If it has one: `Read` with an `http(s)://` URL uses it with a `Range` header and the same status and length rules as A6's bridge; verified chunks are written to `~/.cache/nx/<sha256>` and the native target sends `CacheGet` / `CachePut` / `CacheDelete` / `CacheList` against that directory, using the same `CacheIndex` policy (set `State.target` handling in B2 so cache requests go out when the pack URL is remote, on either target).
- If it has none: native opens local packs; `docs/results/D1.md` records the gap with the API searched, and the owner question "fetch packs natively with a small Blood HTTP client over `std.net` TCP and TLS, or download packs with a CLI step" goes in the result file.

Loop (`main.blood`), from the T7 spike: open the runner and window; each turn `r.next(mut st, shell, draw_fn, update_fn)` inside `provide { DiskPlatform }`; `update_fn` turns `ViewMsg` into commands with `to_commands`, calls `nx.view.track`, applies them, runs `nx.app.update` for `Pump` and `Tick` messages, and schedules the next `Pump` and `Tick` with `cmds.after` from `Effects`. After each turn: if `state.rev` changed or the window size changed, `Resize` the state, `build_scene` with `POINT_BUDGET_NATIVE`, `render`, `replace_image`, `invalidate`; then, if the pointer moved, `hover_at`. The frame's size is the map slot's size in physical pixels, clamped by `Frame.resize` to 1280 x 720; a larger slot shows the upscaled image. Pointer coordinates are mapped from slot to frame pixels before `hover_at`.

- [ ] **Step 0: Check that `v.image` scales**

Draw a 960 x 540 image in a 1280 x 720 slot and record in `docs/results/D1.md` whether it scales and with which filter. If it does not scale, a window larger than the render size is not usable: the fallback for the clamp and for the budget's lower resolution is a smaller window, and the result file says so.

Frame budget: the whole frame at 16.6 ms, which leaves about 12 ms for scene build and splat after upload (1.6 ms p95) and the UI (unmeasured). Over budget: parallel bands first (E1 Step 1), then render at 960 x 540. 1080p stays clamped until the owner runs a binary again with its output captured to a file.

- [ ] **Step 1: Write the failing tests**

`native_tests.blood`:
```blood
namespace nx.native

test "disk platform reads ranges and refuses past the end" {
    provide { std.sys.Host, DiskPlatform } {
        let seg = "specs/fixtures/pack/tiny_none/seg/0000.bin"
        let size = std.sys.Fs.read(seg)?.len()
        let ok = nx.app.Platform.submit(.Read { id: 1u32, url: seg, offset: 8u64, length: 8u64 }) ?? fail_msg("no reply")
        assert ok.status == .Ok && ok.data.len() == 8u64
        let past = nx.app.Platform.submit(.Read { id: 2u32, url: seg, offset: size, length: 8u64 }) ?? fail_msg("no reply")
        assert past.status == .Failed
        let missing = nx.app.Platform.submit(.Read { id: 3u32, url: "specs/fixtures/pack/none.bin", offset: 0u64, length: 0u64 }) ?? fail_msg("no reply")
        assert missing.status == .NotFound
    }
}

test "argument parsing" {
    let a = parse_args(["--pack", "/p", "--size", "640x360", "--hud"])?
    assert a.pack == .Some("/p") && a.w == 640u32 && a.h == 360u32 && a.hud
    let bad = try parse_args(["--size", "0x-3"])
    assert bad.is_err()
    let huge = parse_args(["--size", "7680x4320"])?
    assert huge.w == 7680u32                                // the window may be large; Frame.resize clamps the render size
}

test "tiny take renders the same frames twice" {
    provide { std.sys.Host } {
        let a = take_hashes("replay/tiny_orbit.json", "specs/fixtures/pack/tiny_zstd")?
        let b = take_hashes("replay/tiny_orbit.json", "specs/fixtures/pack/tiny_zstd")?
        assert a == b
        assert a.len() == 90u64
    }
}
```
(The pack path in `tiny_orbit.json` is `pack://tiny`; `take_hashes` maps it to the given directory.)

Run: `scripts/sandbox/run.sh 'blood test apps/native'`
Expected: FAIL.

- [ ] **Step 2: Implement** `args.blood`, `platform_native.blood`, `take_render.blood` (`take_hashes(take, root) -> Vec<str>` and the `--take` writer), and `main.blood`. Run the tests to PASS.

- [ ] **Step 3: Run against the real pack in the sandbox**

Run: `scripts/sandbox/run.sh 'sh scripts/native-build.sh nx.native.main out/native/nx-native && cd out/native && ./nx-native --pack /data/packs/qwen3.5-4b/bf16 --bench 300 --size 1280x720 && ./nx-native --pack /data/packs/qwen3.5-4b/bf16 --take /work/repo/replay/flythrough.json --frame-hashes /work/fh1.txt && ./nx-native --pack /data/packs/qwen3.5-4b/bf16 --take /work/repo/replay/flythrough.json --frame-hashes /work/fh2.txt && cmp /work/fh1.txt /work/fh2.txt && wc -l /work/fh1.txt'`
Expected: bench prints its table with 294,912 points once all layers are loaded; the two hash files are identical with 600 lines. Record the bench numbers (lavapipe, CPU of the sandbox) in `docs/results/D1.md`.

- [ ] **Step 4: Package for the owner's laptop**

Build `out/native/nx-native.tgz` (binary and a `README.txt` with the two commands below; the laptop needs the AUR `wgpu-native` 29.0.1.1) and copy it to `/home/novusedge/Projects/blood-neurons/out/native/` as in T7 Step 5. The pack goes alongside as `out/native/pack-qwen3.5-4b-bf16.tgz` only if it is under 1 GB (laptop download rule); otherwise the owner question about pack hosting covers it. Commands for the owner: `./nx-native --pack ./qwen3.5-4b/bf16 --hud` and `./nx-native --pack ./qwen3.5-4b/bf16 --bench 300 --size 1280x720`. Do not run them on the laptop yourself.

- [ ] **Step 5: Commit**

```bash
git add apps/native docs/results/D1.md
git commit -s -m "feat(native): native host with disk platform, bench and headless take rendering"
```

**Done check:** tests pass; the sandbox bench and the double take run succeed; the laptop bundle and commands are ready for the owner.

---

### Task D2: Web host

**Files:**
- Modify: `apps/web/package.blood` (deps add `nx.app`, `nx.view`, `nx.render`, `nx.search`), `apps/web/exports.blood` (switch from the spike model to the app)
- Create: `apps/web/app.blood`, `apps/web/web_tests.blood`
- Delete: `apps/web/spike.blood`, `apps/web/spike_render.blood`, `apps/web/spike_tests.blood`
- Modify: `web/main.js`, `web/index.html`, `scripts/web-build.sh`, `scripts/web-serve.sh`
- Create: `tools/py/nx_tools/web_e2e.py`

**Interfaces:**
- Consumes: C1 (`draw`, `to_commands`, `Scene`), B2 (`wire.encode_requests`, `Reply`, `update`), A6 (`takeRequests`, `deliverReplies`, `Bridge`, `CacheApiCache`), T6 (hooks, `MapCanvas`, exports pattern).
- Produces: the browser app at `out/web/`, served with the pack under `/packs/` from the same origin.

The wasm `Model` is `{ app: nx.app.State, ui: nx.view.UiState, scene: nx.app.Scene, frame: nx.render.Frame, frame_rev: u64 }`. Exports:
- `nx_requests_len` / `nx_take_requests`: `wire.encoded_len` / `wire.encode_requests` over `app.outbox`, then clear it.
- `nx_reply(handle, id, status, data)`: push `Reply { id, status: Ok | NotFound | Failed, data }` into `app.inbox` (status values above 2 become `Failed`).
- `nx_render(handle, w, h)`: `Resize` if the size changed, `build_scene` with `POINT_BUDGET_WEB`, `render` when `app.rev != frame_rev` or the size changed; returns 1 when a new frame exists. `w` and `h` go through `Frame.resize`, which clamps.
- `nx_frame_copy` as in T6.
- `nx_open(handle, url: [u8])`: apply `OpenPack` with the URL (UTF-8; invalid UTF-8 returns false). `main.js` calls it once from `onOpen` with `new URL('packs/registry.json', location)` resolved to the first registry entry, or with `?pack=` from the page URL when present.

`update` on web handles `Pump` without the `Platform` service: the outbox is drained by JS through `nx_take_requests`, and `Pump` only applies the inbox (B2's `update` already does this; `pump` is the native-only path).

`web/main.js` changes from the spike: use A6's `takeRequests` and `deliverReplies` with `new Bridge({ cache: new CacheApiCache('nx-v1') })`; requests are taken every frame in a microtask queued from `onFrame` (allocating inside `onFrame` detaches the frame views) and replies delivered as they resolve; keep one outstanding batch per kind of work at most `MAP_CONCURRENCY` fetches, as queued by the app (JS does not reorder or drop requests). Blit as in T6. Pointer input reaches Blood through the `View.surface` handlers (or the T6 fallback). The input model is C1's, wired by `nx.view.draw`: `on_drag` owns press, drag and click, `on_input` takes moves and the wheel and passes `Down` and `Up`, and zoom is the wheel plus C1's `+`/`-` keys and buttons, with no held-key state. On web `dy` is the DOM delta in pixels, not 36 per notch: record the value of one notch in `docs/results/D2.md` and, if a notch zooms far more than on native, scale it in `web/main.js`. The web `update` calls `to_commands` and then `nx.view.track`, as the native host does. `#map` stays outside scroll containers and the page clips with `overflow: hidden`: the spike only ever saw a zero slot clip.

`scripts/web-serve.sh`: caddy serves `out/web` at `/` and `/data/packs` at `/packs/`, with `Range` support (caddy's file server handles it) and `Cache-Control: no-cache` on `registry.json` and `manifest.json`.

- [ ] **Step 1: Write the failing tests**

`apps/web/web_tests.blood`:
```blood
namespace nx.web

test "requests are encoded once and cleared" {
    let m = Model.new()
    let _ = nx.app.apply(mut m.app, .OpenPack { url: "/packs/x/" })
    let n = nx.app.encoded_len(m.app.outbox)
    assert n > 0u64
    let out = Vec.filled<u8>(n, 0u8)
    assert take_requests(mut m, mut out.items.slice_mut(0u64, n)) == n.to_u32()
    assert nx.app.encoded_len(m.app.outbox) == 0u64
}

test "unknown reply status becomes Failed" {
    let m = Model.new()
    push_reply(mut m, 5u32, 9u32, [])
    assert m.app.inbox[0].status == .Failed
}

test "render clamps absurd sizes" {
    let m = Model.new()
    assert render_if_needed(mut m, 0u32, 0u32) == 1u32
    assert m.frame.w == 1u32
    let _ = render_if_needed(mut m, 23040u32, 12960u32)          // 7680 x 4320 at DPR 3
    assert m.frame.w == nx.render.MAX_W && m.frame.h == nx.render.MAX_H
}
```
`take_requests`, `push_reply` and `render_if_needed` are the plain functions the exports wrap (exports stay one-line wrappers around them, so tests need no handle).

`tools/py/nx_tools/web_e2e.py` (Playwright, Chromium):
1. Open `http://localhost:8080/?hud=1&debug=1`; wait up to 60 s for the accessibility mirror to expose the model name and the HUD; then drive the camera through every layer by calling `window.__nxCommand({"FlyToLayer": {"layer": L}})` for L = 0..31 (a debug-only hook in `main.js` that passes command JSON to a `nx_command(handle, json: [u8]) -> bool` export using C2's `command_from_json`), and wait until the HUD reads 32 of 32 map chunks.
2. Type ` the` into the search field (role textbox) and press Enter; wait for at least one hit row; click the first; wait for the neuron panel heading (a label like `L.. N....`).
3. Hover over the map centre and wait for a tooltip text containing a quoted token.
4. Screenshot `out/web/e2e.png`.
5. Reload with `deviceScaleFactor: 3` and viewport 2560 x 1440, and again at 1 x 1; check no page error and that `nx_render` was called (count `onFrame` calls through a `window.__nxFrames` counter set in `main.js` behind `?debug=1`).
6. Read `performance.memory` where available and the wasm `memory.buffer.byteLength` after the flythrough; print both.
7. Reload once more and check that the second load makes no network request for any chunk it already cached (count `/packs/.../seg/` requests with `page.on('request')`): only `registry.json` and `manifest.json` go to the network.

Run: `scripts/sandbox/run.sh 'blood test apps/web && bun test web/'`
Expected: FAIL (Blood tests).

- [ ] **Step 2: Implement** `app.blood` and the export changes, the `main.js` and serve-script changes. Run: `scripts/sandbox/run.sh 'blood test apps/web && bun test web/'`. Expected: PASS.

- [ ] **Step 3: End to end in the sandbox**

Run: `scripts/sandbox/run.sh 'sh scripts/web-build.sh && sh scripts/web-serve.sh && cd tools/py && uv run --with playwright python -m nx_tools.web_e2e'`
Expected: every step passes; the cached reload fetches no segments; wasm memory after the flythrough is printed (expect well under 1 GiB: 32 map layers of about 1 MB plus at most 64 detail blocks). Record the numbers and the screenshot path in `docs/results/D2.md`; the owner can open the Daytona preview URL that `web-serve.sh` prints.

- [ ] **Step 4: Commit**

```bash
git add apps/web web scripts/web-build.sh scripts/web-serve.sh tools/py/nx_tools/web_e2e.py docs/results/D2.md
git rm apps/web/spike.blood apps/web/spike_render.blood apps/web/spike_tests.blood
git commit -s -m "feat(web): browser host on ui.web with the JS bridge, Cache API storage and end-to-end test"
```

**Done check:** tests and the Playwright run pass in the sandbox; Review focus 4 and 5 hold in a real browser.

---

### Task E1: Frame budget, golden replay, first video, exit check

**Files:**
- Create: `docs/results/E1.md`, `replay/golden/flythrough.native.sha256`, `scripts/render-take.sh`
- Modify: `pkg/render/splat.blood` only if the budget step below requires it
- Delete: `apps/native/spike.blood`, `apps/native/spike_tests.blood`

**Interfaces:**
- Consumes: D1, D2, C3.
- Produces: measured frame times against the budget; a committed golden hash list for the flythrough; `out/video/flythrough.mp4` in the sandbox; the M1 exit checklist with evidence.

- [ ] **Step 1: Measure against the frame budget**

Native in the sandbox: `./nx-native --pack ... --bench 600 --size 1280x720`. Web: add `?bench=600` handling to `main.js` that times `nx_render` per frame with `performance.now()` over the flythrough camera path and prints p50 and p95; run it through Playwright. The budget is 16.6 ms for the whole frame at 1280 x 720 on the owner's i7-1165G7 (spec section 9, *est.*); the sandbox's numbers stand in until the owner's laptop bench (D1 Step 4) comes back. Web numbers from the spike are canvas 2D, headless, 10,000 points, so also measure at `POINT_BUDGET_WEB` in a real Chrome on the laptop (the owner runs it).

If native p95 in the sandbox is over 16.5 ms: parallelise the splat over bands with `std.tasks.par_for_chunks_mut` on the accumulator rows (each band owns its rows; the band lists are read-only), keep `render_bands` for tests, re-run `blood test pkg/render` (band invariance and the golden hash must still pass unchanged), and re-measure. If `par_for_chunks_mut`'s `from {}` capture rule refuses the closure, record the compiler message in `docs/results/E1.md` and use `std.tasks` spawn-and-join over band ranges instead (look up the names with `blood map --sig 'std.tasks.*'`). If web p95 is over budget at `POINT_BUDGET_WEB`, lower the web point budget in steps of 25,000 until it fits and record the value; the open WebGPU question in the spec (section 12) is the owner's to decide with these numbers.

- [ ] **Step 2: Golden replay**

Run the flythrough take twice with `--frame-hashes` (D1 Step 3 already does this); commit the hash list as `replay/golden/flythrough.native.sha256` with a header line naming the pack's manifest SHA-256 and the Blood version. Add to `scripts/check.sh`: when `/data/packs/qwen3.5-4b/bf16` exists, render the take and `cmp` against the golden list. Golden hashes are per platform: the integer splat makes them stable across runs on one platform, and a different libm `exp` in the tonemap table build could change them across platforms, so web frames are checked for run-to-run equality only.

- [ ] **Step 3: First video**

`scripts/render-take.sh TAKE OUT.mp4`: runs `nx-native --take TAKE --out /work/frames` then `ffmpeg -y -framerate 30 -f rawvideo -pixel_format rgba -video_size 1280x720 -i <(cat /work/frames/f*.rgba) -c:v libx264 -pix_fmt yuv420p -crf 18 OUT.mp4` and deletes the frames. Run it in the sandbox for `replay/flythrough.json` to `/data/video/flythrough.mp4`; copy the MP4 to `/home/novusedge/Projects/blood-neurons/out/video/` if under 200 MB. Composited UI in the video depends on spike T7 Q2; map-only otherwise.

- [ ] **Step 4: Exit checklist**

In `docs/results/E1.md`, one row per clause of the M1 exit, each with the evidence (command, output line, screenshot or file):

| Exit clause | Evidence |
|---|---|
| Fly through all 294,912 neurons natively | D1 bench point count; owner's laptop run |
| ... in a browser | D2 e2e, HUD 32 of 32 map chunks, screenshot |
| Hover lens tokens | D2 e2e step 3; C1 tooltip test |
| Open a neuron | D2 e2e step 2 |
| Search a token | D2 e2e step 2; B3 tests |
| See its links | C1 scene line test; screenshot with a selected neuron |
| Replayed take renders identical frames | golden list, `cmp` output |
| First video possible | `flythrough.mp4` path and length |
| Recorded engine | B2 engine tests; a native run with `ConnectRecorded specs/fixtures/engine/read_topk.nxr` then `RunRecordedRead` showing amber highlights (screenshot) |

Delete the T7 spike files now that the host replaces them.

- [ ] **Step 5: Commit**

```bash
git add docs/results/E1.md replay/golden scripts/render-take.sh scripts/check.sh pkg/render
git rm apps/native/spike.blood apps/native/spike_tests.blood
git commit -s -m "chore: M1 frame budget, golden flythrough, first video and exit evidence"
```

**Done check:** every exit row has evidence or names the owner action it waits on (laptop run).

---

### Task R1: Milestone 1 review sweep

- [ ] **Step 1:** Run the full gate: `scripts/sandbox/sync.sh && scripts/sandbox/run.sh 'sh scripts/check.sh'`. Expected: exit 0, including the golden flythrough.
- [ ] **Step 2:** Dispatch one Opus reviewer over the whole `m1` branch diff against `main`, with this plan, the spec and `specs/`. The reviewer checks: the five Review focus items each have a passing test and the behaviour is right in the browser; every chunk read goes through `open_chunk` (no unverified path); no UI action bypasses the command layer (`to_commands` is the only place input becomes commands); `pkg/formats`, `pkg/pack`, `pkg/render`, `pkg/engine`, `pkg/app`, `pkg/search` stay `caps: []` and free of `ui`; JS holds no app logic; Global constraints hold (no AI-default fonts, comments only where they carry a fact, no secrets committed). Findings go to `docs/results/R1.md`.
- [ ] **Step 3:** Show the owner the build as soon as the gate passes (preview URL, laptop bundle, video), in parallel with the review. One fix wave (Sonnet) for the findings; re-run Step 1.
- [ ] **Step 4:** Merge `m1` into `main` after the owner's review. The next plan (M2, engine benchmark) starts from there.
