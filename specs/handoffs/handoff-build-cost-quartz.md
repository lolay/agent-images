# Handoff: cloud image build time and cost evaluation

Branch: `claude/fervent-volta-pyvi4e` (harness-assigned). Evaluation only; no code changed.
Data: every cloud-build and cloud-deploy run from 2026-11-19 to 2026-12-03, job-level
timings from the Actions API.

## What the two weeks cost

| | Runner-hours |
| --- | --- |
| cloud-build on lock/watch PRs (65 runs) | 119 |
| cloud-build on other PRs (74 runs) | 153 |
| cloud-deploy push (64 runs) and schedule (12) | 41 |

The repo is public and every job is `ubuntu-24.04`, so these minutes are free in
dollars. The cost is wall-clock (merge latency, the 120-minute ceiling under a slow
snapshot) and exposure to snapshot.ubuntu.com. Real dollars are GCP: smoke executions
(3d-gpu runs on an RTX PRO 6000), android's Packer VM, and Artifact Registry storage.

Medians per PR build leg: 3d-gpu 36 to 42 min, linux-gpu 14 to 18, linux 11 to 15,
gis 12, orchestrator 2.5. p90 is 2 to 4x that (the snapshot slowdowns).

## Findings, by size

1. **Superseded runs keep running.** cloud-build has no `concurrency` group. 40 of 139
   runs were overtaken by a newer push to the same branch before finishing: 118 of
   272 runner-hours (lock/watch 46 h, agent branches 72 h).
2. **Every PR builds every type.** `plan` uses `make cloud-targets` (all). 36 lock
   commits landed in the window, almost all `lock(linux)`, yet each lock PR built
   3d-gpu, gis and linux-gpu too. Building only the touched types would take lock PRs
   from 119 h to about 25 h. `changed-targets.sh <base> <head>` already computes the
   set for the deploy (a new env file builds its type, which covers the spec's reason
   for building all). Needs a rule that workflow/Makefile/test-harness changes still
   build all, and a gcp.md edit ("It builds every type").
3. **PR builds have no layer cache.** The deploy does (`type=gha`, CPU types only). A PR
   can restore caches written on its base branch, so `cache-from` the deploy's scopes
   needs no GCP credentials. PRs should not `cache-to` (they'd evict main's entries
   from the 10 GB). Raising the cache limit (gcp.md: $0.07/GB-month over 10 GB) would
   let GPU types cache too, for a dollar or two a month.
4. **A cache won't help lock PRs.** `APT_SNAPSHOT` is an ARG in base's first RUN, and
   nearly every linux lock move bumps it, so the whole type rebuilds and re-downloads
   every package. Brew moves aren't build args at all (only base, snapshot, Claude,
   rust, terraform, tflint are), so a brew-only lock move is fully cached.
5. **Lock cadence drives snapshot exposure.** Hourly watch plus snapshot moves means
   linux fully rebuilds (PR and deploy) 2 to 3 times a day. Moving the snapshot once a
   day, with Claude and toolchains still hourly, cuts that to one. Owner's call:
   security-update latency versus churn.
6. **Snapshot proxy** (the #192 handoff's item 2): only if outages still bite after
   1 to 5. Agree with leaving the 120-minute timeout.
7. **Registry storage**: nightly no-cache rebuilds push all-new layers. The AR cleanup
   policy was still `cleanup_policy_dry_run = true` per specs/gcp-infrastructure.md;
   check lolay/infrastructure.

## Corrections to the #192 handoff

- "No build layer cache" is true for PRs only; cloud-deploy caches CPU types.
- `type=registry` in Artifact Registry for PRs conflicts with the no-GCP-credentials
  design (specs/gcp.md "Only main deploys"). Read main's `gha` cache instead.
- The cache does nothing for lock PRs (finding 4), which are 44% of PR build time.

## Pending

Which of 1 to 3 to implement, and whether to change the snapshot cadence (5).
