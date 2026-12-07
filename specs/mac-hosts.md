# Mac run hosts

Status: draft, 2026-12-07. Next: the Owner's review. Owner: needed, approval.
Run branch: `run/mac-hosts`
Root: none yet
Handle: dipper
Budget: about $60 for the run (API-equivalent). Spent: none.

## Goal

Add more `mac` capacity than the M1 MacBook and M1 iMac give today by adding Mac minis
as run hosts. Each host adds two sessions, which is Apple's limit
([design.md](design.md), "Constraints"), so the pool grows by host and four minis add
eight sessions. Each mini sits headless on a desk, comes back on its own after a power
cut, and pulls the image instead of building it, so adding a host is an afternoon's
setup and nothing in the code changes. The repo changes are docs and doctor checks.
Scheduling across hosts already works: each host runs its own orchestrator against the
same `mac` environment, and runner labels carry the host's name
(`RUNNER_LABEL_PREFIX`).

Before buying, measure. Today the hosts log each VM's lifetime, but nothing reports how
many sessions ran, how long they took, or how long sessions waited for a free slot.
m1 sends that to Google Cloud: the orchestrator's own Prometheus metrics (queue depth
and queue wait) and each session's Claude Code OpenTelemetry (sessions, active time,
cost, and an event per API request and tool call). Queue wait is the number that says
when another mini is worth buying. This is the Owner's own (lolay) GCP project first;
the collector's exporter is a setting, so Agerpoint can later point the same setup at
Datadog.

Not planned: fleet-wide make targets (`fleet-status`, `fleet-rollout` over SSH). With
three to six hosts, a rollout is one `make image-pull` and `make runner-stop` per host.
Build them when a rollout across the hosts becomes a chore, or past six hosts.

## Hardware

Sizing comes from the repo's defaults: two VMs at `VM_CPU=4` and `VM_MEMORY_GB=12`
([Makefile.md](../Makefile.md)), so 24 GB for the VMs plus about 8 GB for macOS, Tart and
the orchestrator. That makes 32 GB the right amount and 24 GB the floor (with
`VM_MEMORY_GB=10`). For disk, `agent-macos` takes about 90 GB (`tart list`'s Size,
measured 2026-12-07 on the MacBook; its virtual disk is about 140 GB). A run host
holds one image, two during a rollout until `make image-prune`, plus the runner VMs'
copy-on-write writes and macOS itself: about 270 GB at the peak, which leaves a
512 GB mini about 190 GB free. `du` overstates this, since it counts each clone in
full. A mini that runs short takes its own external NVMe drive (2 TB in a USB4
enclosure, about $200 to $250) with `TART_HOME` pointed at it. VM disks can't live on
shared network storage: Tart's copy-on-write clones work only within one local volume,
and the VMs need local disk speed. Run hosts don't build (see "Images" below), so
build memory doesn't count.

