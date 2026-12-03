Today every pull request that touches the cloud images builds all five targets (linux, gis, linux-gpu, 3d-gpu, orchestrator) from scratch, with no layer cache, and a run keeps going after a newer push makes it moot. From 2026-11-19 to 2026-12-03 that was 272 runner-hours of cloud-build: 118 of them on runs a newer push had already replaced, and 119 on lock-bot PRs that changed only linux's lock but built every type. Under a slow snapshot.ubuntu.com, 3d-gpu legs hit the 120-minute timeout.

This makes the pull request check build only what the PR touches, cancel superseded runs, and reuse the deploy's layer cache. It also lets the GPU types cache in the deploy, since the repo's Actions cache limit is being raised past 10 GB. Moving linux to a weekly rebuild is a separate PR.

## Before and after

| Pull request | Before | After |
| --- | --- | --- |
| `lock(linux)` only | all 5 targets | `linux` |
| tests, deploy scripts, specs | all 5 targets | none; `gate` passes on lint and tests |
| shared inputs or the build's own machinery | all 5 targets | all 5 targets |
| a newer push lands | old run finishes | old run cancelled |
| layer cache | none | reads main's (never writes) |
| `-gpu` types in the deploy | uncached | cached |

## Review guide

Review tier: [study] [concurrency], because `gate`, main's required check and the lock bot's auto-merge condition, now passes some PRs with no image build.
Blast radius: a wrongly skipped type merges and deploys untested (the deploy's own smoke still gates promotion); revert is safe.
Review time: ~15 min

1. [study] [`scripts/cloud/pr-check.sh`]({U}#diff-6531ca0956c7c1a2baf1a336e3833ae8664f45230ef28a06130bd204745cc074): `gate` passes a skipped build only when `targets` is `[]`, and fails a missing or non-array `targets`; every path the PR build runs but the deploy doesn't is in `forcing_paths`
2. [study] [`.github/workflows/cloud-build.yml`]({U}#diff-64990e1881d393d21b12b347f88b51be46ae77ca42e9db2bc8d2b230c57b3c06): `plan` diffs from the merge base; `gate` needs `plan`; the concurrency group is per pull request; the build step can read the cache but never write it
3. [check] [`tests/unit/test_pr_check.py`]({U}#diff-8530a9ba6b4425993a2ed14297085bacb1f389110f76053ea062dfcecaa830de): the rewritten gate cases still fail a failed or cancelled build with targets
4. [check] [`scripts/cloud/cache-args.sh`]({U}#diff-b4ce3b2ec47e8b088032468e229bbc7f8e3022e614eece35c8b2ce6369125aa7): CPU types' scopes are exactly what the deploy wrote before, so main's existing cache still hits
5. [check] [`.github/workflows/cloud-deploy.yml`]({U}#diff-87020c72ebdd73ecb05e14a3673b1a63b4cb58fd96acea002a0f9dc91885bc7e): both jobs take their cache lines from `cache-args.sh`; scheduled no-cache rebuilds are unchanged
6. [check] [`scripts/cloud/bake.sh`]({U}#diff-d436a55ca4c9def82515bf902f4a99bdc130f2abf3b3deee92eb2364135234fa): `CLOUD_CACHE` unset changes nothing for local builds; any value but `read` fails before Docker runs
7. [check] [`tests/unit/test_cache_args.py`]({U}#diff-c349bdf808e637c3db9aa8e770addd35fbb2b3b4b8e2b073e02e4ff9f7d2310f), [`tests/unit/test_bake_script.py`]({U}#diff-1ce0bcb603ac0b24c93ad2195e9bbc399ad281d6f1149fb156ebf4cef694745a), [`tests/unit/test_lock_watch.py`]({U}#diff-9b573e0c8bb77a29a62382f255652da167c20487cfd8e032cca2be3964c4b266)
8. [skim] [`specs/gcp.md`]({U}#diff-fc114caed302857ba31cdac6577a99dfcfa67c70382c6f74172f4cb17baddbd3), [`Makefile.md`]({U}#diff-dfb4213ffedca557a5dcbc30215f3eb1897f7e1f58f20ed04d20ad48d14568a9), comments in [`infra/gcp/3d-gpu.env`]({U}#diff-e75ae4253e1c2c4edf9048170a02d766be16df6c1014c16305999b4c3833eaf5) and [`infra/gcp/linux-gpu.env`]({U}#diff-a9487c30a9ad1542e6e7ea5c82f0f671cf578dcdcdcc6c58ddc5ebb08a51ffe4)

## Validation

- `make doctor`: pass
- `make pre-commit` (shellcheck, shfmt 3.15.0, actionlint, 876 unit tests): pass, 4 skipped
- Each new guard was broken by hand and its test went red (gate accepting a skip with targets, a dropped forcing path, a `cache-to` in the PR build, the `-gpu` exclusion back)
- `pr-check.sh targets` on real commits: a linux lock move gives `["linux"]`, a cloud-build.yml change gives all five, a specs-only commit gives `[]`
- Image builds and the live `type=gha` read: not run here (no Docker in a session); this PR's own cloud-build builds all five, since it changes the build's machinery

## Rollback

Revert the squash commit. Cache entries the deploy writes for the GPU types under the new scopes go unused and age out.

<details open>
<summary>[study] What a PR builds, and what gate accepts</summary>

`targets` is `changed-targets.sh <merge base> <head>` (the deploy's own map of which inputs rebuild which type), as a list of types with `build: true` plus `orchestrator`. A diff that touches any of `cloud-build.yml`, `Makefile`, `bake.sh`, `new-lock.sh`, `record-check.sh`, `cache-args.sh`, `changed-targets.sh` or `pr-check.sh` builds everything, so a broken map can't pass itself by building nothing. A new `infra/gcp/<type>.env` builds its type, and any env change rebuilds the orchestrator, which bakes `infra/gcp` in.

| `targets` | `build` | `gate` |
| --- | --- | --- |
| non-empty | success | pass (with `check` success) |
| non-empty | skipped, failure, cancelled | fail |
| `[]` | skipped | pass (with `check` success) |
| `[]` | anything else | fail |
| missing or not an array | any | fail |

`concurrency: cloud-build-<PR number>`, `cancel-in-progress: true`. The lock watch's retry reruns failed jobs of the current head's newest run (same run, same group), so it's never cancelled by it; a cancelled run for an older head is invisible to retry, which matches on `head_sha`.

</details>

<details>
<summary>[check] Layer cache</summary>

`cache-args.sh <type>|orchestrator read|readwrite` walks the type's chain in `docker-bake.hcl` and prints `cache-from` (and, for `readwrite`, `cache-to mode=max`) per target. Scopes: `base-<type>`, `<type>-tools`, `<type>`, `orchestrator` as before, and `base-gpu-<type>` so linux-gpu's and 3d-gpu's bases don't evict each other. PR builds get the Actions runtime variables `type=gha` needs from `crazy-max/ghaction-github-runtime`, pinned by SHA (Docker's documented way for a plain `run:` step; `docker/bake-action` does it internally).

</details>

<details>
<summary>Decisions</summary>

- Read the cache from the Actions cache, not Artifact Registry: pull requests deliberately have no GCP credentials, and a PR can restore caches written on its base branch.
- PRs never write the cache: their entries would be scoped to the PR and would evict main's.
- `changed-targets.sh` stays the one map; the PR-only paths live in `pr-check.sh` next to `relevant` and `gate`.
- The repo's Actions cache limit goes up before this merges (owner's call), or the GPU entries will push the CPU types' out of the 10 GB.

</details>

Plan: `specs/handoffs/plan-build-cost-quartz.md` (removed before ready; the PR description holds it from here).

Assisted-by: Claude Code

https://claude.ai/code/session_01BNKwNYUhaTuiDgidpyaPq9
