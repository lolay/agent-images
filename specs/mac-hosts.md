# Mac run hosts

Status: draft, 2026-12-08. Next: the Owner's review. Owner: needed, approval.
Run branch: `run/mac-hosts`
Root: none yet
Handle: dipper
Budget: about $70 for the run (API-equivalent). Spent: none.

## Goal

Add more `mac` capacity than the M1 MacBook and M1 iMac give today by adding Mac minis
as run hosts. Each host adds two sessions, which is Apple's limit
([design.md](design.md), "Constraints"), so four minis add eight. Each mini sits
headless on a desk, comes back on its own after a power cut, and builds its own image
the way the Macs do today. Scheduling across hosts already works: each host runs its
own orchestrator against the same `mac` environment, and runner labels carry the
host's name (`RUNNER_LABEL_PREFIX`).

Before buying, measure. The Owner's goal (2026-12-08): a dashboard of self-hosted
capacity by runner type over time, showing what's there, what's in use and what's
backlogged. m1 builds it from the pieces that already run, with nothing installed on a
host and no credential in a session. Every orchestrator writes one capacity line per
type each minute to Cloud Logging:
- capacity: the slots its host or job can run;
- busy: slots serving a session;
- standby: idle slots registered and waiting;
- backlog: sessions queued with no slot;
- queue wait: how long sessions waited.

Log-based metrics turn the lines into time series, kept for 24 months, and a Cloud
Monitoring dashboard shows them per type. Backlog and queue wait are the numbers that
say when another mini is worth buying. It starts in the Owner's own (lolay) GCP
project. The line is plain text in a fixed format, so Agerpoint can later send the
same lines to Datadog.

Not planned:
- Per-session telemetry (Claude Code's OpenTelemetry: cost, tokens, active time per
  session). The dashboard doesn't need it, and on GCP it would put a credential in
  every session. Add it when per-session or per-repo detail is wanted. Then a
  `runner.host`, `runner.vm` and `runner.type` resource attribute per runner lets any
  backend split sessions by host.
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

The capacity line, one per type per orchestrator per minute. m1.s1 settles where each
field comes from before anything is built.

| Field | Mac host | GCP type |
| --- | --- | --- |
| `type`, `host` | `mac`, `RUNNER_LABEL_PREFIX` | The type's name, `gcp` |
| capacity | `RUNNER_MAX` | The type's concurrent session limit, from `infra/gcp/<type>.env` |
| busy | Runner VMs whose `/healthz` reports `active_sessions` above 0, read with `tart exec`, the way `make vm-status` does | From the orchestrator's `/metrics`, or the running executions (s1) |
| standby | Runner VMs up with no session | Same source as busy |
| backlog | The orchestrator's `queue_pending_sessions` and `pool_pending_sessions` | Same |
| queue wait | `session_queue_wait_seconds`' sum and count, the change since the last line | Same |

| Who writes it | How | Identity |
| --- | --- | --- |
| GCP orchestrator (`e2-micro` supervisor) | Its log, beside its memory lines, which already reach Cloud Logging | `agent-orchestrator`, which already writes logs |
| Mac host | A loop beside the orchestrator posts to the Logging API's `entries:write` | `mac-telemetry`, a service account that can only write logs. Its key is in the host Keychain, one key per host, and is passed to `openssl` on stdin to mint a token, never written to disk |

No VM or session sees either credential.

## Shape

Creates:
- `images/shared/capacity-line.sh`: turns an orchestrator's `/metrics` plus its slot counts into the capacity line; the GCP supervisor and the Mac host both use it, so it can't live in either one's scripts
- `scripts/capacity-report.sh`: the Mac host's loop (read, format, post to Cloud Logging); it holds a credential, so it stays out of `orchestrator-run.sh`
- `tests/unit/test_capacity_line.py`: tests for the line, against a fixture `/metrics` page
- `tests/unit/test_capacity_report.py`: tests for the Mac loop with fakes for `security`, `tart`, `openssl` and `curl`
Modifies:
- `images/cloud/orchestrator/supervisor.sh`
- `tests/unit/test_supervisor.py`
- `scripts/orchestrator-run.sh`
- `scripts/lib.sh` (guess)
- `.env.example`
- `Makefile.md`
- `runbooks/mac-host.md`
- `runbooks/rebuild.md`
- `runbooks/README.md`
- `tests/sessions/mac.md`
- `triage.yaml`
- `specs/gcp.md`
- `specs/design.md`
- `specs/README.md`
- `specs/mac-hosts.md`
- lolay/infrastructure: the `mac-telemetry` service account, the log-based metrics and the dashboard (guess: file names)

## Execution

