# Plan: cloud image build time and cost

Status: m1 started in its own session; m2 next, here. Evidence: `specs/handoffs/handoff-build-cost-quartz.md`
(two weeks of run data, 2026-11-19 to 2026-12-03).

Two PRs, independent of each other. m1 is the cadence change (what sessions run);
m2 is the pull request check (what CI spends). Either can merge first; m1 first shrinks
the lock PR traffic m2's numbers assume.

## Shape

Creates:
- none (m2's design note goes in this plan, under m2.s2)

Modifies:
- `infra/gcp/linux.env`
- `.github/workflows/lock-watch.yml`
- `.github/workflows/cloud-deploy.yml` (schedule comments)
- `.github/workflows/cloud-build.yml`
- `scripts/cloud/changed-targets.sh` (guess: m2.s3 may need a PR mode)
- `scripts/cloud/lock.sh` or `scripts/cloud/lib.sh` (guess: one source for the cache scopes, m2.s4)
- `tests/unit/test_lock_watch.py`
- `tests/unit/test_changed_targets.py`
- `tests/unit/test_pr_check.py` (guess)
- `specs/gcp.md`
- `specs/claude-releases.md`
- `Makefile.md` (guess)

## Execution

Recommended: two sessions, one per PR. One repo, 5 steps in 4 prospective waves, no [xdeep].
- m1 -> new session on Sonnet high (claude-sonnet-5-5): one [exec] step, direct-sized (rule 1). A card would start on this session's Opus, so start it with create_session.
- m2 -> this session with subagents, Opus high (m2.s2 [deep] is the highest tier; rule 5). This session holds the run data the design note needs.
  - m2.s2 stays here.
  - m2.s1 -> Sonnet high subagent: a concurrency block modeled on cloud-deploy.yml's.
  - m2.s3, m2.s4 -> Sonnet high subagents, one at a time: each applies m2.s2's note.
Chosen: two sessions; m1 in a new session on claude-sonnet-5-5 high, m2 here on Opus high with Sonnet-high subagents (2026-12-03)
Runner-up: one session (this one) for both PRs on Opus high, if starting a second session costs more attention than m1's single step; m1 then runs here at a 2.6x premium for nothing its tag asks for.

### m1 - Linux on the weekly cadence

Every type but linux already rebuilds weekly and lets Claude update itself at session
start (`CLAUDE_UPGRADE` is unset for `REBUILD=weekly`, `hooks/gcp/lib.sh`
`gcp_runner_settings`; about 6 s a start per specs/gcp.md). Linux is the only `nightly`
type, so it alone drives the hourly lock watch: 36 lock PRs in two weeks, each a full
cloud-build (119 runner-hours) and a linux deploy, nearly all from apt snapshot moves
that rebuild every layer.

#### s1 - [exec] Move linux to REBUILD=weekly and retire the hourly watch

- `infra/gcp/linux.env`: `REBUILD=weekly`. That alone turns Claude self-update on for
  linux and drops it from the nightly deploy schedule.
- `.github/workflows/lock-watch.yml`: remove the hourly cron (`17 8-22 * * *`); with no
  `nightly` type it would resolve nothing. Keep the weekly run and the dispatch. Decide
  whether the `nightly` class stays valid in `lock-watch.sh` for a future nightly type
  (keep it; a type opting back in should only need its env file).
- `.github/workflows/cloud-deploy.yml`: the nightly schedule stays for the orchestrator
  (newest Claude, about 2.5 min); fix its comment, which names linux.
- Tests that assume linux is the nightly type; grep `nightly` in `tests/unit`.
- Docs: specs/gcp.md "Rebuild cadence" table and "Watch" section, the `Claude upgrades
  itself at start` bullet, the "one or two lock pull requests a day" line;
  specs/claude-releases.md; Makefile.md if it says hourly. Grep for `hourly` and
  `nightly` and fix every statement (AGENTS.md "One source per fact").
- Trade-off to state in the PR: apt security updates reach linux images weekly, not
  daily, and sessions can't apt-upgrade on Cloud Run (no sudo). Same as every other type.

### m2 - Pull request check: stop wasted and redundant builds

#### s1 - [exec] Cancel superseded cloud-build runs

`concurrency: group: cloud-build-${{ github.event.pull_request.number }}`,
`cancel-in-progress: true`. 40 of 139 runs were overtaken by a newer push and ran on:
118 of 272 runner-hours. Check it doesn't break `lock-watch.sh retry` (it reruns the
open lock PR's failed jobs, a rerun of the same run, not a new one) or the `gate` the
ruleset requires (the new run reports gate on the new head).

#### s2 - [deep] Decide what a PR builds

Reason for [deep]: `gate` is main's required check and lock PRs auto-merge on it, so a
rule that skips a type whose inputs changed lets an untested image deploy, quietly.

Write the design note here: start from `changed-targets.sh <base> <head>` (the deploy's
map, which already builds a type whose env file is new), and decide which paths it
doesn't map still force every type (the build workflow itself, the Makefile targets it
calls, `scripts/cloud/*` the build reads, the bake file). Decide whether a PR that maps
to no type still builds the orchestrator, and what `gate` sees when the matrix is empty.
In the window, 5 of 15 non-lock commits touched no image input and 10 touched all four
types; lock PRs touch only their own types. Name the tests that prove a skipped type
fails the gate when it shouldn't have been skipped (AGENTS.md "Tests that can fail").

