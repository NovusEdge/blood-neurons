# CI: check.sh on the Tangled spindle

Status: done. The last pipeline, [3n5mcwbhwn422](https://tangled.org/novusedge.tngl.sh/blood-neurons/pipelines/3n5mcwbhwn422/workflow/check.yml) on `f050807`, passed in 4 min 58 s: 222 Blood tests, 189 pytest, 13 bun.

## Workflow

`.tangled/workflows/check.yml` runs on pushes to `main` and pull requests to `main`, on `did:web:spindle.tangled.network`, engine `microvm`, image `almalinux10`.

| Step | Time in that pipeline |
|---|---|
| Clone (depth 50) | 2 s |
| Sign-off check (pull requests only) | 2 s |
| `dnf install` of the system packages | 2 min 0 s |
| `sandbox/toolchain.sh` (Blood 0.0.24, wgpu-native 29.0.1.1, uv 0.14.0, bun 1.5.0) | 9 s |
| `scripts/check.sh` | 2 min 45 s |

`sandbox/toolchain.sh` holds the pinned downloads and checksums, and the Dockerfile now runs the same file. The image built from it in a Daytona sandbox (`nx-ci`, since deleted), and `check.sh` passed there.

AlmaLinux ships a newer clang (22) than the sandbox image (19).

## Caching

Nothing is cached. The spindle saves a `cache:` entry after the steps, when `zstd` has been installed, but restores it before the first step, when `almalinux10` has no `zstd` (`zstd: command not found` in [3n5mc6nm5dz22](https://tangled.org/novusedge.tngl.sh/blood-neurons/pipelines/3n5mc6nm5dz22/workflow/check.yml)). The block was removed so that runs do not upload about 640 MB that no run can read. It becomes usable if the image gains `zstd`.

The other two images do not fit: `alpine` is musl, and the pinned binaries are glibc builds; on `nixos` they would need an FHS environment.

## What CI skips

Nothing. `check.sh` needs neither Daytona nor `/data`, so no skip variable was added.

## Not exercised

No pull request was opened, so the `pull_request` trigger and the sign-off step's fetch have not run on the spindle. `scripts/ci/signoff.sh` passed locally on this branch.

## Runs

All six pipelines on `ci` passed, between about 5 and 9 minutes. The documented default workflow timeout is 5 minutes; the hosted spindle let 9-minute runs finish.

The branch contains `main` as of `8a9a368`. The temporary `ci` push trigger was removed after the pipeline above, so the final commit has no pipeline of its own.
