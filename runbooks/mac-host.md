# Mac host

Build the `agent-macos` image with Packer and run the `mac` runners: a Tart VM per
session on an Apple Silicon Mac, with Xcode, Simulator and an auto-login GUI session so
UI tests run. The design behind it is in [specs/design.md](../specs/design.md);
every target used here is in [Makefile.md](../Makefile.md).

## Requirements

Hosts: Apple Silicon Macs on macOS 27 (Golden Gate). Guests are Golden Gate too.
Up to two macOS VMs run at once per host (Apple's license, enforced by macOS).

| Host role | Needs |
| --- | --- |
| Run host (a Mac with a display, logged in) | `tart`, `make`, `triage`, the macOS Keychain, Claude Code (`claude-code@latest` cask) for the orchestrator |
| Build host | `tart`, `make`, `triage`, `packer`, `python3`, `shellcheck`, `shfmt` |

`make doctor` (run host) and `make doctor MODE=build` check all of this with
[triage](https://github.com/lolay/triage) ([triage.yaml](../triage.yaml)) and print the
command that fixes each missing piece. Versions, and where each is set, are in
[docs/versions.md](../docs/versions.md).

## Build (build host)

```fish
# Third-party taps must be trusted: naming a formula trusts only that formula,
# and Tart's softnet dependency comes from the same tap.
brew tap openai/tools && brew tap lolay/tap && brew trust openai/tools lolay/tap
brew install openai/tools/tart hashicorp/tap/packer lolay/tap/triage shellcheck shfmt
make init                  # plugin install, creates .env
$EDITOR .env               # optional: REGISTRY for make publish
make doctor MODE=build
make build
make publish CONFIRM_PUBLISH=1   # optional: push to a private registry
```

## Run (run host)

```fish
brew tap openai/tools && brew tap lolay/tap && brew trust openai/tools lolay/tap
brew install openai/tools/tart lolay/tap/triage
brew install --cask claude-code@latest
make init && $EDITOR .env            # IMAGE_REF, RUNNER_MAX, RUNNER_MIN_IDLE
make doctor                          # triage: what's missing and how to fix it

# The environment key from claude.ai's Cloud environments page. It stays in the
# host Keychain; VMs only ever get a single-use work order.
make secret-set NAME=claude-environment-secret

cp vms/example-claude.env vms/runner.env              # non-secret settings for every runner VM
make runner-run                                       # try it in the foreground
make runner-install                                   # keep it running as a host LaunchAgent
make runner-status
```

Every session gets a fresh VM, like a GitHub Actions runner. Claude's orchestrator
(`claude self-hosted-runner orchestrator`) runs on the host and calls
[`hooks/spawn-runner`](../hooks/spawn-runner) whenever a session is queued, and to keep
`RUNNER_MIN_IDLE` (default 1) standby VMs booted and registered so a new session starts
at once. Each VM clones the image, registers with a single-use work order, serves one
session, powers off, and is deleted. A session can `brew install` whatever its repo
needs without affecting the next one. Up to `RUNNER_MAX` (default 2, Apple's limit)
VMs, named `runner-1`, `runner-2`; each needs `VM_MEMORY_GB` (default 12) free.

### After a host restart

`runner-install` starts the orchestrator whenever the host user logs in. After the
host restarts, pick one:

| Option | After a restart | Use it for |
| --- | --- | --- |
| **Log in each time** (FileVault on) | Runners start once you enter your password at the startup screen, which unlocks the disk and logs you in. For planned restarts, `sudo fdesetup authrestart` skips that once | Laptops, or any Mac that isn't physically secure |
| **Automatic login** (FileVault off) | Runners come back on their own, even after a power cut. Turn FileVault off (System Settings → Privacy & Security → FileVault, or `sudo fdesetup disable`), then set System Settings → Users & Groups → Automatically log in as | A dedicated Mac in a locked space |

macOS won't turn on automatic login while FileVault is on. Either way, the orchestrator
runs as whoever logs in, so a dedicated runner account must be the one that logs in.
This is only about the host: VM disks are separate and always boot straight to the
base image's `admin` user.

### Over SSH

Over SSH, the login keychain stays locked even while you're logged in at the Mac, so
the scripts can't read the environment secret. Unlock it for the SSH session first:
`security unlock-keychain ~/Library/Keychains/login.keychain-db`. The LaunchAgent itself
runs in the GUI session and needs nothing extra. `make doctor` reports a locked keychain
apart from a missing secret.

### Quarantine

Each `brew upgrade` leaves a quarantined `claude`, and Gatekeeper's "downloaded from the
Internet" prompt would block a launch nobody is at the screen for. The orchestrator
clears the quarantine whenever it starts, after checking that `claude` is signed by
Anthropic's Developer ID (`images/shared/clear-quarantine.sh`, which each macOS VM runs
too).

### Stopping and debug VMs

Runner VMs outlive an orchestrator restart; `make runner-stop` deletes them (their
sessions requeue), and `make runner-uninstall` stops everything (see
[rebuild.md](rebuild.md)). `make vm-create` / `vm-up` still give you a persistent VM for
debugging, under any name except `runner-N`. It registers with its own key, from a
separate environment in claude.ai (`make secret-set NAME=claude-environment-secret
VM=<vm>`): the orchestrator's key never enters a VM, where any session could read it.
