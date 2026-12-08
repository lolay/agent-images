# Plan: slim the runner image's CLAUDE.md to machine facts and operator policy

Status: **decided 2026-12-08, not yet implemented.** Nothing in `images/` has
changed. Comes from `handoff-runner-claude-md-harbor.md` (2026-12-08), re-checked
against lolay `main` at `ebe4a5b`.

## Recommendation

The Owner's view holds, with one change in how the line is drawn. The test is not
"fact or directive" but **"would every user of this runner, whatever their own
workflow, be worse off without it?"** That keeps one directive (the shared-bucket
rule, a security guard) and drops the rest. The
push directive goes from the file because two other channels already carry it: the
self-hosted harness prompt ("anything worth keeping needs to be committed and pushed
first") and the Stop hook. The file keeps the fact that makes pushing matter: the
disk is deleted at the end time or the idle release.

Result: the linux file goes from 3,969 to about 2,300 bytes. The change is about
scope, not size.

## What other platforms do

The handoff's survey holds: Anthropic's `cloud_default`, Codex cloud, Copilot coding
agent and Cursor cloud agents ship tools in the image, state environment facts in the
harness, and leave instructions to the repo and the user. Others worth noting, from
memory and not re-checked today:

- **Coder** (AI tasks, its Claude Code module): the closest analog, an operator
  running Claude on its own machines. It appends a system prompt, and keeps it to
  the workspace and Coder's own task reporting. No workflow preferences.
- **OpenHands**: runtime facts go in the system prompt; instructions come from the
  repo's microagents (`.openhands/microagents/`) and a repo setup script.
- **Devin**: machine snapshot for tools; instructions are org and user "Knowledge",
  kept apart from the machine.
- **Jules**: setup script plus the repo's `AGENTS.md`.

Every one keeps operator text to machine facts. Ours differs only in that the
self-hosted harness prompt is generic: it doesn't know `/scratch`, no-new-privileges,
the bucket or the missing Docker. So the image stays the channel for those facts,
which is the scope this plan keeps.

## Line by line

| Line (cloud template) | Kind | Verdict |
| --- | --- | --- |
| Disposable Cloud Run container, disk gone at session end | Fact | Keep, and name both ends (end time, idle release) |
| "so push anything worth keeping" (said 3 times) | Preference | Drop: the harness prompt and the Stop hook carry it |
| `ubuntu` user, no root, no-new-privileges, `sudo` and `apt-get` fail, use Homebrew | Fact | Keep |
| No Docker | Fact | Keep, moved out of the tool list next to no root |
| "check a repo's `make doctor` before installing anything" | Preference (this estate's convention) | Drop: the personal plugin runs the doctor at session start |
| Bare inventory (`core`, `go`, `rust`, `jvm`, `native`, `proto`) | Inventory | Drop: `versions.md` and `which` have it |
| Toolset gotchas | Fact | Keep (fragments below) |
| `versions.md`, `/agent-toolset-checks` | Fact | Keep, one line |
| `gh` needs no sign-in; a login prompt means the shim isn't on PATH | Fact | Keep, as fact only |
| "report that, don't sign in" | Preference | Drop (Owner, 2026-12-08): signing in with their own token is the user's call |
| "use it rather than the GitHub connector" | Preference | Drop (see the contradiction below) |
| No gcloud, no cloud credentials | Fact | Keep |
| "and none should be added"; deploys run in CI | Preference | Drop (Owner, 2026-12-08): whether a user adds credentials isn't the image's call |
| Scratch disk, `TMPDIR` and caches there, rest of the filesystem in memory | Fact | Keep |
| Outputs bucket, 30 days, the `gs://` path is how the user reaches files | Fact | Keep, stated as fact rather than "tell the user" |
| Files over 10 MB worth keeping go to outputs, not git | Operator policy | Keep |
| Shared bucket: touch only your own folder | Operator policy, and a security guard | Keep: gcp.md "Storage" names this line as r1.f25's only guard |
| Datasets read-only | Fact | Keep |
| "Code still goes to git: commit and push" | Preference | Drop (as push above) |
| Session end time and idle timeout come from the notice | Fact | Keep, folded into the first paragraph |
| "say whether it fits before the end time and what it costs" | Preference | Drop: the end time and cost are in context; what to do with them is the user's call |

**The `gh` contradiction.** The image is right on the fact, the harness on the
preference. The harness prompt calls `gh` "this machine's own GitHub CLI, with its own
sign-in", which is false here: the agent proxy writes a per-session shim
(`$CLAUDE_CONFIG_DIR/ccr/bin/gh`) that routes `gh` through the session's GitHub relay,
and `profile-gh-shim.sh` keeps it first on PATH. So the file keeps "gh needs no
sign-in" as a correction of a generic harness, and drops "rather than the connector",
which is a preference the Owner's plugin already states ("Prefer `gh` for GitHub
work"). Another user gets the harness default, MCP first, `gh` working if they reach
for it. The Owner confirmed (2026-12-08): the image states what `gh` does here and
nothing about whether to use it, or whether to sign it in.

## Toolset fragments

Rule: a fragment exists only for what `which` and `versions.md` can't tell you: a
trap, a location or an environment variable the model wouldn't guess, or a limit.
`write-claude-md.sh` already skips a toolset with no fragment, so this deletes files
and changes no code.

| Keep | Why |
| --- | --- |
| `python` | Homebrew's Python ahead of Ubuntu's on PATH |
| `node` | No corepack |
| `browser` | `playwright install-deps` would fail without root |
| `display` | No window manager; size windows before a screenshot |
| `terraform` | tenv switches versions; with no credentials only the offline commands work (stated as a consequence, not a rule) |
| `gis` | `$GIS_ENV`, pixi, the second-GDAL trap |
| `gpu` | `sm_*` targets, llvmpipe fallbacks, `LD_LIBRARY_PATH`, no OptiX denoiser |
| `3d` | `/opt/3d`'s PyTorch, COLMAP 4 flag names |
| `android`, `android-go` | Pointer to the Android section; gomobile's `-androidapi` and experimental status |

Drop: `core`, `go`, `rust`, `jvm`, `native`, `proto`, and `android-rust` (a usage
example the model knows). `native`'s header list was a hedge against `apt-get`; the
no-root paragraph now says where libraries come from.

## Proposed cloud template

```markdown
# This machine

A disposable Linux container on Google Cloud Run (Ubuntu 24.04, x86_64) that serves
this one session. Its disk is deleted when the session ends, at the end time or
after the idle timeout in the start-of-session notice: anything not pushed or copied
to `$AGENT_OUTPUTS` by then is lost.

You're the `ubuntu` user without root: Cloud Run sets no-new-privileges, so `sudo`
and `apt-get install` fail. Install with `brew install` (Homebrew is yours) or the
project's package manager; a system library Homebrew lacks needs a Compute Engine
runner type. There's no Docker: Testcontainers and `docker build` don't work here.

## Storage

- `$AGENT_SCRATCH` (`/scratch`) is the session's disk: the repo, `TMPDIR` and the
  caches are there. The rest of the filesystem is in memory, so a large file
  elsewhere uses the session's memory.
- `$AGENT_OUTPUTS` is this session's folder in a Cloud Storage bucket, kept 30 days.
  Files over 10 MB worth keeping go there, not to git; the user reaches them by the
  `gs://` path in the start-of-session facts.
- The bucket is shared: other sessions' folders are mounted beside yours, writable.
  Read, write and delete only in your own folder unless the user says otherwise.
- `$AGENT_DATASETS` holds shared inputs, read-only.

## Access

- `gh` works without signing in: a per-session shim sends it through the session's
  GitHub access. If it asks for `gh auth login`, the shim isn't on PATH.
- There's no gcloud, and the image has no cloud credentials.

## Tools

`/etc/agent-images/versions.md` lists every tool with its version, and
`/agent-toolset-checks` checks the toolchains. Notes on the ones with traps:

<!-- toolsets -->
```

The android template gets the same treatment: drop the push clause, `make doctor` and
the connector preference; keep `## Tools` before `## Android` so the smoke's
`/^## Tools/,/^## Android/` grep still holds. Its Android section is all traps and
stays.

## Hooks and other steering

- **`session-start.sh`**: keep. It's the only channel for per-type facts (end time,
  idle minutes, cost, the `gs://` path). One change: the user-facing `systemMessage`
  keeps "Push your work before then" (it's addressed to the person), but the copy in
  `additionalContext` becomes facts only, e.g. "Session ends by 8:32 PM PST (in
  8 h 0 min); released after 60 minutes with no messages." That stops a user-facing
  nudge from arriving in context as an instruction.
- **`stop-push-reminder.sh`**: keep. It's the operator's data-loss guard, and
  Anthropic's own image ships the same check. Two changes. Reword the block reason to
  fact plus default: "N unpushed commits on X, and this disk is deleted when the
  session ends. Commit and push unless the user asked you not to." That respects a
  user who said "don't push" without any configuration. Then add an opt-out,
  `AGENT_STOP_PUSH_REMINDER=off`, read from the environment, so a repo can set it in
  `.claude/settings.json`'s `env`. To verify in the PR: that settings `env` reaches
  hook processes, and whether a self-hosted environment's variables reach the session
  (that would make it a per-user switch too). The hook has no behavior test today;
  the PR adds one and proves it goes red.
- **`session-profile.sh`**: plumbing, no steering. No change.
- **`agent-toolset-checks` skill**: generic, and filing issues on this repo is the
  operator's support channel. No change.

## Considered and deferred

- **Moving the file to Claude Code's managed policy path** (`/etc/claude-code/CLAUDE.md`
  on Linux). It would free `~/.claude/CLAUDE.md` for the user and mark the text as the
  operator's. Not needed yet: users here bring their config through plugins, not
  `~/.claude`. Trigger: a user's setup script or seed writing `~/.claude/CLAUDE.md`,
  which would silently replace the machine facts. Verify the runner reads that path
  before relying on it.
