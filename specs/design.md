# Design

## 1. Goal

Mac build capacity for coding agents that the vendor's service dispatches work to.
Nobody works inside these VMs, even over SSH. The image supplies Xcode, Simulator, and
a logged-in GUI session; the vendor's runner supplies the work.

A Linux host does the same for Android: an x86_64 box whose VMs carry the Android SDK
and an emulator that runs inside the session's own VM on nested KVM. Everything below
is the Mac design; [linux.md](linux.md) covers where the Linux side differs, and the
two share the guest runner files in `images/shared`.

### Track the latest; pin only on breakage

This is an informal development environment. Everything in it follows the newest
release by default, the way `claude-code@latest` does. Staying current matters more
than stability here, so breakage from a new release is something to see and fix, not
something to avoid by pinning.

| What | How it stays current |
| --- | --- |
| Base image | `make build` pulls the newest Xcode image for the host's macOS |
| Homebrew packages (`images/macos/Brewfile`) | No versions in the Brewfile; each `make build` installs the current release |
| Claude Code | The `claude-code@latest` cask, upgraded by the runner at every VM start |
| Anything a session installs | Whatever Homebrew has that day, discarded with the VM |

Everything except Claude Code moves only when the image is rebuilt, so rebuild
regularly. It's safe while runners are up: Packer builds `agent-macos-next`, and only a
finished build is swapped into `agent-macos`, which new runner VMs then clone on their
own.

When a release does break something, pin just that one thing: a versioned formula or a
base image digest, with a comment saying why and linking the upstream issue. Remove
the pin once upstream is fixed. The version table in [docs/versions.md](../docs/versions.md)
records what was current at the last lookup; it doesn't pin anything.

On the GCP runners, "latest" is recorded and gated rather than taken on faith
([gcp.md](gcp.md), m4 and m5). From m4, every image carries a versions report
(`/etc/agent-images/versions.md`: Claude, each toolset, all of Homebrew, apt) that
also lands in its deploy's summary and a 90-day artifact (android's too, downloaded
from its Packer build VM), and each toolset's functional smoke test
(`smoke.sh`) must pass before an image is promoted. From m5, a lock in git records
what each type is built from, and a bot's pull request moves it when upstream does,
merging only on a green build and smoke. Homebrew stays unpinned there too: the lock
records its versions and a change triggers a build, but a build installs whatever is
current.

The CI gate is the exception. GitHub Actions are pinned to full commit SHAs, with the
release tag in a comment: a tag can be moved, and the deploy jobs run these actions
holding the production identity. Renovate (`.github/renovate.json`) bumps them in one
weekly pull request that merges once CI passes; majors wait for review. The tools CI
installs (Packer, shellcheck, shfmt) are pinned the same way: one version each in
`scripts/ci/tools.env`, which every workflow reads and Renovate bumps in its own weekly
pull request, so a failing `make ci` points at a change in this repo rather than a
tool update, and two workflows can't lint or validate the same files at different
versions. shellcheck and shfmt come from their projects' releases
(`scripts/ci/install-lint-tools.sh`), not Ubuntu's or Homebrew's, since ci.yml runs on
macOS and cloud-build on Ubuntu. A template's `required_version` is its floor, and
CI's Packer must meet it.

## 2. Constraints

