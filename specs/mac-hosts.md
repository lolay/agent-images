# Mac run hosts

Status: draft, 2026-12-08. Next: the Owner's review. Owner: needed, approval.
Run branch: `run/mac-hosts`
Root: none yet
Handle: dipper
Budget: about $80 for the run (API-equivalent). Spent: none.

## Goal

Add more `mac` capacity than the M1 MacBook and M1 iMac give today by adding Mac minis
as run hosts. Each host adds two sessions, which is Apple's limit
([design.md](design.md), "Constraints"), so four minis add eight. Each mini sits
headless on a desk, comes back on its own after a power cut, and builds its own image
the way the Macs do today. Scheduling across hosts already works: each host runs its
own orchestrator against the same `mac` environment, and runner labels carry the
host's name (`RUNNER_LABEL_PREFIX`).

Before buying, measure. Nothing reports today how many sessions ran, how long they
took, or how long sessions waited for a free slot. m1 builds that into the pieces
that already run, with nothing new installed on a host: every session's Claude Code
exports OpenTelemetry (sessions, active time, cost, and an event per API request and
tool call) straight to Google Cloud's Telemetry API, and every orchestrator reports its
queue (sessions waiting, and how long they waited) to Cloud Logging. Queue wait is the
number that says when another mini is worth buying. It covers the GCP runner types
too, through the service accounts they already have. It starts in the Owner's own
(lolay) GCP project. The endpoint and the header helper are the only
backend-specific parts, so Agerpoint can later point the same setup at Datadog's OTLP
intake.

Not planned:
- Fleet-wide make targets (`fleet-status`, `fleet-rollout` over SSH). With three to
  six hosts, a rebuild is three make targets per host. Build them when that becomes a
  chore, or past six hosts.
- A registry for the Mac image (Q2): each host builds its own. Revisit if builds take
  too long per host, or a host can't build.

## Hardware

Sizing comes from the repo's defaults: two VMs at `VM_CPU=4` and `VM_MEMORY_GB=12`
([Makefile.md](../Makefile.md)), so 24 GB for the VMs plus about 8 GB for macOS, Tart and
the orchestrator. That makes 32 GB the right amount and 24 GB the floor (with
`VM_MEMORY_GB=10`). For disk, `agent-macos` takes about 90 GB (`tart list`'s Size,
measured 2026-12-07 on the MacBook; its virtual disk is about 140 GB). Each host
builds its own image (see "Images"), so at a build's peak it holds the cached Xcode
base image (about 80 GB), `agent-macos` and `agent-macos-next`, plus macOS and the
runner VMs' copy-on-write writes: about 330 GB, which leaves a 512 GB mini about
130 GB free. `make image-prune` after each build keeps it there. `du` overstates
usage, since it counts each clone in full. A mini that runs short takes its own external NVMe drive (2 TB in a USB4
enclosure, about $200 to $250) with `TART_HOME` pointed at it. VM disks can't live on
shared network storage: Tart's copy-on-write clones work only within one local volume,
and the VMs need local disk speed. A build runs with the host's runners down (below),
so its 16 GB build VM (`BUILD_MEMORY_GB`) fits in 32 GB.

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
either. Skip it: each host downloads the base image from the internet itself, so the
LAN isn't the bottleneck. The M5 Pro only pays off if sessions need more cores than four.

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