Recommended: personal-plan-orchestrate, Opus high (rule 2). Two repos (the service account, metrics and dashboard are lolay/infrastructure's Terraform) and three PRs, and m1 and m2 can run at once: they share only `runbooks/mac-host.md`, in different sections. 9 steps: 1 `[deep]`, 4 `[exec]`, 4 `[fast]`, no `[xdeep]`. m1.s1 is `[deep]` because every field's source is an external contract (the orchestrator's metric names, the runner's `/healthz`, a GCP type's capacity) and a wrong guess draws a plausible but wrong dashboard.
Runner-up: this session (Execute), Opus high, if you'd rather take the agent-images work as one PR and the Terraform by hand.

## PRs

| # | PR | Branch | Base | Steps | Tier, risk | State | Driver |
|---|---|---|---|---|---|---|---|
| 1 | - | `feature/capacity-dashboard` (lolay/infrastructure) | `main` | m1.s5 | `[check]` `[security]` | - | |
| 2 | - | `feature/m1-capacity-lines` | `main` | m1.s1-s4, s6 | `[check]` `[security]` | - | |
| 3 | - | `feature/m2-headless-mac-hosts` | `main` | m2.s1-s3 | `[skim]` | - | |

PR 1's metrics read PR 2's line, so s1 fixes the line's format first. Either can merge first: a metric with no lines yet is empty, not broken. PR 3 has no ties to the others.

## Decision log

- 2026-12-08: Each Mac builds its own image; no registry (Owner). Q2 closed.
- 2026-12-08: Telemetry goes inside the orchestrators and runners with their own identities, nothing installed on a host (Owner). Replaces the per-host collector of the 2026-12-07 draft.
- 2026-12-08: The goal is a capacity dashboard by type over time: capacity, busy, backlog (Owner). So the source is the orchestrators, and per-session OpenTelemetry is deferred; no credential goes into a VM, which withdraws Q3.

## Deviations

None yet.

## Check-in queue

None yet.

## Steps

### ⬜ m1 - Capacity dashboard

A Cloud Monitoring dashboard in the lolay project shows, per runner type over time:
capacity, busy, standby, backlog, and queue wait. Mac and GCP types are on one page.

#### ⬜ s1 - [deep] Settle the capacity line

A design note under this spec's "Telemetry", from Anthropic's self-hosted runner
reference and Google's docs, with each claim's link. It covers:

- **The line's exact format:** one line, `key=value` fields, the same on both
  backends, so one log-based metric per field serves every type.
- **Where each field comes from.** Check every orchestrator and runner metric name
  against a real Mac host's `curl -s localhost:8080/metrics` and one runner VM's
  `/healthz`, which the Owner pastes.
- **A GCP type's capacity and busy count:** whether the orchestrator reports them, or
  where else they come from.
- **Turning the queue-wait histogram into per-minute numbers** a log-based metric can
  carry: the change in sum and count since the last line.
- **How a bash script on macOS mints an OAuth token** from a service account key with
  `openssl`, `curl` and `plutil` only, and calls `entries:write`.
- **The log-based metric and dashboard resources** in Terraform, and their cost at
  this volume (a few lines a minute).

If a claim can't be confirmed, write the one command the Owner runs to settle it, and
stop for that answer.

#### ⬜ s2 - [exec] The capacity line

`images/shared/capacity-line.sh` takes an orchestrator's `/metrics` page and the slot
counts its caller passes, and prints s1's line. A missing series prints as missing,
never as 0, so a broken scrape can't read as an idle pool. Tests: a fixture
`/metrics` page from s1, a missing series, and two calls in a row for the queue-wait
change. Check: `make pre-commit`.

#### ⬜ s3 - [fast] GCP orchestrator writes the line

`images/cloud/orchestrator/supervisor.sh` writes the capacity line per type each
interval, beside its memory line, with the capacity and busy sources s1 names. Extend
`tests/unit/test_supervisor.py` to assert the line for every type in
`infra/gcp/*.env`, not one named type (AGENTS.md "Tests that can fail"). Check:
`make pre-commit`.

#### ⬜ s4 - [exec] Mac host writes the line

`scripts/capacity-report.sh` runs every 60 seconds beside the orchestrator, started
and stopped with it by `scripts/orchestrator-run.sh`. Each run:
1. reads `RUNNER_MAX` and each runner VM's `/healthz` (through `tart exec`) and the
   orchestrator's `/metrics`;
2. builds the line with s2;
3. mints a token from the host's `gcp-telemetry-key` (Keychain, through `openssl` on
   stdin);
4. posts the line to Cloud Logging.

A host with no key skips the post and says so once in its log. A failed post logs once
and retries next interval. The loop never stops the orchestrator, and it ends with it.
The key and the token never reach a log, a process list or a VM.

Add the setting that names the GCP project to [.env.example](../.env.example) and
[Makefile.md](../Makefile.md). Add the Keychain entry to design.md's "Secrets in the
host Keychain" row. Tests: fakes for `security`, `tart`, `openssl` and `curl` that
reject unknown subcommands and malformed requests (AGENTS.md "Test fakes"). Cover no
key, a failed post, and the key's absence from every log line. Check:
`make pre-commit`.

#### ⬜ s5 - [exec] Service account, metrics and dashboard

In lolay/infrastructure's Terraform:
- **`mac-telemetry`:** a service account with only `roles/logging.logWriter`. Keys
  aren't made in Terraform, so key material stays out of its state. First check the
  org policy `iam.disableServiceAccountKeyCreation`. If it's enforced, stop and ask
  the Owner.
- **A log-based metric per field of s1's line,** labelled by `type` and `host`.
- **A Cloud Monitoring dashboard,** one row per type: capacity, busy and standby on
  one chart, then backlog, then queue wait (mean per minute).

Check: `terraform validate` and plan, and the Owner applies it.

#### ⬜ s6 - [fast] Runbook and session check

A "Capacity dashboard" section in [runbooks/mac-host.md](../runbooks/mac-host.md), and a
line in [gcp.md](gcp.md). It covers where the dashboard is, what each chart means, and
how to add a host. Adding a host means making its key with `gcloud` and running
`make secret-set NAME=gcp-telemetry-key`, which the Owner does, and nothing else.

Add a check to [tests/sessions/mac.md](../tests/sessions/mac.md): during a session,
the dashboard shows that host's busy count at 1 within two minutes. Add the monthly
GCP cost from s1 to "Costs and payback". Check: `make pre-commit`.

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
  (m1.s6).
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
- **Q3. How does a Mac VM get its telemetry key?** Withdrawn, 2026-12-08: the
  dashboard reads the orchestrators, so no key goes into a VM.
