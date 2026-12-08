# Runner image CLAUDE.md: machine facts only

Status: approved 2026-12-08, built on the branch; awaiting the PR gate. Owner: not needed.
Branch: `claude/charming-rubin-95k8mv`
Handle: harbor
Budget: about $2 for the run (API-equivalent). Spent: none.

## Goal

Every user of a runner reads the image's `~/.claude/CLAUDE.md`, so it holds only what
every user would be worse off without: facts about the machine, and the one operator
rule that guards shared state (the outputs bucket). Workflow preferences (push
discipline, `make doctor` first, `gh` over the GitHub MCP tools, cost estimates
before long work, whether to add cloud credentials) come from each person's own
plugins. The hooks follow the same line: facts into Claude's context, advice only
where it's addressed to the person, and the Stop push reminder stated as fact with a
repo opt-out.

Done when both templates and the kept fragments hold only those kinds of lines, the
hooks behave as below with tests that go red without them, the specs that describe
the file point at it instead of quoting it, and the PR's cloud-build gate is green.

### Decisions (Owner, 2026-12-08)

The test for a line: would every user of this runner, whatever their own workflow,
be worse off without it?

- **Keep, as fact:** disposable container and its disk deleted at the end time or the
  idle release; no root (no-new-privileges), so no `sudo` or `apt-get`, Homebrew is
  the user's; no Docker; scratch on disk, the rest in memory; outputs bucket (30
  days, the `gs://` path is how the user reaches files); datasets read-only;
  `versions.md` and `/agent-toolset-checks`; no gcloud and no cloud credentials in
  the image; `gh` works without signing in through a per-session shim, and a login
  prompt means the shim isn't on PATH.
- **Keep, as operator policy:** the shared-bucket rule (read, write and delete only
  in your own `$AGENT_OUTPUTS` folder unless the user says otherwise), the only guard
  for r1.f25 (gcp.md "Storage"); files over 10 MB worth keeping go to outputs, not
  git.
- **Drop:** "push anything worth keeping" and "commit and push before the session
  ends" (the self-hosted harness prompt and the Stop hook carry it); "check a repo's
  `make doctor` before installing anything"; "use it rather than the GitHub
  connector"; "report that, don't sign in"; "and none should be added" and "deploys
  run in CI" (whether a user adds credentials isn't the image's call); "say whether
  it fits before the end time and what it costs".
- **`gh` and the harness:** the self-hosted harness prompt calls `gh` "this machine's
  own GitHub CLI, with its own sign-in", which is false here (the agent proxy's shim
  at `$CLAUDE_CONFIG_DIR/ccr/bin/gh`, kept first by `profile-gh-shim.sh`). The file
  states what `gh` does and nothing about whether to use it.
- **Toolset fragments** exist only for what `which` and `versions.md` can't tell: a
  trap, a location or variable the model wouldn't guess, or a limit. Keep `python`,
  `node`, `browser`, `display`, `terraform`, `gis`, `gpu`, `3d`, `android`,
  `android-go`. Drop `core`, `go`, `rust`, `jvm`, `native`, `proto`, `android-rust`.
- **Session-start hook:** keep. The `systemMessage` the user sees is unchanged; the
  copy in `additionalContext` becomes facts only, without "Push your work before
  then".
- **Stop push reminder:** keep, reworded as fact plus a default the user can
  override, with an `AGENT_STOP_PUSH_REMINDER=off` opt-out.

Not planned: moving the file to Claude Code's managed policy path
(`/etc/claude-code/CLAUDE.md`). Users bring config through plugins, not `~/.claude`,
so nothing competes for the slot yet. Trigger: a user's setup script or seed writing
`~/.claude/CLAUDE.md`, which would replace the machine facts. Also not planned: a
guard test that fragments carry a gotcha (not mechanically checkable; the rule lives
in `specs/image-toolsets.md`). Agerpoint/agent-images is out of scope: archive it if
it runs no runners, otherwise rebase it onto lolay's `main` as a whole.

## Shape

Creates:
- `tests/unit/test_stop_push_reminder.py`: the hook has no behavior test; the opt-out
  and the new wording need one
Modifies:
- `images/cloud/runner/claude/CLAUDE.md`
- `images/android/files/claude/CLAUDE.md`
- `images/toolsets/terraform/CLAUDE.md`
- `images/cloud/runner/claude/hooks/session-start.sh`
- `images/shared/claude/hooks/stop-push-reminder.sh`
- `tests/unit/test_session_start.py`
- `specs/gcp.md`
- `specs/image-toolsets.md`
- `specs/anthropic-cloud.md`
- `specs/README.md`
Deletes:
- `images/toolsets/{core,go,rust,jvm,native,proto,android-rust}/CLAUDE.md`

## Execution

Recommended: this session, Sonnet high (s1, s3, s4 [exec] are the highest tier). One
repo, one PR, 5 steps in one prospective wave, no [xdeep], fits one context (rule 1,
direct-sized).
Runner-up: this session with subagents, Sonnet high, if s5's doc edits grow past a
handful of paragraphs; they'd go to a Haiku medium subagent.
Chosen: this session (Execute), Sonnet high (2026-12-08)