Each Mac builds its own image (Owner, 2026-12-08), as the hosts do today: no registry,
and nothing secret leaves the host in an image. A build needs a VM slot, so a host's
runners stop for it ([rebuild.md](../runbooks/rebuild.md), "Rebuild with the runners
down"). With several hosts, rebuild one at a time, so the pool loses two slots at
once, not all of them.

## Telemetry

Who sends what, and with which identity. s1 confirms each "check" item before
anything is built.

| Source | Sends | To | Identity |
| --- | --- | --- | --- |
| Each session, every runner type | Claude Code's OTLP metrics and events, over `http/protobuf` | `telemetry.googleapis.com` | A bearer token from `otelHeadersHelper`, refreshed every 29 minutes |
| GCP runner (Cloud Run, Compute Engine) | (the session's helper) | | `agent-runner`'s token from the metadata server, which sessions already reach for the buckets ([gcp.md](gcp.md)), plus the Telemetry API's writer role (check the role name) |
| Mac runner VM | (the session's helper) | | A key for a write-only telemetry service account, minted from inside the VM (Q3) |
| GCP orchestrator (`e2-micro` supervisor) | One queue line per type each interval: sessions pending, the queue-wait histogram's sum and count | Cloud Logging, like its memory lines today | `agent-orchestrator`, which already writes logs |
| Mac orchestrator (host) | The same line, from the same parser | Cloud Logging | The host's telemetry key, in its Keychain |

What a session can reach changes: a Mac session can read the telemetry key in its
VM, and a GCP session's `agent-runner` token can write telemetry. Both can only
write metrics and logs, never read them. The worst a session can do is write junk
data or run up ingestion cost. [secrets.md](secrets.md) records that
exception when s4 lands.

## Shape

Creates:
- `images/shared/claude/otel-headers.sh`: the `otelHeadersHelper` script; every image already ships `images/shared/claude`, and no script there mints tokens
- `images/shared/orchestrator-queue.sh`: turns an orchestrator's `/metrics` into one log line; the GCP supervisor and the Mac host both use it, so it can't live in either one's scripts
- `tests/unit/test_otel_headers.py`: tests for the helper
- `tests/unit/test_orchestrator_queue.py`: tests for the parser, against a fixture `/metrics` page
Modifies:
- `images/shared/claude/settings.json`
- `images/cloud/runner/merge-settings.sh` (guess: if the cloud image needs the new keys merged)
- `images/cloud/orchestrator/supervisor.sh`
- `images/macos/build.pkr.hcl` (guess: only if Q3 picks the image)
- `scripts/vm-configure.sh`
- `scripts/orchestrator-run.sh`
- `scripts/lib.sh` (guess)
- `vms/example-claude.env`
- `.env.example`
- `Makefile.md`
- `tests/unit/test_supervisor.py`
- `tests/unit/test_host_runners.py` (guess: vm-configure coverage)
- `tests/sessions/mac.md`
- `tests/sessions/linux.md`
- `runbooks/mac-host.md`
- `runbooks/rebuild.md`
- `runbooks/README.md`
- `triage.yaml`
- `specs/gcp.md`
- `specs/secrets.md`
- `specs/design.md`
- `specs/README.md`
- `specs/mac-hosts.md`
- lolay/infrastructure: the Terraform for `agent-runner`'s role, the Telemetry API and the Mac telemetry service account (guess: file names)

## Execution

Recommended: personal-plan-orchestrate, Opus high (rule 2). Two repos (the IAM change is lolay/infrastructure's Terraform), four PRs split by risk, and two chains that can run at once (m1 and m2 touch different files). 9 steps: 1 `[deep]`, 6 `[exec]`, 2 `[fast]`, no `[xdeep]`. m1.s1 is `[deep]` because the Telemetry API's contract (required resource attributes, the location label, the writer role, `otelHeadersHelper` on a self-hosted runner) fails silently when guessed wrong: data is dropped with no error in the session.
Runner-up: this session (Execute), Opus high, as fewer, larger PRs, if you'd rather review the telemetry as one PR than pay for a root.

## PRs

| # | PR | Branch | Base | Steps | Tier, risk | State | Driver |
|---|---|---|---|---|---|---|---|
| 1 | - | `feature/telemetry-iam` (lolay/infrastructure) | `main` | m1.s4 (IAM) | `[check]` `[security]` | - | |
| 2 | - | `feature/m1-session-telemetry` | `main` | m1.s1-s3 | `[check]` | - | |
| 3 | - | `feature/m1-telemetry-credentials` | `feature/m1-session-telemetry` | m1.s4-s6 | `[check]` `[security]` | - | |
| 4 | - | `feature/m2-headless-mac-hosts` | `main` | m2.s1-s3 | `[skim]` | - | |

PR 1 must be applied before PR 2's session check can pass. PR 4 has no ties to the others.

## Decision log

- 2026-12-08: Each Mac builds its own image; no registry (Owner). Q2 closed.
- 2026-12-08: Telemetry goes inside the orchestrators and runners, using their own identities, with nothing installed on a host (Owner). Replaces the per-host collector of the 2026-12-07 draft.

## Deviations

None yet.

## Check-in queue

None yet.

## Steps

### ⬜ m1 - Telemetry from runners and orchestrators

Every session, Mac and GCP, and every orchestrator sends its telemetry to the lolay GCP
project, and the runbook's queries answer: sessions a day, how long they ran, busy
slots over time, and how long sessions waited for a slot.

#### ⬜ s1 - [deep] Confirm the telemetry path

A design note under this spec's "Telemetry", from Google's and Anthropic's docs, with
each claim's link. It covers:

- **Endpoint and protocol:** the endpoint, and the `http/protobuf` path for metrics
  and for logs. `otelHeadersHelper` works only over HTTP.
- **What the Telemetry API requires:** the resource attributes (`gcp.project_id`, and
  the location label metrics need), and any header such as `x-goog-user-project`.
- **The writer role,** and the API to enable.
- **Whether `otelHeadersHelper` and the `env` block** take effect from the user
  settings the images ship (`images/shared/claude/settings.json`) on a self-hosted
  runner.
- **How a shell script mints an access token** from a service account key with
  only what the macOS image and the host already have (`openssl`, `curl`, `plutil`).
- **How the orchestrator line reaches Cloud Logging** from a Mac host: the Logging
  API's `entries:write`, or OTLP logs.

The Datadog swap goes in one line: the endpoint and what the helper prints. If a
claim can't be confirmed from docs, write the one command the Owner runs on a Mac to
settle it, and stop for that answer.

#### ⬜ s2 - [exec] Token helper

`images/shared/claude/otel-headers.sh` prints the s1 headers as JSON. It gets its
token from the GCP metadata server when it can reach it, and otherwise mints one from
the key file s4 puts in the VM. It prints nothing and exits non-zero when it has
neither, so a session with no credential exports nothing instead of failing. It never
prints or logs the key or the token outside its JSON. Tests: fakes for `curl` and
`openssl` that reject a malformed request (AGENTS.md "Test fakes"). Cover the
metadata path, the key path, the neither case, and a token that expires (a new one
next run). Check: `make pre-commit`.

#### ⬜ s3 - [exec] Sessions export telemetry

In `images/shared/claude/settings.json`, which every image ships: an `env` block with
`CLAUDE_CODE_ENABLE_TELEMETRY`, the OTLP exporters, protocol and endpoint, and
`otelHeadersHelper` pointing at s2's script. Prompt and response text stay redacted,
the default. Resource attributes say where a session ran:
- `scripts/vm-configure.sh` writes `runner.host` and `runner.vm` into `runner.env`
  for Mac VMs.
- The GCP job spec sets the type and execution, or the image's entrypoint does if the
  job spec can't.

A test reads every image's settings and every type's env file (AGENTS.md "Tests that
can fail") and fails if any type lacks the telemetry block or the attributes. Watch it
fail with one type's attributes removed. Check: `make pre-commit`.

#### ⬜ s4 - [exec] Credentials

In lolay/infrastructure's Terraform:
- Enable the Telemetry API.
- Grant `agent-runner` s1's writer role.
- Add `mac-telemetry`, a service account with only the writer role and
  `roles/logging.logWriter`.

Keys aren't made in Terraform, so key material stays out of its state. The Owner
makes one key per host with `gcloud`, so revoking a host revokes only that key, and
stores it with `make secret-set NAME=gcp-telemetry-key`. First check the org policy
`iam.disableServiceAccountKeyCreation`. If it's enforced, stop and ask the Owner (a
project exception, or another route).

The VM gets the key as Q3 decides. With (a), `vm-configure.sh` writes it at VM start
over `tart exec` stdin, like the work order, mode 0600 and owned by `admin`. With (b),
the Packer build copies it in. Never through `runner.env`, a log or the repo.

Record the exception in [secrets.md](secrets.md) and in design.md's "No secrets for
sessions" row: a session can read a write-only telemetry key, and the rest of the
deferral stands. Tests: vm-configure delivers the key without it showing in a process
list or a log. Use a fake `tart` that rejects unknown subcommands. Check: `make pre-commit`.

#### ⬜ s5 - [exec] Orchestrator queue lines

`images/shared/orchestrator-queue.sh` reads an orchestrator's `/metrics` and prints
one line: `queue_pending_sessions`, `pool_pending_sessions`, and
`session_queue_wait_seconds`' sum and count. Use the names in s1's note, checked
against a real host's `/metrics`, which the Owner pastes.

- **GCP:** `images/cloud/orchestrator/supervisor.sh` logs that line per type next to
  its memory line.
- **Mac:** `scripts/orchestrator-run.sh` runs a loop beside the orchestrator that
  sends the same line to Cloud Logging every 60 seconds, with a token from s2's
  helper and the host's key. The loop ends with the orchestrator and never stops it.
  A failed send logs once and retries next interval.

Tests: the parser against a fixture `/metrics` page, including a missing series. The
supervisor test asserts the new line. Check: `make pre-commit`.

#### ⬜ s6 - [exec] Queries and session checks

A "Usage" section in [runbooks/mac-host.md](../runbooks/mac-host.md), with a matching
note in [gcp.md](gcp.md). It lists the Owner's queries, each with what it answers:
- in Cloud Monitoring, sessions a day by host and type;
- in Log Analytics (SQL), each session's wall-clock length (first to last event per
  `session.id`), busy slots per host over time, and queue depth and queue wait from
  the orchestrator lines.

Add checks to [tests/sessions/mac.md](../tests/sessions/mac.md) and
[tests/sessions/linux.md](../tests/sessions/linux.md): after a session,
`claude_code.session.count` shows with its host and type. Add the monthly GCP cost at
this volume, from Google's pricing pages, to "Costs and payback". Check:
`make pre-commit`.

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
  becomes `RUNNER_LABEL_PREFIX`, its own `make build`, and its telemetry key
  (m1.s4).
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

#### ⬜ s3 - [fast] Rebuild across hosts

In [runbooks/rebuild.md](../runbooks/rebuild.md), add a short "Several hosts"
subsection under "Rebuild with the runners down": rebuild one host at a time
(`make runner-uninstall`, `make build`, `make runner-install`, then
`make image-prune`), so the pool loses only that host's two slots, and start the next
host once `make runner-status` shows the last one healthy. Check: links resolve, and
`make pre-commit` passes.

## Open questions

- **Q1. Which Mac mini?** Answered: (a), 2026-12-07 (the image measured 90 GB on disk, so 512 GB is enough). (a) M6, 32 GB, 512 GB, $1,499 (Recommended): runs two VMs
  at the repo's default 12 GB with room for the host, and is the cheapest per session
  without a per-host setting. (b) M6, 24 GB, 512 GB, $1,299, with `VM_MEMORY_GB=10`:
  saves $200 a mini, at the cost of tighter VMs. (c) M6, 32 GB, 1 TB, $1,799: only if
  a rollout runs out of disk at 512 GB.
- **Q2. Which registry for the Mac image?** Answered: none, each Mac builds its own
  image, 2026-12-08 (Owner).
- **Q3. How does a Mac VM get its telemetry key?** Either way a session can read it,
  since sessions are root in their VM, and it can only write telemetry.
  (a) `vm-configure` writes it into each VM at start from the host Keychain, the way
  the work order goes in (Recommended). Rotating it is `make secret-set` and
  `make runner-stop`, with no rebuild. It never sits in an image, so an image copied
  off a host carries nothing. It also matches Anthropic's guidance quoted in
  [secrets.md](secrets.md): mint session credentials from the wrapper, not the image.
  (b) The Packer build copies it into `agent-macos` (the Owner's suggestion). This
  works because images stay on the host, but every rotation is a rebuild on every
  host, and every image and clone on disk holds the key.
