# Makefile Reference

The [`Makefile`](./Makefile) is the single source of truth for building the agent image
and running VMs cloned from it. Run `make help` for the quick target list; this file is
the narrative reference.

The same verbs work on both kinds of host. On a Linux host (the Linux runner image, see
[specs/linux.md](specs/linux.md)), `init`, `doctor`, `build`, `runner-*`, and
`secret-set` run the Linux side, and `host-setup` prepares the host; see
[Linux host](#linux-host). The Tart targets (`image-*`, `vm-*`, `publish`) are macOS only.

## Target overview

```mermaid
graph LR
    init --> doctor
    build --> publish
    image-pull --> runner-run
    secret-set --> runner-run
    runner-run --> runner-install --> runner-status
    runner-install --> runner-stop
    runner-install --> runner-uninstall
    secret-set --> host-runner-run
    host-runner-run --> host-runner-install --> host-runner-status
    host-runner-install --> host-runner-uninstall
    image-pull --> vm-create --> vm-up
    vm-up --> vm-status
    ci -.-> lint
    ci -.-> test
```

`runner-run` and `runner-install` are the normal way to run VMs: Claude's
orchestrator boots a fresh VM per session. `host-runner-run` and
`host-runner-install` run one runner on the Mac itself instead, with no image. `vm-up` (`vm-start` followed by `vm-configure`) gives a persistent VM for
debugging. Dotted arrows are independent gates.

## Variables

| Variable | Default | Used by |
| --- | --- | --- |
| `VM` | none (required) | all `vm-*` (`vm-create` refuses `runner-N`), optional for `secret-set` |
| `IMAGE_REF` | `agent-macos` (Linux: `agent-android`), from `.env` | `image-pull`, `vm-create`, runner VMs |
| `RUNNER_MAX` / `RUNNER_MIN_IDLE` | `2` / `1` (from `.env`) | Runner VMs at most / kept booted as standby |
| `RUNNER_SPAWN_SECONDS` | `300` | The orchestrator's `--expected-spawn-seconds` lease |
| `ORCHESTRATOR_HEALTH_PORT` | `8080` | The orchestrator's `/healthz` on the host |
| `RUNNER_LABEL_PREFIX` | this Mac's `LocalHostName` | Runner label and guest hostname: `<prefix>-<vm>`; the host runner's label is `<prefix>-host` |
| `VM_BOOT_TIMEOUT` | `300` | Seconds `vm-configure` waits for the guest agent |
| `VM_CPU` / `VM_MEMORY_GB` | `4` / `12` (Linux: `6` / `24`) | runner VMs, `vm-create` |
| `DIR` | where make started (`$(PWD)`, which `make -C` keeps) | `host-runner-run`, `host-runner-install`: the context directory |
| `HOST_RUNNER_HEALTH_PORT` | `8081` | The host runner's `/healthz` |
| `HOST_CLAUDE_CONFIG_DIR` | `CLAUDE_CONFIG_DIR`, else `~/.claude` | The host runner's Claude config directory (session config, lock account); `~/` or an absolute path. Read at `host-runner-run`/`-install` time from the command line or `.env` |
| `HOST_RUNNER_SHELL` | your login shell | The shell that sets up the host runner's environment |
| `MODE` | `run` | `doctor`: `run` or `build`; in a cloud session, `doctor`, `ci`/`pre-commit` and `cloud-lint`: `run` or `android` |
| `NAME` | none | `secret-set`: `claude-environment-secret` |
| `LOG_LINES` | `100` | `vm-logs` |
| `REGISTRY` | from `.env` | `publish` |
| `PKR_VAR_base_image` | `ghcr.io/cirruslabs/macos-$(MACOS_CODENAME)-xcode:latest` | `build`, `test`; the codename comes from the host's macOS major version (`MACOS_CODENAME_<major>`); set it in `.env` to override |

Linux hosts only, from `.env` (see `.env.linux.example`):

| Variable | Default | Used by |
| --- | --- | --- |
| `LINUX_BASE_IMAGE` | `ubuntu:24.04` | `build`: the LXD image the build VM starts from |
| `BUILD_CPU` / `BUILD_MEMORY_GB` / `BUILD_DISK_GB` | `8` / `16` / `64` | `build`: the build VM |
| `ALLOW_STDERR` | unset | `build` (Linux), for one build (`ALLOW_STDERR=1 make build`): `1` publishes an image whose provisioners wrote stderr. `make build` refuses it when `.env` assigns it in any form (make's `origin`), since make exports `.env` to every target |
| `LXD_DOWN_LIMIT_MIN` | `1440` | Linux `runner-once`: minutes it waits on an LXD that doesn't answer before giving up and leaving the claim to the next reclaim |
| `LXD_POOL_GB` | 70% of the free space on `/` | `host-setup`: the ZFS pool (a sparse file) |

## Targets

### Develop

| Target | Description |
| --- | --- |
| `help` | List targets (default goal) |
| `init` | Creates `.env` from `.env.example` (Linux: `.env.linux.example`); runs `packer init` when Packer is installed |
| `doctor` | `triage` against `triage.yaml` for `MODE` (`run` or `build`). Read-only |
| `build` | `tart pull` the base image, `packer build` into `agent-macos-next`, then swap it into `agent-macos` so runner VMs never clone a half-built image. Deletes an `agent-macos-next` an unfinished build left, and stops if that VM is running |
| `lint` | `packer fmt -check`, `shellcheck`, `shfmt -d`, `plutil -lint` |
| `format` | `packer fmt`, `shfmt -w` |
| `test` | `packer validate`, then `scripts/ci/bash32-check.sh`: parses the host scripts, refuses bash 4 builtins in them, and runs `changed-targets.sh` and the GCP env-file check under `/bin/bash` (3.2 on macOS, which `cloud-test`'s bash 5 hides) |
| `ci` / `pre-commit` | `lint` + `test`, what CI runs. In a cloud session (`AGENT_TYPE` set), `cloud-lint` + `cloud-test` with `MODE` passed through (`MODE=android` adds the android template): the parts of `cloud-build.yml` a session can run (no Docker, so no image builds). Matches `make doctor` for the same `MODE` |
| `clean` | Removes `build/logs/`. Leaves `build/runners/`, where live runner VMs hold their names |

### Runners

| Target | Description |
| --- | --- |
| `runner-run` | `scripts/orchestrator-run.sh` in the foreground: Keychain secret into the environment, then `claude self-hosted-runner orchestrator --hooks-dir hooks`. Runner VMs outlive Ctrl-C |
| `runner-install` | `scripts/orchestrator-service.sh install`: host LaunchAgent `com.agent-images.orchestrator`; logs in `build/logs/orchestrator.{out,err}`. Over SSH, run `security unlock-keychain ~/Library/Keychains/login.keychain-db` first. The install and every orchestrator start clear Homebrew's quarantine on a `claude` signed by Anthropic (`images/shared/clear-quarantine.sh`, which the macOS guest runs too) |
| `runner-uninstall` | Boots out the orchestrator, then stops and deletes every runner VM |
| `runner-stop` | Stops and deletes every runner VM (sessions requeue); a running orchestrator boots replacements |
| `runner-status` | Orchestrator state, its `/healthz` body and log tail, then `vm-status` for each runner VM |

Each runner VM is its own launchd job, `com.agent-images.runner-N`, running
`scripts/runner-once.sh`. Claims live in `build/runners/runner-N/`. Logs, all on the
host so they outlive the VM:

Every LaunchAgent and job writes stdout to `.out` and stderr to `.err`.

| Logs (`.out` / `.err`) | What |
| --- | --- |
| `build/logs/orchestrator` | The orchestrator and every `spawn-runner` run |
| `build/logs/runner-N.runner` | `runner-once`: clone, configure, wait, delete |
| `build/logs/runner-N.guest` | The VM's `agent-runner` (the self-hosted runner and `brew upgrade`) and watchdog output, streamed while it runs; a `=== time runner-N order … ===` header per VM |
| `build/logs/runner-N.tart` | `tart run` output |

### Host runner (this Mac itself, no VM)

| Target | Description |
| --- | --- |
| `host-runner-run` | `scripts/host-runner-service.sh run`: from launchd's minimal environment, `cd $(DIR)`, start your login shell there, and run `scripts/host-runner-run.sh` in the foreground. It reads the secret (Keychain account `host-<context>`, else `host`), locks to the email of the Claude config directory's account, and runs `images/shared/runners/claude.sh` again after every session. Refuses when the LaunchAgent is installed |
| `host-runner-install` | The same command as LaunchAgent `com.agent-images.host-runner` (`KeepAlive`): starts at once in the GUI session and at every login. Runs `host-runner-run.sh --check` first, which fails on a missing secret but not on a keychain locked over SSH |
| `host-runner-uninstall` | Boots out the LaunchAgent, waits up to 130 s for the runner to drain (its LaunchAgent's 120 s stop budget, `RUNNER_DRAIN_SEC` in `scripts/lib.sh`, plus a margin), removes the plist |
| `host-runner-status` | LaunchAgent state, the running runner's context, `/healthz`, log tail |

A running host runner holds `build/host-runner/` (its PID and a summary of its
context), which keeps a second one from starting. LaunchAgent logs:
`build/logs/host-runner.{out,err}`.

### VMs (manual, persistent; for debugging)

| Target | Description |
| --- | --- |
| `image-pull` | `tart pull $(IMAGE_REF)` on run hosts |
| `image-prune` | `tart prune --entries caches --space-budget $(TART_CACHE_GB)` (default 200 GB). Each newer base image `make build` pulls adds ~80 GB to the cache; this drops the least recently used |
| `vm-create` | `tart clone` then `tart set --cpu --memory` |
| `vm-start` | `tart run --no-graphics` in the background; log in `build/logs/` |
| `vm-configure` | `scripts/vm-configure.sh`: hostname, secrets, `runner.env`, runner restart. Idempotent. The VM's own Keychain item (`make secret-set NAME=claude-environment-secret VM=<vm>`, a separate environment's key) is required; it never falls back to `default`, the orchestrator's, and refuses a copy of it and the host keys' account names as VM names (`orchestrator`, `default`, `host`, `host-*`) |
| `vm-up` | `vm-start` + `vm-configure` |
| `vm-stop` / `vm-delete` | `tart stop`; `tart delete` after stopping |
| `vm-status` | `scripts/vm-status.sh`: runner, process, Claude `/healthz`, last log lines |
| `vm-logs` | Tails a running guest's `~/Library/Logs/agent-runner.out` and `.err` |
| `vm-versions` | macOS, Xcode and its developer dir, every available simulator runtime, the guest user's iPhone and Apple Watch simulator counts, and Claude Code in the guest |
| `vm-list` | `tart list` |
| `secret-set` | `scripts/secret-set.sh`: stores service `agent-images.<NAME>`, account `<VM>` or `default` (the host runner reads `host-<context>` or `host`). Prompts (hidden) or reads a pipe (`pbpaste \| make secret-set NAME=…`); sends the value to `security -i` over stdin (the `-w` prompt truncates at 128 characters) and checks it round-trips |

### Release / Danger

| Target | Description |
| --- | --- |
| `bump` | Bumps `version.txt`; `LEVEL=patch\|minor\|major` |
| `publish` | `tart push` to `$(REGISTRY)/agent-macos:v$(VERSION)`. Requires `CONFIRM_PUBLISH=1` |

## `make doctor`

Runs [triage](https://github.com/lolay/triage) against [`triage.yaml`](triage.yaml):
`MODE=run` (the default) uses its `default` profile, `MODE=build` its `build` profile,
and both extend a shared `host` profile. If `triage` itself is missing, `doctor` prints
`brew tap lolay/tap && brew trust lolay/tap && brew install lolay/tap/triage`. It's read-only, exits non-zero when a required
check fails, and prints the command that fixes each one, including Tart's tap-trust
step. It passes `--var image_ref=$(IMAGE_REF)` so the image check follows `.env`.

| Profile | Checks |
| --- | --- |
| `host` | Apple Silicon, `make`, `tart` ≥ 2.38, `security`, `.env` |
| `default` (run host) | `claude` (and, as a warning, that Homebrew's quarantine is off it), `vms/runner.env`, the Keychain environment secret, a login keychain this session can read (it stays locked over SSH), the `IMAGE_REF` image; as warnings, that the host never sleeps (`pmset` `sleep 0`) and restarts after a power cut (`autorestart 1`); FileVault state (info only) |
| `build` | `packer` (its floor is `required_version` in `images/macos/plugins.pkr.hcl`, which `make init` enforces), the Packer Tart plugin, `python3`, `shellcheck`, `shfmt`, `plutil` |
| `session` (a cloud runner session, where `AGENT_TYPE` is set) | `shellcheck`, `shfmt`, `go`, `python3`: what the session gate, `cloud-lint` and `cloud-test`, needs, and nothing more, so it passes on the linux image |
| `session-android` (a session, `MODE=android`) | `session` plus `packer`, for `cloud-lint MODE=android` |
| `linux` (Linux host) | x86_64, VT-x/AMD-V, nested KVM, `make`, `.env`, `lxc`, a ZFS storage pool, the `IMAGE_REF` image, `claude`, `vms/runner.env`, the environment secret file, lingering |

## Linux host

| Target | On Linux |
| --- | --- |
| `host-setup` | `scripts/linux/host-setup.sh`: checks VT-x/AMD-V and turns on nested KVM, installs the LXD snap (refreshes held) and initializes it with a ZFS pool and the `lxdbr0` bridge, installs Claude Code, enables lingering. Idempotent; uses sudo |
| `doctor` | `triage --profile linux` (one profile; `MODE` is ignored) |
| `build` | `scripts/linux/build-image.sh`: refreshes LXD, launches `agent-android-build` from `ubuntu:24.04`, stages `images/android/staging.txt`'s layout (`images/android/stage.sh`) and runs `images/android/scripts` in it, which install the toolsets in `images/android/toolsets.txt` (the `android` toolset boots the emulator once for its snapshot), publishes `agent-android-next`, then moves the `agent-android` alias to it. Any provisioner stderr stops it before publishing (the live image stays); `ALLOW_STDERR=1 make build` publishes anyway after printing it |
| `runner-run` | `scripts/linux/orchestrator-run.sh`: the secret from `~/.config/agent-images` into the environment, then `claude self-hosted-runner orchestrator --hooks-dir hooks/linux` |
| `runner-install` | `scripts/linux/orchestrator-service.sh install`: systemd user unit `agent-images-orchestrator.service`, started at boot (lingering) |
| `runner-uninstall` / `runner-stop` / `runner-status` | As on macOS, with systemd and `lxc` |
| `secret-set` | `scripts/linux/secret-set.sh`: writes `~/.config/agent-images/<NAME>[.<VM>]` (mode 600). Prompts (hidden) or reads a pipe (`cat key.txt \| make secret-set NAME=…`), trims it, and checks it round-trips; the orchestrator checks the key's shape at startup |

Each runner VM is its own systemd user unit, `agent-images-runner-N.service`, running
`scripts/linux/runner-once.sh`, which launches an ephemeral LXD VM (deleted when it
powers off). Claims live in `build/runners/runner-N/`, as on macOS. Logs:

| Log | What |
| --- | --- |
| `build/logs/orchestrator.log` | The orchestrator and every `spawn-runner` run |
| `build/logs/runner-N.runner.log` | `runner-once`: launch, configure, wait, delete |
| `build/logs/runner-N.guest.log` | The VM's journal for `agent-runner` and the watchdog, streamed while it runs; a `=== time runner-N order … ===` header per VM |
| `build/logs/runner-N.lxc.log` | `lxc launch` output |

For a debug VM: `lxc launch agent-android debug-1 --vm`, `make secret-set
NAME=claude-environment-secret VM=debug-1` (a separate environment's key: the
orchestrator's never enters a VM), then `scripts/linux/vm-configure.sh debug-1`
(settings from `vms/debug-1.env`), and `lxc exec debug-1 -- bash` to look around.

## Cloud (GCP)

The GCP runners ([specs/gcp.md](specs/gcp.md)) are containers: a Cloud Run job per
runner type (`agent-linux` first) and the orchestrator container on one `e2-micro`.
These targets build and check them locally, on Linux with Docker. Nothing here pushes
or deploys: only a push to `main` does, through `.github/workflows/cloud-deploy.yml`.

| Target | What it does |
| --- | --- |
| `cloud-build` | Builds through `scripts/cloud/bake.sh`, one target at a time: a runner type from its lock (`images/cloud/<TYPE>/versions.lock`, the base digest, apt snapshot, Claude and toolchain versions as `lock.sh bake-args`), loaded as `agent-<TYPE>:local`, with the versions report the pull request check shows in `out/versions/<TYPE>/versions.md` (it names `COMMIT`, the checked-out commit by default); the orchestrator with the newest Claude Code (`docker-bake.hcl`'s `ORCHESTRATOR_CLAUDE_VERSION`), or `CLAUDE_VERSION` when set. No layer cache unless `CLOUD_CACHE=read` (the deploy's Actions cache, read only: `cache-args.sh`; the pull request check sets it). A type with no lock fails. `TYPE=linux` (default), any type, `orchestrator`, or `all` (`cloud-targets`). `agent-base` comes along as the type's build context and isn't loaded on its own |
| `cloud-smoke` | Checks the image's toolset record against the Dockerfiles and toolsets (`scripts/cloud/record-check.sh`: every toolset recorded in order, with its binary checks and smoke test, so an empty record can't pass), then runs `agent-<TYPE>:local smoke $(SMOKE)` (the entrypoint's checks: Claude, every toolset's binary checks and smoke tests, the mounts; what the deploy runs on `agent-<type>-next`) with anonymous volumes standing in for scratch and outputs and an empty read-only tmpfs for the datasets. What the pull request check runs on each loaded runner type |
| `cloud-lint` | `shellcheck` and `shfmt -d` on the cloud scripts (the android VM's guest scripts and `scripts/ci`, which installs CI's tools, included), `actionlint` on the cloud workflows and `lock-watch.yml` (`go run` at `ACTIONLINT_VERSION`, so it needs Go), and the cloud settings JSON. `MODE=android` adds `packer init`, `packer fmt -check` and `packer validate` on the android Compute Engine image's template (`images/android/gce`): behind `MODE` so a session that doesn't touch the template doesn't need Packer, which the linux image doesn't ship. Any other `MODE` but the default `run` fails |
| `cloud-test` | `python3 -m unittest discover -s tests/unit`: the entrypoint, the toolset checks runner, SessionStart hook, spawn hook (both backends), supervisor and its reaper, the android VM's order script, job spec, path map and deploy script, against fakes (`tests/unit/fake_gcp.py` for the GCP APIs and the metadata server), and that the bake file has every type's targets. The bake file tests (`test_bake.py`) and the lock resolve tests (`test_lock.py`'s `ResolveTests`) need the docker CLI with its buildx plugin (no daemon): without it they skip, and a session's doctor doesn't install it, so they run in CI, where a missing buildx fails them. For the resolve tests, buildx is found through `DOCKER_CONFIG` (default `~/.docker`), so Homebrew's `docker-buildx` works once `~/.docker/config.json` names it in `cliPluginsExtraDirs`. Linux only |
| `cloud-ci` | `cloud-lint` (always `MODE=android`), `cloud-test`, then a build of every cloud image with no output, each through `scripts/cloud/bake.sh` as in `cloud-build`. The pull request check (`cloud-build.yml`) builds only the targets a pull request touches, split across runners, and also loads each runner type and runs `cloud-smoke` on it |
| `cloud-lock` | `scripts/cloud/lock.sh resolve <TYPE>`: the type's lock resolved from upstream now (base digest, apt, Claude, Rust, Terraform, the GitHub releases and Blender's, Homebrew with dependencies), shown as a diff against `images/cloud/<TYPE>/versions.lock`, or whole when there's none. `WRITE=1` writes it (`lock.sh write`), for a local `make cloud-build` against a candidate lock; that file is never committed (the watch and a new type's first `cloud-build` write the locks in git). Needs Linux, Docker and Homebrew (Homebrew resolves dependencies for the OS it runs on); the watch (m5) is what normally writes locks, through pull requests |
| `cloud-targets` | Prints every Cloud Run type (the `BACKEND=run` files in `infra/gcp`, from `changed-targets.sh --all`) and `orchestrator`, one a line: what `cloud-build TYPE=all` and `cloud-ci` build; the pull request check builds a subset (`pr-check.sh targets`) |
| `cloud-status` | `scripts/cloud/deploy.sh status`, with your gcloud login: each job's image, deployed commit and last execution, and the orchestrator VM's `orchestrator-image` |

| Variable | Default | Used by |
| --- | --- | --- |
| `TYPE` | `linux` | `cloud-build`, `cloud-smoke`, `cloud-lock` |
| `SMOKE` | `pr` | `cloud-smoke`: `pr` skips the smoke tests marked `# smoke: live` (they need a GPU); empty runs them all, as the deploy does |
| `COMMIT` | checked-out commit | `cloud-build`: the commit the versions report names (the pull request check passes the head commit it builds) |
| `CLAUDE_VERSION` | (empty: `docker-bake.hcl`'s `ORCHESTRATOR_CLAUDE_VERSION`, the newest) | `cloud-build`, `cloud-ci`, the orchestrator only: an exact version or a channel. A runner type's Claude Code comes from its lock |
| `CLOUD_CACHE` | (empty: no cache) | `cloud-build`, `cloud-ci`: `read` adds the deploy's Actions layer cache as `cache-from` only (`scripts/cloud/cache-args.sh`); needs the Actions runtime variables, so only `cloud-build.yml` sets it |
| `WRITE` | (empty) | `cloud-lock`: set, writes the resolved lock, for a local `cloud-build`; never committed |

Where things live:

| Path | What |
| --- | --- |
| `infra/gcp/project.env` | Terraform's outputs (`lolay/infrastructure`), committed as a copy |
| `infra/gcp/<type>.env` | One runner type: its backend (`BACKEND=run`, a Cloud Run job, or `compute`, a VM per session), resources, scratch size, timeouts, orchestrator settings (never a key `project.env` sets: `gcp_check_type` refuses it) |
| `images/cloud/` | `base`, `linux`, `orchestrator` Dockerfiles, `entrypoint.sh`, the cloud `CLAUDE.md` and SessionStart hook |
| `hooks/lib.sh` | The orchestrator hooks' exit contract, shared by `hooks/spawn-runner`, `hooks/linux/spawn-runner` and `hooks/gcp/spawn-runner`: `fail`, and `require`, which exits 2 for a missing variable |
| `hooks/gcp/` | `spawn-runner` and `lib.sh` (REST with curl and a metadata-server token): a Cloud Run execution or a Compute Engine VM per session |
| `images/android/gce/` | The android type's Compute Engine image: the Packer template, `provision.sh` (runs `images/android/scripts` as in the LXD build), and the guest's `files/` (the boot-time work-order reader, the smoke checks, systemd and journald units) |
| `scripts/cloud/` | `job-spec.sh` (the v2 Job), `changed-targets.sh` (what a push redeploys), `deploy.sh` |

## CI alignment

| Workflow | Target |
| --- | --- |
| `.github/workflows/ci.yml` | `make init`, `make ci` on `macos-latest` |
| `.github/workflows/android-image-smoke.yml` | Manual only: runs `images/android/scripts` on `ubuntu-24.04` (which has KVM) and boots the emulator |
| `.github/workflows/cloud-build.yml` | triage's `session-android` profile (`lolay/triage-action`, so a `triage.yaml` triage can't load fails the check), `make cloud-lint cloud-test MODE=android`, then each cloud image the pull request touches (`pr-check.sh targets`: what a push would deploy, or all of `make cloud-targets` when the build's own machinery changes) built on its own `ubuntu-24.04` runner (they don't fit on one; a runner type with no lock instead gets one resolved by `scripts/cloud/new-lock.sh`, uploaded as the artifact `versions-lock-<type>` for the author to commit, and fails), when a pull request touches the cloud paths (its `changes` job decides); no GCP credentials. Runs on every pull request so `gate`, the check `main`'s ruleset requires, always reports. A newer push to the same pull request cancels the older run (`concurrency` per pull request number), since `gate` is read on the head commit |
| `.github/workflows/lock-watch.yml` | Weekly (Sunday 04:47 Pacific, every type), or dispatch (`all`, `nightly` or `weekly`): `scripts/cloud/lock.sh resolve` per type, then `scripts/cloud/lock-watch.sh` proposes what moved as one auto-merging pull request from `lock/watch`, as the lock bot (environment `lock-bot`). `make cloud-lock` is the same resolve, locally |
| `.github/workflows/cloud-deploy.yml` | Push to `main` or dispatch: builds, pushes, smoke-tests and promotes what changed, in environment `production` |

Image builds don't run in hosted CI: GitHub's macOS runners can't nest Tart VMs, and
the Linux image builds on its host like the macOS one. The Linux smoke test covers
the image's contents without LXD.