## Steps

### ✅ m1 - Slim the session CLAUDE.md and its hooks

One PR on `claude/charming-rubin-95k8mv`, `[check]`, no risk tag: the cloud and
Android session files and the two hooks, as decided above.

#### ✅ s1 - [exec] Rewrite both session templates

`images/cloud/runner/claude/CLAUDE.md` becomes:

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

`images/android/files/claude/CLAUDE.md`: drop "so push anything worth keeping", "so
check a repo's `make doctor` before installing anything", "so use it rather than the
GitHub connector", "report that, don't sign in" and "and none should be added. Work
that needs them ... runs in the repo's own CI"; restate `gh` and credentials as in
the cloud file; keep passwordless sudo, `$AGENT_SCRATCH`, and the whole `## Android`
section. Keep `## Tools` ahead of `## Android`: the android smoke greps
`/^## Tools/,/^## Android/`.

Check: `tests/unit/test_write_claude_md.py` (marker in both templates) and
`tests/unit/test_toolset_env.py` pass; `grep -rn "push anything\|make doctor\|GitHub
connector\|none should be added" images/` finds nothing.

#### ✅ s2 - [fast] Drop the inventory-only fragments

Delete `CLAUDE.md` from `core`, `go`, `rust`, `jvm`, `native`, `proto` and
`android-rust` (`write-claude-md.sh` already skips a toolset with none). In
`images/toolsets/terraform/CLAUDE.md`, replace "Offline only:" with "Without cloud
credentials, that's the offline commands:" so it reads as a consequence, not a rule.

Check: `tests/unit/test_write_claude_md.py`, `test_install_toolset.py` and
`test_toolset_env.py` pass.

#### ✅ s3 - [exec] Facts-only session limits in the start hook's context

In `images/cloud/runner/claude/hooks/session-start.sh`, keep `systemMessage` as it is
and replace the context's "Session notice (already shown to the user):" copy with one
line built from the same figures, e.g. "Session limits (the user saw them in the
start-of-session notice): this session costs about $0.38/hour; ends by 2:00 AM PST
at the latest (in 8 h 0 min); is released after 60 minutes with no messages." Each
part appears only when its setting is set, as the notice's do. Update the header
comment.

Check: `tests/unit/test_session_start.py` asserts the limits line (cap, runner
deadline, cost, idle-only) and that the context never contains "Push your work";
shown red against the old hook.

#### ✅ s4 - [exec] Reword the Stop push reminder and add its opt-out

In `images/shared/claude/hooks/stop-push-reminder.sh`:

- Reasons become fact plus default, e.g. "There are uncommitted changes, and this
  disk is deleted when the session ends. Commit and push them unless the user asked
  you not to." and the same shape for unpushed commits and a detached HEAD.
- `AGENT_STOP_PUSH_REMINDER=off` in the environment exits 0 with no output, before
  any git call. Document it in the header: a repo sets it in `.claude/settings.json`
  `env`.
- Confirm that settings `env` reaches hook processes (Claude Code's settings docs, or
  a hook that prints it in this session) and record what you found in the header and
  in `specs/gcp.md`. If it doesn't, stop and report: the opt-out needs another
  channel, which is the Owner's call.

Create `tests/unit/test_stop_push_reminder.py`, following `test_session_start.py`'s
pattern with a throwaway git repo and a bare remote: a dirty tree blocks; an unpushed
commit blocks and names the branch; a detached HEAD blocks; a clean pushed tree
passes; `stop_hook_active` passes; `.claude/` changes alone pass; the opt-out passes
on a dirty tree. Show each guard's test red with the guard removed.

#### ✅ s5 - [fast] Point the specs at the file instead of quoting it

- `specs/gcp.md` "How the agent knows": replace the quoted CLAUDE.md block with a
  line on what the file holds (machine facts and the bucket rule) and a link to
  `images/cloud/runner/claude/CLAUDE.md`; say the context gets the limits as facts.
  "Session notice": the context line, not a copy of the notice. Keep the r1.f25
  guard paragraph, which still names the right file.
- `specs/image-toolsets.md` "The session `CLAUDE.md`": a toolset has a fragment only
  for a trap, a location or a limit; inventory is `versions.md`'s.
- `specs/anthropic-cloud.md` "Claude Code configuration": the `~/.claude/CLAUDE.md`
  row reads "machine facts (no root, storage, the outputs bucket rule)"; the hooks
  row names the Stop reminder's opt-out.
- `specs/README.md`: a row for this spec.
- Grep `specs/ README.md runbooks/ tests/sessions/` for "push anything", "GitHub
  connector", "none should be added" and "make doctor before installing" outside
  `specs/reviews/` and `specs/handoffs/`, and fix what's left.

Check: `make pre-commit` passes; cloud-build's gate on the PR is green; after merge
and deploy, a `linux` session test (`tests/sessions/linux.md`) shows the new file and
context line.
