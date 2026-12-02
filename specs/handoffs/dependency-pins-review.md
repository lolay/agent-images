Today the Linux images get jq from Ubuntu 24.04's archive, which is stuck at 1.7.1 and won't move, so sessions can't use anything from jq 1.8. A sweep of the repo's other pins also found CI's Packer and shfmt a release behind, and the 3d toolset's Python lock 19 packages behind.

This installs Homebrew's jq (1.8.2 today) on Linux as well as macOS, bumps CI's Packer to 1.16.3 and shfmt to 3.15.0 (reformatting the two scripts 3.15.0 now formats differently), and runs `uv lock --upgrade` for the 3d toolset. Everything else pinned is already current or held on purpose (Decisions).

## Before and after

| | Before | After |
| --- | --- | --- |
| `jq` in a Linux session (Homebrew first on PATH) | apt 1.7.1 | Homebrew 1.8.2 |
| `/usr/bin/jq` (pre-Homebrew hooks, image scripts) | apt 1.7.1 | apt 1.7.1, unchanged |
| CI Packer / shfmt | 1.16.2 / 3.14.1 | 1.16.3 / 3.15.0 |
| 3d `uv.lock` | numpy 2.5.4, opencv 5.0.0.93, ... | numpy 2.5.5, opencv 5.1.0.95, ... (torch held at 2.14.1) |

## Review guide

Review tier: [check], because every Linux image (and the Android VM) gains a second jq that shadows apt's on PATH.
Blast radius: every runner type's sessions and CI's lint jobs; all reversible by reverting the squash commit.
Review time: ~6 min

1. [check] [`images/toolsets/core/Brewfile`](PRLINK#diff-0f1c0fec0d9493b14a5834a48b81690e1db2ab067599f84e74086c70b5b31f92): jq now installs on every OS; git stays Mac-only
2. [check] [`scripts/ci/tools.env`](PRLINK#diff-59fc05dcf1ac6b8e11ce27ff3c57700ad7132a4c2b522a699f9fbc3ea9d49222): both bumps are the newest releases; Packer 1.16.3 still meets every template's `required_version >= 1.16.2`
3. [skim] [`images/toolsets/core/packages.txt`](PRLINK#diff-60b7d1e25b1e451f69174ff6a87eeaa135880debc69c9da06fda27a4e1351994), [`specs/image-toolsets.md`](PRLINK#diff-e57b0c224948015a9ef515ca022dc445c00321319e2326d3227f705c96992fe7): comments and docs say why apt's jq stays
4. [skip] [`images/toolsets/3d/uv.lock`](PRLINK#diff-5305bcf1503ba88423d9a92e3df7a733c4cf0028b28e48a495b8bfe7a86a5e49) (`uv lock --upgrade`)
5. [skip] [`images/toolsets/3d/smoke.sh`](PRLINK#diff-6da21459cb972b2b56dd6e8f77b0dc2d776f6240ac8630447a799a11ed4111de), [`scripts/cloud/deploy.sh`](PRLINK#diff-634b57be036d9d58e069417e4ade204ad943b2786d0a47d3a7790e2e43189c66) (`shfmt -w`, 3.15.0)

## Validation

- `make doctor`: pass
- `make pre-commit` (cloud-lint, cloud-test): pass, 828 tests
- Image build and smoke for every type: cloud-build on this PR (core changed, so all types)

## Rollback

Revert the squash commit. The lock watch then drops `brew jq` from the locks on its next run.

<details>
<summary>[check] Two jqs on Linux</summary>

The Owner chose Homebrew over replacing apt's jq: one line, and the lock watch moves it like every other formula. The cost is two jqs. Homebrew's `bin` comes first on a session's PATH, so sessions, the toolset checks and anything run under Claude get 1.8.x. `/usr/bin/jq` stays 1.7.1 for what runs before Homebrew is on PATH. Nothing in the repo needs 1.8 features, so a script that lands on either works.

`versions.lock` is not edited: the PR build installs the Brewfile's current jq, and the lock watch adds `brew jq` and `brew oniguruma` to every type after merge.

</details>

<details>
<summary>Decisions</summary>

Checked 2026-12-02 against upstream:

- Held: torch stays `==2.14.1`. 2.15.0 ships only a CUDA 13.2 build, and the GPU images are CUDA 13.0 to match the 580.x driver Cloud Run mounts. The CUDA base image is already 13.0.3, the newest 13.0 patch.
- Current: all nine GitHub Actions, shellcheck 0.11.0, gsplat 1.5.3, the Packer plugin constraints (tart `~> 1.21`, googlecompute `~> 1.2`).
- Left alone: version floors (Packer `>= 1.16.2`, Tart `>= 2.38`) are minimums, not pins. The orchestrator image's and GitHub runners' jq serve internal scripts only.

</details>

Assisted-by: Claude Code

https://claude.ai/code/session_01BNKwNaf4j4ZPiqHmjZdbBu
