# Mac run hosts

Status: draft, 2026-12-07. Next: the Owner's review. Owner: needed, approval.
Handle: dipper
Budget: about $35 for the run (API-equivalent). Spent: none.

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

Before buying, measure. Today the hosts log each VM's lifetime but nothing reports how
many sessions ran, for how long, or how often every slot was busy. m1 records that, and
its "minutes with every slot busy" and "sessions refused" figures show when another mini
is worth buying, and how many.

Not planned: fleet-wide make targets (`fleet-status`, `fleet-rollout` over SSH). With
three to six hosts, a rollout is one `make image-pull` and `make runner-stop` per host.
Build them when a rollout across the hosts becomes a chore, or past six hosts.

## Hardware

Sizing comes from the repo's defaults: two VMs at `VM_CPU=4` and `VM_MEMORY_GB=12`
([Makefile.md](../Makefile.md)), so 24 GB for the VMs plus about 8 GB for macOS, Tart and
the orchestrator. That makes 32 GB the right amount and 24 GB the floor (with
`VM_MEMORY_GB=10`). For disk, the image is about 150 GB. A rollout holds the old and new
image at once until `make image-prune`, and the VMs' writes are copy-on-write on top,
so 512 GB works and 1 TB gives headroom. Measure first: `du -sh ~/.tart` on a host
that runs today. A mini that runs short takes its own external NVMe drive (2 TB in a USB4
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

The pick is the lean setup: a dummy plug per mini, Screen Sharing and SSH, and a spare
monitor and keyboard for the rare day Screen Sharing can't reach a host. That's what
most Mac mini clusters run. An IP KVM buys less on a Mac than on a PC: there's no
firmware screen, and Recovery needs a hand on the power button. Add the KVM switch
only if you sit at the minis, and the IP KVM only if they're somewhere you can't
walk to.

| Item | Pick | Price seen | Why |
| --- | --- | --- | --- |
| KVM switch | 4-port HDMI + USB KVM with EDID emulation on every port | $130 to $325 ([generic, Newegg](https://www.newegg.com/p/1DJ-00Z3-000Y4) to [IOGEAR](https://iogear.com/products/gcs1794mdpkit)) | With EDID emulation, every Mac sees a monitor all the time, even when the switch isn't on it. That is the "emulator when the KVM isn't attached" job, so no separate dummy plugs. Check the spec sheet says emulation is per port, not just on the active one |
| IP KVM (optional) | [GL.iNet Comet](https://www.techradar.com/pro/phone-communications/gl-inet-comet-gl-rm1-review) on the KVM's console output | About $90 to $105 ([guide](https://computingforgeeks.com/best-ip-kvm-homelab/)) | Remote screen and keyboard for whichever Mac the switch is on, and switch ports with the KVM's keyboard hotkeys. Only worth it if the minis aren't where you sit. [PiKVM V4 Mini](https://shop.pimoroni.com/en-eu/products/pikvm-v4-mini) (about $275) if you want more features |
| Rack | A 10-inch desktop rack, 8U, with a 2U Mac mini shelf per mini and 1U for the KVM | About $150 to $300 all in; shelves vary most ([DeskPi RackMate review](https://www.servethehome.com/deskpi-rackmate-t0-4u-10in-rack-mini-review/), [3D-printed 2U M4 mounts](https://www.etsy.com/listing/4313008582/)) | Four minis and the KVM fit in about 9U, roughly 12 by 12 by 16 inches. 2U shelves leave the bottom air intake clear. Don't stack minis directly on each other, since that blocks the intake. A plain shelf with four minis side by side (20 inches wide) costs nothing |
| Cables | USB-A to USB-C adapters for the KVM's USB leads | About $15 | The M4 chassis has only USB-C. Check that the M6 is the same |
| Dummy plug (no KVM only) | HDMI EDID dummy plug | About $10 each | Only if you skip the KVM and Screen Sharing comes up at a bad resolution |

Mounts made for the M4 Mac mini fit the M6 only if it kept the M4's 5 by 5 inch
chassis. Check that before you order shelves. A UPS is optional: after a power cut, a
host with automatic restart and automatic login is back within minutes, and its
sessions requeue.

### Costs and payback

| | Lean | Desk kit | Desk kit + IP KVM |
| --- | --- | --- | --- |
| One-time, shared | $0 | About $300 (KVM $150, rack $150) | About $400 |
| Per mini | $1,515 (mini, adapter) | $1,555 (plus a shelf) | $1,555 |
| Four minis | About $6,060 | About $6,520 | About $6,620 |

Power is about $3 a month per mini (around 25 W average).

The payback compares one mini, two sessions, with buying the same two sessions
elsewhere, using the desk kit's per-mini cost plus a quarter of the shared kit
(about $1,630):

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
- `scripts/runner-usage.sh`: the report reads a new log and has no existing home; `vm-status.sh` is live state, not history
- `tests/unit/test_runner_usage.py`: tests for the new script, beside the other host-script tests
- `tests/unit/fixtures/usage.jsonl` (guess): the report's fixture
Modifies:
- `scripts/lib.sh`
- `hooks/spawn-runner`
- `scripts/runner-once.sh`
- `tests/unit/test_spawn_runner.py`
- `tests/unit/test_host_runners.py` (guess: runner-once coverage)
- `Makefile`
- `Makefile.md`
- `triage.yaml`
- `.env.example`
- `runbooks/mac-host.md`
- `runbooks/rebuild.md`
- `runbooks/README.md`
- `specs/README.md`
- `specs/mac-hosts.md`

## Execution

Recommended: this session, Sonnet high (`[exec]` is the highest tier). One repo, one PR of about 400 lines, 5 steps in 2 prospective waves (m1 code, m2 docs), no `[deep]` or `[xdeep]` (rule 1, direct-sized by waves).
Runner-up: personal-plan-orchestrate, Opus high, with m1 and m2 as two PRs, if the diff passes about 400 changed lines or Q3's signal needs a design of its own.

## Steps

### ⬜ m1 - Usage report

`make runner-usage` on a run host says, per day: sessions, session-hours, the
average and longest session, peak concurrent sessions, minutes with every slot busy,
and sessions refused because every slot was busy.

#### ⬜ s1 - [exec] Usage events

Add a `usage_event <event> key=value...` helper to [scripts/lib.sh](../scripts/lib.sh)
that appends one JSON line to `build/logs/usage.jsonl`: UTC time, host label
(`RUNNER_LABEL_PREFIX`), the event, and its fields. Callers:

- [hooks/spawn-runner](../hooks/spawn-runner): `spawned` (vm, order id, session id when
  the orchestrator sets one), and `refused` (max) where it fails with "all runner VMs
  are busy".
- [scripts/runner-once.sh](../scripts/runner-once.sh): `session_started` (vm, session
  id) when its wait loop first sees the VM serving a session, by the signal Q3 settles,
  and `vm_deleted` (vm) next to its "deleted" log line.

Never write the work order or anything from it beyond the ids the hook already logs.
A failed write must not fail the hook or the runner job. Tests: extend
[tests/unit/test_spawn_runner.py](../tests/unit/test_spawn_runner.py) for `spawned`
and `refused`, and add runner-once coverage for `session_started` and `vm_deleted`.
Each test fails when its write is removed (AGENTS.md "Tests that can fail"). Check:
`make pre-commit`.

#### ⬜ s2 - [exec] `make runner-usage`

Add `scripts/runner-usage.sh` and a `runner-usage` target (`SINCE=7d` default) that
reads `build/logs/usage.jsonl` with bash and awk, since run hosts don't require
python3 or jq ([mac-host.md](../runbooks/mac-host.md), "Requirements"). It prints one row
a day plus a total for the columns m1 names. A session's length runs from
`session_started` to its VM's `vm_deleted`, so standby time doesn't count. "Every slot
busy" is time with `RUNNER_MAX` VMs in a session at once. Document the target in
[Makefile.md](../Makefile.md) and add a short "Usage" section to
[runbooks/mac-host.md](../runbooks/mac-host.md) saying to run it on each host and what
to read for the buy decision. Test it against a fixture `usage.jsonl` covering a
standby VM, overlapping sessions and a refusal. Check: `make pre-commit`.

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
and in [.env.example](../.env.example) give a `REGISTRY` example for it. Record the
measured pushed size of `agent-macos` in this spec's "Hardware" in place of "about 150
GB". If Q2 picks a registry new to the repo, add a [docs/versions.md](../docs/versions.md) or
[Makefile.md](../Makefile.md) line only where a setting changes. Check: links resolve, and
`make pre-commit` passes.

## Open questions

- **Q1. Which Mac mini?** (a) M6, 32 GB, 512 GB, $1,499 (Recommended): runs two VMs
  at the repo's default 12 GB with room for the host, and is the cheapest per session
  without a per-host setting. (b) M6, 24 GB, 512 GB, $1,299, with `VM_MEMORY_GB=10`:
  saves $200 a mini, at the cost of tighter VMs. (c) M6, 32 GB, 1 TB, $1,799: only if
  a rollout runs out of disk at 512 GB.
- **Q2. Which registry for `make publish`?** (a) A private GitHub Container Registry
  package in `lolay` (Recommended): no new service, and `tart push` and `tart pull`
  use `gh`'s login. Check GHCR's current storage and transfer billing for private
  packages against the measured image size first. (b) GCP Artifact Registry in the
  existing project: storage is cheap, but every pull leaves GCP over the internet, at
  about $0.12 a GB, per host, per rollout. (c) No registry, build on every host: no
  cost, but each build takes a VM slot for about an hour, and the 16 GB iMac can't
  build at all.
- **Q3. What marks a session start on a runner VM?** m1.s1 needs to know when a
  standby VM starts serving a session. (a) Poll the guest runner's `/healthz` in
  runner-once's wait loop (Recommended, if it reports a session): it's already
  reached with `tart exec curl` (`make vm-status`), and polling once a minute is
  accurate enough. (b) Watch the guest runner's log (`build/logs/runner-N.guest.out`)
  for the line it writes when it claims a session. To decide, paste the output of
  `make vm-status VM="runner-1 runner-2"` taken while one VM is in a session and the
  other is on standby, plus the guest log lines around a session start.