- **A guard test that fragments carry a gotcha.** Not mechanically checkable; the rule
  lives in `specs/image-toolsets.md` instead.

## Agerpoint

Not visible from this session (scoped to lolay). If Agerpoint runs no runners of its
own, archive it rather than port this. If it does, it should be rebased onto lolay's
`main` as a whole, which brings this change with it. The Owner's call.

## The change (one PR, direct-sized)

1. Rewrite `images/cloud/runner/claude/CLAUDE.md` and
   `images/android/files/claude/CLAUDE.md` as above.
2. Delete the seven fragments listed under "Drop", and reword `terraform`'s
   "Offline only" as what works without credentials.
3. `session-start.sh`: facts-only `additionalContext` for the notice; update
   `tests/unit/test_session_start.py`.
4. `stop-push-reminder.sh`: new reason text and `AGENT_STOP_PUSH_REMINDER=off`; add
   `tests/unit/test_stop_push_reminder.py` (dirty tree blocks, unpushed blocks, opt-out
   passes, `stop_hook_active` passes), each shown red against the guard removed.
5. Docs, per AGENTS.md's one-source rule: `specs/gcp.md` "How the agent knows" stops
   quoting the file and points at the template; `specs/image-toolsets.md` states the
   fragment rule; `specs/anthropic-cloud.md`'s configuration table; `specs/linux.md`
   (lines 105, 184); `tests/sessions/linux.md`. Grep for "push anything worth
   keeping", "make doctor", "GitHub connector" afterwards.
6. `make pre-commit`; the image build and smoke run in cloud-build on the PR.

Done when the linux and android files hold only the kinds kept above, the PR's gate is
green, and a session test on `linux` shows the new file and notice.