| Constraint | Consequence |
| --- | --- |
| Two running macOS guests per host (Apple license, enforced by Virtualization.framework) | Scale with more hosts, not more VMs |
| Simulator and UI tests need a GUI login session | One auto-login user per VM; the runner is a LaunchAgent in that session |
| Guest macOS can't be newer than the host | Hosts and guests on Golden Gate |
| Cirrus base images log `admin` in automatically, with Homebrew, sudo, and Xcode set up for it | The guest user is `admin`; a separate user would have to redo all of that (and lost Homebrew's trust store) |
| Hosted GitHub macOS runners can't nest VMs | CI lints and validates; images build on a Mac |
| `/workspace` can't be created on macOS's read-only system volume | Claude's `--base-dir` is `~/workspace` |
| macOS guests can't nest a hypervisor (on any chip), and Google ships no Linux arm64 emulator | Android emulator work runs on an x86_64 Linux host with nested KVM ([linux.md](linux.md)) |

## 3. Decisions

| Decision | Why |
| --- | --- |
| Runner model only; no Remote Control | Headless, no interactive login, fits dispatch from the vendor's UI |
| Claude only for now | The only runner that gives a clean VM per session without an Enterprise plan; Cursor is documented in [cursor.md](cursor.md) |
| One runner, one simulator per VM | Keeps sizing predictable: ~12 GB per VM |
| The base image tracks the latest, like the Claude CLI | Newest Xcode image for the host's macOS, pulled every build; breakage is fixed as it comes rather than avoided by pinning |
| Ephemeral VMs: one session per clone | A session can `brew install` or decrypt secrets without affecting the next, like a GitHub Actions runner |
| The image guarantees the iOS and watchOS SDKs and simulator runtimes | The SDKs ship inside Xcode, but a runtime is a separate download that a base image may lack, so `ensure-xcode.sh` downloads a missing one and fails the build if it can't. A missing iPhone or Apple Watch device is created at build and at runner start, and a failure there only warns. The platform list is in `agent-ensure-simulator.sh`, which `ensure-xcode.sh` reads. The base image's tvOS and visionOS come along unchecked |
| The iPhone and Apple Watch simulators aren't paired | `xcodebuild` tests a watch app on an unpaired watch, even one with an iOS companion; only a test of the two apps talking to each other needs `simctl pair` |
| One image; runner chosen at configure time | The Xcode image is ~150 GB; variants would differ by almost nothing |
| Secrets in the host Keychain, pushed over `tart exec` stdin | Never in the repo, the image, or a process list |
| Sessions push their work before an early end | `--push-outcome-on-release` plus a Stop hook in the image's `~/.claude` that asks Claude to commit and push; a fresh VM per session otherwise loses unpushed work |
| Git proxy watchdog, log-only at first | [anthropics/claude-code#96856](https://github.com/anthropics/claude-code/issues/96856) breaks git for the rest of a session; `WATCHDOG_ACTION=terminate` requeues it onto a fresh VM once detection is proven |
| No secrets for sessions | Parity with Anthropic-hosted environments; secret-needing work stays in GitHub Actions ([secrets.md](secrets.md)) |
| The guest user (`admin`) owns Homebrew; runner CLIs are casks | The base image's own setup; sessions can `brew install` what a project needs |
| The runner upgrades its own cask at start | Rebuilds would otherwise be weekly; each `AGENT` upgrades only its own CLI |
| The guest user is root in its VM (the base image's passwordless sudo) | Sessions can run installers that need root, and the host sets the hostname over `tart exec`. The blast radius is one session's throwaway VM |
| SSH (`admin`/`admin`) is for the build only | Packer provisions over it, and the template's last step disables Remote Login (`launchctl disable system/com.openssh.sshd`) for every later boot; at runtime the host reaches a VM only with `tart exec`, through Tart's guest agent. To debug a VM over SSH, turn it back on from the host: `tart exec <vm> sudo launchctl enable system/com.openssh.sshd`, then `tart exec <vm> sudo launchctl bootstrap system /System/Library/LaunchDaemons/ssh.plist` |
| Privacy permissions are pre-granted to `/bin/zsh` (`grant-privacy.sh`) | UI testing needs Screen Recording, Accessibility, synthetic input, and Automation, and nobody is at a VM's screen to answer a consent dialog; one unanswered prompt blocks every later request. The runner LaunchAgent starts `/bin/zsh`, which macOS then holds responsible for every session command. So any session code can record the screen and drive the UI of its own throwaway VM. Automation covers System Events (menu bar, Dock), the Dock, Simulator, Xcode, Finder, Safari, and Terminal; another target still prompts until it's added |
| Stored login-items announcements are cleared at the end of the build | "Multiple Extensions Added" and "zsh can run in the background" are alerts stored during the build; Notification Center shows them again at every login until dismissed, so every VM would start with them over its UI. `clear-notifications.sh` deletes only that sender's records; app notifications are untouched. The sender itself can't be silenced on macOS 27 (it ignores and resets its per-app notification settings, and disabling its agents doesn't stop it), so a session that adds a background item still sees one live announcement |
| Host scripts act in the guest as the guest user | `tart exec` runs in the logged-in GUI session, which automatic login makes `admin`'s; only the hostname needs `sudo` |
| On Linux the guest user is the cloud image's `ubuntu` | The same reasoning as `admin`: cloud-init gives it passwordless sudo, so a separate user would redo and fight that in every clone ([linux.md](linux.md)) |
| File ownership isn't an isolation boundary | Sessions run as `admin`, which owns its home and Homebrew and has sudo; the fresh clone per session is the reset |
| Claude's orchestrator starts VMs, not our own loop | The environment secret stays on the host; VMs boot per session plus `RUNNER_MIN_IDLE` standby; the hook is ~100 lines of shell |
| Runners start at host login | Hosts are Macs with a display. After a restart, either log in each time (FileVault on) or use automatic login (FileVault off); macOS allows automatic login only without FileVault |
| Android on a Linux host, one LXD VM per session | The emulator stays inside the session's VM with nested KVM; LXD is Tart's counterpart (ephemeral copy-on-write clones, `lxc exec`, image publish) and Ubuntu's first-party VM manager ([linux.md](linux.md)) |
| Linux host scripts mirror the macOS ones | Same contracts and file layout; merged into one platform layer only after both hosts have run on hardware |
| A host runner for what a VM can't do | Apple Intelligence isn't available in a macOS guest. One `claude self-hosted-runner` on the Mac itself, as the logged-in user ([runbooks/host-runner.md](../runbooks/host-runner.md)) |
| The host runner skips the orchestrator | The orchestrator keeps the secret out of a VM and starts one per session; on the host there's no VM, and a session running as the host user can read the Keychain anyway. The script reruns `claude.sh` after each session; `--remove-session-state` is the cleanup |
| The host runner runs as the logged-in user, without the git proxy | A second macOS user is a hassle and may not get Apple Intelligence; the git proxy and `--configure-git` would rewrite that user's `~/.gitconfig`, so sessions use the user's own git and SSH keys. Its own environment and secret, and always `--lock-to-account` (the email of the account its Claude config directory is logged in to: `~/.claude` unless `HOST_CLAUDE_CONFIG_DIR` or `CLAUDE_CONFIG_DIR` says otherwise): whoever can pick the environment in claude.ai gets a shell as that user |
| The host runner's environment comes from the login shell in a chosen directory | Sessions get the same tools and per-directory context (fish markers, `loadenv`) as a shell there. run and the LaunchAgent both start from launchd's minimal environment, so the two match |
| The guest runner files are shared | `images/shared` (runner, Claude runner script, watchdog, Stop hook) goes into both images, so session behavior matches |

## 4. How a runner runs

On the host, `scripts/orchestrator-run.sh` (a LaunchAgent via `make runner-install`)
puts the Keychain's environment secret in `SELF_HOSTED_RUNNER_ENVIRONMENT_SECRET` and
execs `claude self-hosted-runner orchestrator --hooks-dir hooks --min-idle
$RUNNER_MIN_IDLE --hook-concurrency 1 --expected-spawn-seconds 300`. For each queued
session, and each missing standby runner, the orchestrator runs `hooks/spawn-runner`:

1. Exit 0 if this `CLAUDE_RUNNER_ORDER_ID` already has a VM (redelivery).
2. Claim the first free `runner-1..runner-$RUNNER_MAX` with `mkdir build/runners/<vm>`;
   none free exits 1, so the session waits in Anthropic's queue and is re-offered.
3. Copy the work order (mode 600), submit `scripts/runner-once.sh <vm>` as launchd job
   `com.agent-images.<vm>`, and return. Any unexpected failure releases the claim and
   exits 1; exit 2 (don't retry) is only for a broken setup: a missing
   `vms/runner.env`, or a `CLAUDE_RUNNER_WORK_ORDER_FILE` or `CLAUDE_RUNNER_ORDER_ID`
   the orchestrator didn't set (`require` in `hooks/lib.sh`, shared with the Linux and
   GCP hooks, r1.f22).

`runner-once.sh` clones the image, starts it, runs `EPHEMERAL=true
ENVIRONMENT_SECRET_FILE=<work order> vm-configure --config vms/runner.env <vm>`, deletes
the work order, streams the guest's runner and watchdog logs to
`build/logs/<vm>.guest.{out,err}` (they'd otherwise die with the VM), waits for the guest to
power off, then deletes the VM and the claim.
SIGTERM (`runner-stop`, `runner-uninstall`) does the same early. At startup the
orchestrator script reclaims claims whose job died (a host crash).

The environment secret never enters a VM. Each VM registers with a single-use work
order that's spent at registration, so a session that reads it gets nothing usable. A
debug VM (`make vm-up`) takes its own Keychain item, a separate environment's key;
`vm-configure` has no fallback to the orchestrator's and refuses a copy of it.

In the guest:

1. Boot → `admin` logs in automatically → LaunchAgent `com.agent-images.runner` loads.
2. launchd runs `~/bin/agent-runner` through `zsh -l`, so `PATH` comes from
   `~/.zprofile` (`brew shellenv`, then `~/bin`). It reads `~/.config/agent-runner/runner.env`. If it's
   missing, it exits and launchd waits for the file (`KeepAlive` / `PathState`).
3. It execs `~/bin/agent-runner-<AGENT>`, which runs `brew upgrade --cask` for its
   own CLI (`claude-code@latest`), makes sure the user has an iPhone and an Apple Watch
   simulator (`agent-ensure-simulator`; devices are per user, and this is the first moment the
   GUI session exists), and then starts the runner.
4. The runner exits (Claude exits after every session by default). With
   `EPHEMERAL=true`, `agent-runner` then runs `sudo -n /sbin/shutdown -h now` (the
   base image gives `admin` passwordless sudo). Without it (a persistent
   VM from `make vm-up`), launchd restarts the runner, throttled to one start per 30 s.

Alongside, LaunchAgent `com.agent-images.watchdog` runs `~/bin/agent-runner-watchdog`
every 30 s. It reads each session's git proxy port from
`~/workspace/_sessions/<id>.gitconfig`. When that port refuses, it asks every loopback
listener for `/__agentproxy/status` and, if one is a live relay signing with the
session's `sslCAInfo`, writes that relay's port back into the gitconfig, the README and
the `gh` shim: a nested `claude` (`claude plugin validate`, `claude mcp list`) rewrites
them to its own short-lived relay (anthropics/claude-code#96856) while the session's
relay stays up. With no live relay, two refusals in a row mean the session's relay is
gone. It logs to `~/Library/Logs/agent-runner-watchdog.{out,err}`, and with
`WATCHDOG_ACTION=terminate` sends the runner SIGTERM so the session requeues.

| File in the guest | Written by | Mode |
| --- | --- | --- |
| `~/.config/agent-runner/runner.env` | `vm-configure` from `vms/runner.env` (`vms/<vm>.env` for a debug VM) | 600 |
| `~/.claude-runner/environment-secret` | `vm-configure`: the work order (runner VMs), or the debug VM's own Keychain item (account `<vm>`, a separate environment's key; never `default`, the orchestrator's) | 600 |

`runner.env` is written last, so launchd never starts a runner with missing secrets.

## 5. Runners

**Claude**: `claude self-hosted-runner --environment-secret-file … --client-label
<host>-<vm> --base-dir ~/workspace --capacity 1 --remove-session-state
--confine-repo-settings enforce`, plus by default `--use-anthropic-git-proxy`
(Anthropic-managed git auth; it replaces the guest user's `~/.gitconfig`; fine, since each VM serves one session),
`--configure-git` (git identity and Anthropic commit signing; the image has none),
`--push-outcome-on-release` only without the git proxy (its release-time push needs git
credentials on the VM, and the proxy setup has none; the Stop hook covers that case), `--release-idle-session-min 60` (an idle session gives
its VM back and resumes on a fresh one), and `--kill-session-after-min 480`; and
`--lock-to-account` if set. Each is a setting in `vms/runner.env`. The label, which is
also the guest's hostname, is `RUNNER_LABEL_PREFIX` (default the host's
`LocalHostName`) plus the VM name. `--environment-secret-file` holds the
orchestrator's work order on runner VMs, a separate environment's key on debug VMs.
`/healthz` on port 8080 in the guest. The LaunchAgent writes the runner's stdout to
`~/Library/Logs/agent-runner.out` and stderr to `.err`, and gives it 120 s to drain on
stop; in ephemeral mode `agent-runner` forwards SIGTERM to it.

**Cursor**: not implemented; see [cursor.md](cursor.md).

## 6. Vendor landscape (2026-09-28)

| Agent | Cloud hosted | Self-hosted runner | GitHub Action | Mac |
| --- | --- | --- | --- | --- |
| Claude | Yes | Strong | Yes | Self-hosted, Actions |
| Cursor | Yes | My Machines (long-lived, per repo); Team Pools (Enterprise) | No official Action | Self-hosted ([cursor.md](cursor.md)) |
| Copilot | Yes | Strong | Yes | None (Linux/Windows runners only) |
| Codex | Yes | Experimental | Yes | Actions |
| Gemini | Yes (Jules) | None | Yes | Actions |
| OpenCode | No | None | Yes | Actions |

A GitHub Actions self-hosted runner mode would cover Codex, Gemini, and OpenCode; not
built yet.

## 7. Open items

Verified on the first builds and boots (2026-09-29, Xcode 27.0 base image): `brew
bundle` including casks; automatic login, which also decides who `tart exec` runs as
(so the guest user is the base image's `admin`); `ensure-xcode.sh` end to end
(it set Automation Mode itself then; since macOS 27.3 `automationmodetool` refuses root
and needs the GUI session, so it checks that the base image set it); `simctl` at build
time (5 iPhone simulators); the runner starting with every flag, including bare
`--remove-session-state`, and asking for a stop budget of 110 s (the plist gives 120 s).

Verified on the first real session (2026-09-29, `make runner-run` on a MacBook): the
orchestrator reads the environment ID from the environment key (a key cut off at 128
characters fails; `make secret-set` now stores keys whole); a standby VM registered
with a work order 43 s after the spawn request and picked up the next session; the
orchestrator spawned a new standby as soon as it did; the repo cloned through the git
proxy; the Stop hook reached the session (2 files seeded from `~/.claude`); the
watchdog's inputs exist in a live session (`_sessions/<id>.gitconfig` naming a live
relay port) and the `pkill` pattern matches; deleting the session completed it, and
the runner deregistered, the VM powered off and was deleted. Tart before 2.39 can't
`tart get`/`list` a running VM with an ASIF disk (openai/tart#1344), so `vm_exists`
checks Tart's VM directory instead.

Verified on a second host (hangar): `make runner-install` runs the orchestrator as a
LaunchAgent, and its `spawn-runner` hook submits runner VM jobs from there.

Verified in clones of the 27.2 base image (2026-12-28): it already has the watchOS SDKs,
a runtime and five watch simulators, and `ensure-xcode.sh` changes nothing; with the
runtime deleted, it downloads watchOS (82 s); with no watch device,
`agent-ensure-simulator` creates one, and on it, unpaired, a watch app with an iOS
companion builds and passes a unit and a UI test.

Still to check:

| Item | Why |
| --- | --- |
| The 27.3 base image's simulator runtimes, and a `make build` on it | The watchOS check above ran on 27.2, over `tart exec` rather than Packer's SSH; a 27.3 build logged "no iOS simulator runtime", which may have been a false miss |
| macOS UI tests run without prompts (automation mode, `_developer`) | Checked at build: automation mode needs no authentication, the user is in `_developer`, developer mode is on; a real UI test hasn't run yet |
| The watchdog acts on a real broken relay (`WATCHDOG_ACTION=terminate`) and the session resumes on the standby | Detection and the `pkill` pattern are verified; a real #96856 failure hasn't happened yet |
| The Stop hook's nudge actually gets Claude to push before a turn ends | The hook reaches sessions; its effect on a session with unpushed work is untested |
| Idle release after `CLAUDE_RELEASE_IDLE_SESSION_MIN` resumes the session on a fresh VM | The test session was deleted rather than left idle |
| The host runner on hardware | Apple Intelligence (Foundation Models) from a LaunchAgent session; `launchctl bootstrap gui/<uid>` from an SSH session; fish applying the context in `fish -l -c` (verified with fish 3.7 on Linux, not on a Mac); the runner handing its environment to sessions |
| The Linux host's open items | Nested KVM in an LXD VM, ephemeral VM deletion, and the rest in [linux.md](linux.md#open-items) |