**Design note (2026-12-03).**

- **What a PR builds is what its push would deploy, plus the PR build's own machinery.**
  The new decision is `pr-check.sh targets <base> <head>`, beside `relevant` and `gate`,
  since pr-check.sh already owns the PR check's decisions. It calls
  `changed-targets.sh <base> <head>` (the deploy's map stays the one source for which
  inputs rebuild which type) and prints a JSON array: the Cloud Run types with
  `build: true`, plus `orchestrator` when `.orchestrator` is true. Compute Engine types
  (`vms`) aren't built on PRs today and stay out.
- **Base is the merge base.** cloud-build's `changes` diffs `BASE...HEAD`; `targets`
  gets `git merge-base BASE HEAD`, not the base tip. A two-dot diff against a moved
  main would count main's own changes and over-build.
- **What forces every target.** The paths the PR build runs but the deploy doesn't:
  `.github/workflows/cloud-build.yml`, `Makefile` (`cloud-build`, `cloud-smoke`,
  `cloud-targets`), `scripts/cloud/bake.sh`, `scripts/cloud/new-lock.sh`,
  `scripts/cloud/record-check.sh`, and the two scripts that make this decision,
  `scripts/cloud/changed-targets.sh` and `scripts/cloud/pr-check.sh`, so a broken map
  can't certify itself by skipping everything. Any of these means `changed-targets.sh
  --all`'s list. The list lives in pr-check.sh as one array, with a comment saying why
  each path is there.
- **Env files.** `infra/gcp/<type>.env` alone builds nothing, as in the deploy, except
  a new type (no job at base), which builds. This keeps the spec's reason for building
  on PRs: a new env file's image is built before it reaches main.
- **Lock PRs** touch only their own types' locks, so a `lock(linux)` PR builds linux
  only; the weekly all-types lock PR builds all four.
- **Empty matrix.** GitHub errors on an empty matrix, so `build` gets
  `if: needs.plan.outputs.targets != '[]'`. `gate` takes the target list as a sixth
  argument and requires `build == success` when it's non-empty and `build == skipped`
  when it's empty; anything else fails. `plan` itself failing already fails `gate`
  through `build`'s result.
- **Tests that must go red when the guard goes** (AGENTS.md): a linux-lock-only diff
  gives `["linux"]`; a tests-only or deploy.sh-only diff gives `[]`; each forcing path
  gives every target (derive the list from `make cloud-targets`, never spell it out);
  a new env file gives its type; `gate` fails on a skipped build with targets, and on
  a successful or failed build with none.
- **Docs.** specs/gcp.md "Only main deploys" ("It builds every type ...") and
  Makefile.md's cloud-build row.

#### s3 - [exec] Build only the types the PR touches

Apply s2's note in `cloud-build.yml`'s `plan` job and wherever the path map lives, with
its tests. Update specs/gcp.md "Only main deploys" ("It builds every type").

#### s4 - [exec] Read main's layer cache in PR builds

`cache-from type=gha` with the deploy's scopes (`base-<type>`, `<type>-tools`,
`<type>`, `orchestrator`); no `cache-to` from PRs, which would evict main's entries.
Move the scope naming out of cloud-deploy.yml into one helper both workflows read.
Helps PRs that change later layers (runner, toolsets after core); lock PRs that move
the apt snapshot rebuild everything regardless. The Owner chose to raise the Actions cache limit (g1), so
this step also drops the deploy's `-gpu` exclusion and lets GPU types cache in PRs.

### Owner gates (no tag)

- g1 (yes, 2026-12-03; the Owner changes the setting): raise the repo's Actions cache limit so GPU types can cache (about $0.07 per GB-month
  over 10 GB). Lower value once m1 lands: GPU types rebuild weekly.
- g2: check `cleanup_policy_dry_run` in lolay/infrastructure; nightly rebuilds without
  the cache push all-new layers to Artifact Registry.

### Not planned

A caching proxy for snapshot.ubuntu.com: revisit only if outages still fail builds after
m1 and m2. Leave cloud-build's 120-minute timeout as it is.