Prices checked 2026-12-07: Apple's list prices from
[macprices.net](https://www.macprices.net/mac-mini/), because Apple's store pages don't
show prices without JavaScript. Confirm them on [apple.com](https://www.apple.com/shop/buy-mac/mac-mini)
before you order.

| Mac mini | CPU | Price | Sessions | Per session |
| --- | --- | --- | --- | --- |
| M6, 24 GB, 512 GB | 12-core (2 super, 4 performance, 6 efficiency) | $1,299 | 2 at `VM_MEMORY_GB=10` | $650 |
| **M6, 32 GB, 512 GB** (pick) | same | $1,499 | 2 at the default 12 GB | $750 |
| M6, 32 GB, 1 TB | same | $1,799 | 2 | $900 |
| M5 Pro, 48 GB, 512 GB | 15-core (5 super, 10 performance) | $2,299 | 2, or bigger VMs | $1,150 |

The M6 tops out at 32 GB, and the M5 Pro goes to 64 GB. 10 Gb Ethernet is $100 more on
either. Skip it, because image pulls are limited by the internet connection, not the
LAN. The M5 Pro only pays off if sessions need more cores than four.

### Desk setup

Apple silicon Macs run headless: with no monitor attached, macOS creates a virtual
display, and Tart guests have their own displays. A host doesn't need a monitor to run
VMs. What a KVM gives you is a screen when Screen Sharing can't reach the host: a stuck
update, the network down, first setup.

The Owner's pick (2026-12-07): the spare monitor, a 4-port KVM switch, and a compact
wired keyboard with a built-in touchpad. No IP KVM: it buys less on a Mac than on a PC,
because there's no firmware screen and Recovery needs a hand on the power button.

| Item | Pick | Price seen | Why |
| --- | --- | --- | --- |
| KVM switch | 4-port HDMI + USB KVM with EDID emulation on every port, and a USB 2.0 hub or pass-through port | $130 to $325 ([generic, Newegg](https://www.newegg.com/p/1DJ-00Z3-000Y4) to [IOGEAR](https://iogear.com/products/gcs1794mdpkit)) | With EDID emulation, every Mac sees a monitor even when the switch isn't on it, so no dummy plugs. Check the spec sheet says emulation is per port. Plug the keyboard into the hub or pass-through port: a keyboard with a touchpad is a composite USB device, and KVM keyboard-emulation ports usually pass only the keys |
| Keyboard | Compact wired keyboard with a touchpad: [Adesso AKB-410UB SlimTouch Mini](https://www.walmart.com/ip/13214994), or the [Perixx PERIBOARD-515H](https://www.newegg.com/p/32N-04VW-002F5) | About $47 to $50 | One cable and one small footprint for keyboard and pointer |
| Rack (optional) | A 10-inch desktop rack, 8U, with a 2U Mac mini shelf per mini and 1U for the KVM | About $150 to $300 all in; shelves vary most ([DeskPi RackMate review](https://www.servethehome.com/deskpi-rackmate-t0-4u-10in-rack-mini-review/), [3D-printed 2U M4 mounts](https://www.etsy.com/listing/4313008582/)) | Four minis and the KVM fit in about 9U, roughly 12 by 12 by 16 inches. 2U shelves leave the bottom air intake clear. Don't stack minis directly on each other. A plain shelf with four minis side by side (20 inches wide) costs nothing |
| Shelf (instead of the rack) | A wide monitor riser, about 32 to 38 inches, with at least 3.5 inches underneath: the monitor on top, the minis and the KVM underneath with their backs open, and the keyboard in front of them | About $30 to $55 ([Walmart monitor shelves](https://www.walmart.com/c/kp/monitor-shelves), [Staples wide risers](https://www.staples.com/buy/wide-monitor-risers-0awz04a)) | A Mac mini is about 2 inches tall and 5 inches square, so four with gaps take about 24 inches, plus about 9 for the KVM. Check the listed clearance and weight rating |
| Cables | USB-A to USB-C adapters for the KVM's USB leads | About $15 | The M4 chassis has only USB-C. Check that the M6 is the same |

Mounts made for the M4 Mac mini fit the M6 only if it kept the M4's 5 by 5 inch
chassis. Check that before you order shelves. A UPS is optional: after a power cut, a
host with automatic restart and automatic login is back within minutes, and its
sessions requeue.

### Costs and payback

| | Without the rack | With the rack |
| --- | --- | --- |
| One-time, shared | About $200 (KVM $150, keyboard $50) | About $350 (plus the rack, $150) |
| Per mini | $1,515 (mini, adapter) | $1,555 (plus a shelf) |
| Four minis | About $6,260 | About $6,570 |

Power is about $3 a month per mini (around 25 W average).

The payback compares one mini, two sessions, with buying the same two sessions
elsewhere, using the per-mini cost with the rack plus a quarter of the shared cost
(about $1,640):

| Compared with | Rate (unverified, check first) | Monthly cost of two sessions | Payback |
| --- | --- | --- | --- |
| An EC2 Mac host kept up all the time | About $0.88/hr (`mac2-m2.metal`, on demand) | About $640 | About 2.5 months |
| GitHub-hosted macOS, light use: 40 session-hours a month | About $4 a session-hour | About $160 | About 10 months |
| GitHub-hosted macOS, moderate: 160 session-hours | same | About $640 | About 2.5 months |
| GitHub-hosted macOS, heavy: 350 session-hours | same | About $1,400 | About 1.2 months |

A mini pays for itself within a quarter against anything kept running, and within a
year at light per-minute use. The hourly rates are the numbers to check before you
decide. Moderate use means both slots busy about four hours a working day.

## Images

Run hosts pull the image; they don't build it. Building needs a free VM slot and
16 GB (`BUILD_MEMORY_GB`), which only the 64 GB MacBook has room for alongside its
runners. The flow is the one [rebuild.md](../runbooks/rebuild.md) already describes, "Roll out without a
gap": build on the MacBook, `make publish` to `REGISTRY`, then on each run host
`IMAGE_REF=<registry>/agent-macos:v<version>` in `.env`, `make image-pull`,
`make runner-stop`. Which registry is Q2.

## Shape

Creates:
- `scripts/telemetry-service.sh`: installs and runs the collector as a LaunchAgent; it holds a key file, so it doesn't belong inside the orchestrator's service script
- `scripts/telemetry/otelcol.yaml`: the collector's one config; nothing in the repo configures a collector today
- `tests/unit/test_telemetry_service.py`: tests for the new service script, beside `test_host_runners.py`
Modifies:
- `scripts/cloud/` (guess: where service accounts are created)
- `scripts/vm-configure.sh`
- `vms/example-claude.env`
- `Makefile`
- `Makefile.md`
- `.env.example`
- `triage.yaml`
- `docs/versions.md`
- `tests/unit/test_host_runners.py` (guess: vm-configure coverage)
- `tests/sessions/mac.md`
- `runbooks/mac-host.md`
- `runbooks/rebuild.md`
- `runbooks/README.md`
- `specs/README.md`
- `specs/mac-hosts.md`

## Execution

Recommended: personal-plan-orchestrate, Opus high. One repo, 7 steps, all `[exec]` but one `[fast]`, no `[deep]` or `[xdeep]`. It lands as two PRs that split by risk (rule 2): m1 adds a service account and a credential on the host (`[security]`), m2 is runbook and doctor text. The two touch different files, so they can run at once.
Runner-up: this session (Execute), Sonnet high, as one PR, if you'd rather review the credential and the runbook text together than pay for a root.

## PRs

| # | PR | Branch | Base | Steps | Tier, risk | State | Driver |
|---|---|---|---|---|---|---|---|
| 1 | - | `feature/m1-runner-telemetry` | `main` | m1.s1-s4 | `[check]` `[security]` | - | |
| 2 | - | `feature/m2-headless-mac-hosts` | `main` | m2.s1-s3 | `[skim]` | - | |

## Decision log

None yet.

## Deviations

None yet.

## Check-in queue

None yet.

## Steps

### ⬜ m1 - Runner telemetry

Each Mac host sends its orchestrator's metrics and its sessions' Claude Code telemetry
to Google Cloud, and the runbook's queries answer: sessions a day, how long they ran,
busy slots over time, and how long sessions waited for a slot.

#### ⬜ s1 - [exec] Telemetry identity

A service account in the project [infra/gcp/project.env](../infra/gcp/project.env)
names, `runner-telemetry`, with only `roles/monitoring.metricWriter` and
`roles/logging.logWriter`, created where the repo already creates service accounts
(find it under `scripts/cloud/`; [specs/gcp.md](gcp.md) says how identities are
granted). Its key lives in the host Keychain (`make secret-set NAME=gcp-telemetry-key`,
which reads stdin) and reaches the collector only as a mode-0600 file that the
collector's service script writes at start. It is never in the repo, a VM or a log.
First check the org policy `iam.disableServiceAccountKeyCreation` on the project. If
it's enforced, stop and ask the Owner (a project exception, or another route) before
creating anything. This step is the `[security]` area of the PR. Check: the account
has exactly the two roles; `make pre-commit`.

#### ⬜ s2 - [exec] Collector on each host

The OpenTelemetry Collector, contrib build (it has the Google exporters), run as a
host LaunchAgent the way [scripts/orchestrator-service.sh](../scripts/orchestrator-service.sh)
runs the orchestrator: `make telemetry-install`, `telemetry-uninstall`,
`telemetry-status`. Install it from Homebrew if a formula exists, else from the
project's darwin arm64 release. Record where its version is set in
[docs/versions.md](../docs/versions.md), and add a `triage.yaml` check in the run host
profile, so `make doctor` finds it missing. One config file, `scripts/telemetry/otelcol.yaml`:

- Receivers: a Prometheus scrape of the orchestrator's `/metrics` on
  `127.0.0.1:$ORCHESTRATOR_HEALTH_PORT`, and OTLP over HTTP bound to Tart's host
  address only (192.168.64.1:4318, never 0.0.0.0). VMs reach it with no credential.
- Processors: batch, and a resource processor that adds `runner.host`
  (`RUNNER_LABEL_PREFIX`).
- Exporters: picked by `TELEMETRY_BACKEND` in `.env`. Only `gcp` is built now:
  `googlemanagedprometheus` for metrics and `googlecloud` for logs. Datadog later is
  a new exporter block and a value, not a code change.

Document the new targets and settings in [Makefile.md](../Makefile.md) and
[.env.example](../.env.example). Tests: the service script's plist and key-file
handling with fakes for `security` and `launchctl` (AGENTS.md "Test fakes"), and the
key file's mode. Check: `make pre-commit`.

#### ⬜ s3 - [exec] Sessions send Claude Code telemetry

In [vms/example-claude.env](../vms/example-claude.env), whose lines reach every session
as environment variables: `CLAUDE_CODE_ENABLE_TELEMETRY=1`, `OTEL_METRICS_EXPORTER=otlp`,
`OTEL_LOGS_EXPORTER=otlp`, `OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf`,
`OTEL_EXPORTER_OTLP_ENDPOINT=http://192.168.64.1:4318`. Leave prompt and response text
redacted, the default. [scripts/vm-configure.sh](../scripts/vm-configure.sh) appends
`OTEL_RESOURCE_ATTRIBUTES=runner.host=<prefix>,runner.vm=<vm>` per VM. The docs don't
say outright that sessions on a self-hosted runner export OTLP, so add a check to
[tests/sessions/mac.md](../tests/sessions/mac.md): after a session,
`claude_code.session.count` shows in Metrics Explorer with its `runner.vm`. Tests:
vm-configure writes the attribute line for each VM. Check: `make pre-commit`.

#### ⬜ s4 - [exec] Queries in the runbook

A "Usage" section in [runbooks/mac-host.md](../runbooks/mac-host.md) with the queries
the Owner runs, each with what it answers: PromQL in Cloud Monitoring for sessions a
day, queue depth and queue wait (the orchestrator's `queue_pending_sessions` and
`session_queue_wait_seconds`), and SQL in Log Analytics over the events for each
session's wall-clock length (first to last event per `session.id`) and busy slots per
host over time (sessions open at once). Check the metric names against what the
collector actually exports, from a real host's output pasted by the Owner, before
writing them down. Add the GCP cost per month at this volume, from Google's pricing
pages, to this spec's "Costs and payback". Check: `make pre-commit`.

### ⬜ m2 - Headless Mac mini hosts

New Mac minis can be added as `mac` run hosts from the runbook alone, and
`make doctor` catches a host that would sleep or stay off after a power cut.

#### ⬜ s1 - [exec] Headless host setup in the runbook

In [runbooks/mac-host.md](../runbooks/mac-host.md), add a "Headless host (Mac mini)"
section after "After a host restart", in fish:

- Power: `sudo pmset -a sleep 0 displaysleep 0 disksleep 0 autorestart 1 womp 1`, so the
  host never sleeps and comes back after a power cut. Explain each flag in a line.
- Automatic login with FileVault off, linking the existing restart table instead of
  copying it.
- Remote access: Screen Sharing and Remote Login on, linking the existing "Over SSH"
  note about unlocking the keychain.
- A display: the KVM with per-port EDID emulation, or a dummy plug, linking the
  spec's "Desk setup".
- Joining the pool: the same environment secret as the other Macs
  (`make secret-set NAME=claude-environment-secret`), a unique LocalHostName, since it
  becomes `RUNNER_LABEL_PREFIX`, and `IMAGE_REF` set to the registry reference
  (Q2).
- Sizing: a 24 GB host sets `VM_MEMORY_GB=10` in `.env`.

Also add the spec to [specs/README.md](README.md) and update the mac-host.md line in
[runbooks/README.md](../runbooks/README.md) to mention Mac minis.
Check: the fish block parses (`fish --no-execute` where fish is installed), every
link resolves, and `make pre-commit` passes.

#### ⬜ s2 - [fast] Doctor checks for a host that sleeps

In [triage.yaml](../triage.yaml)'s `default` (run host) profile, add two `command`
checks at `severity: warn`, macOS only: `pmset -g` shows `sleep 0`, and `pmset -g`
shows `autorestart 1`. Each hint is the s1 `pmset` command. They are warnings because a
laptop host (the MacBook) can't keep `autorestart`. Check: `make doctor` on the
MacBook shows both as warnings, and they turn green after the `pmset` command. In a
cloud session, check that `triage.yaml` validates against its schema and that
`make pre-commit` passes.

#### ⬜ s3 - [exec] Roll out across hosts

In [runbooks/rebuild.md](../runbooks/rebuild.md), turn "Roll out without a gap"'s last
paragraph into a short "Several hosts" subsection: build and `make publish` on the
build host, then on each run host change `IMAGE_REF`, run `make image-pull`, then
`make runner-stop` between sessions, then `make image-prune`. Use the registry from Q2,
and in [.env.example](../.env.example) give a `REGISTRY` example for it. Add the
measured pushed (compressed) size of `agent-macos` to this spec's "Hardware", next
to the 90 GB on disk: it sets what each rollout downloads per host. If Q2 picks a registry new to the repo, add a [docs/versions.md](../docs/versions.md) or
[Makefile.md](../Makefile.md) line only where a setting changes. Check: links resolve, and
`make pre-commit` passes.

## Open questions

- **Q1. Which Mac mini?** Answered: (a), 2026-12-07 (the image measured 90 GB on disk, so 512 GB is enough). (a) M6, 32 GB, 512 GB, $1,499 (Recommended): runs two VMs
  at the repo's default 12 GB with room for the host, and is the cheapest per session
  without a per-host setting. (b) M6, 24 GB, 512 GB, $1,299, with `VM_MEMORY_GB=10`:
  saves $200 a mini, at the cost of tighter VMs. (c) M6, 32 GB, 1 TB, $1,799: only if
  a rollout runs out of disk at 512 GB.
- **Q2. Which registry for `make publish`?** Each rollout downloads the pushed image
  (smaller than its 90 GB on disk, since Tart compresses it; s3 measures it) once per host.
  (a) A private GitHub Container Registry package in `lolay` (Recommended): no new
  service, and `tart push` and `tart pull` log in with `gh`. Check GitHub's current
  storage and transfer billing for private container packages against the pushed size
  first. (b) A registry on the MacBook, on the LAN: free and fast with every host on
  one desk, but it's a service to run, and rollouts wait while the laptop is away.
  (c) GCP Artifact Registry in the existing project: storage is cheap, but every pull
  leaves GCP over the internet at about $0.12 a GB, per host, per rollout. (d) No
  registry, build on every host: no cost, but each build takes a VM slot for about an
  hour, and the 16 GB iMac can't build at all.
