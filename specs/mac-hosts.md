# Mac run hosts

Status: check-in, 2026-12-30 00:30 UTC. PRs 6, 1 and 2 merged, PR 2 applied. C8 answered: m1.s3 (PR 7) is new. m2 to m5 wait on C7. No unit running. Owner: needed, 3 items to walk.
Run branch: `run/mac-hosts`
Root: session_01U87if7YnmKd3yoW33AFEjS https://claude.ai/code/session_01U87if7YnmKd3yoW33AFEjS
Handle: dipper
Budget: about $110 for the run (API-equivalent). Spent ~$14+ as of check-in 1 (root $14; three drivers and one subagent, unknown: the harness shows no figure for them).

## Goal

Add more `mac` capacity than the M1 MacBook and M1 iMac give today by adding Mac minis
as run hosts. Each host adds two sessions, which is Apple's limit
([design.md](design.md), "Constraints"), so four minis add eight. Each mini sits
headless on a desk, comes back on its own after a power cut, and builds its own image
the way the Macs do today. Scheduling across hosts already works: each host runs its
own orchestrator against the same `mac` environment, and runner labels carry the
host's name (`RUNNER_LABEL_PREFIX`).

Before buying, measure. The Owner's goal (2026-12-08): a dashboard of self-hosted
capacity by runner type over time (what's there, what's in use, what's backlogged),
plus general usage tracking from the Claude client itself. It starts in the Owner's
own (lolay) GCP project, with nothing installed on a host. It has three sources, each
in a plain format, so Agerpoint can later send the same data to Datadog:

1. **Capacity lines.** Every orchestrator writes one line per type each minute to
   Cloud Logging: capacity, busy, standby, backlog (sessions queued with no slot),
   queue wait, and for a Mac host its free disk and image age. Backlog and queue wait
   say when another mini is worth buying.
2. **Session telemetry.** Every session's Claude Code exports OpenTelemetry to Google's
   Telemetry API: sessions, active time, cost, tokens, commits and pull requests, and
   an event per API request and tool call. Each session is tagged with where it ran
   (`runner.type`, `runner.host`, `runner.vm`, `image.version`), so usage splits by
   type and host. Prompt and response text stay redacted.
3. **Runner lifecycle events.** Each VM or execution's clone, ready (with boot
   seconds), session start and end, deletion and failures: configure failed, the
   watchdog's terminate, idle release, the 480-minute kill. These show slow boots and
   flaky hosts.

Log-based metrics turn the lines and events into time series, kept for 24 months, and
one Cloud Monitoring dashboard shows all three per type.

Telemetry is opt-in. Anyone running this repo without GCP, or without the setting,
gets today's behavior: with `TELEMETRY_GCP_PROJECT` empty (the default), no loop
starts, no event is queued, no key goes into a VM, and no session has telemetry on.
A Mac host with the setting but no key in its Keychain does the same and says so
once in its log.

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

m1.s1 settles every format and source here before anything is built.

**Off unless set:** every source checks `TELEMETRY_GCP_PROJECT` (in `.env` on a Mac,
`infra/gcp/project.env` on GCP; m1.s1 confirms the name), and on a Mac the
`gcp-telemetry-key` Keychain item too. Missing either, it skips quietly: nothing
fails, nothing retries, nothing is written to disk to send later.

**Capacity line:** one per type per orchestrator per minute.

| Field | Mac host | GCP type |
| --- | --- | --- |
| `type`, `host` | `mac`, `RUNNER_LABEL_PREFIX` | The type's name, `gcp` |
| capacity | `RUNNER_MAX` | The type's concurrent session limit, from `infra/gcp/<type>.env` |
| busy | Runner VMs whose `/healthz` reports `active_sessions` above 0, read with `tart exec`, the way `make vm-status` does | From the orchestrator's `/metrics`, or the running executions (s1) |
| standby | Runner VMs up with no session | Same source as busy |
| backlog | The orchestrator's `queue_pending_sessions` and `pool_pending_sessions` | Same |
| queue wait | `session_queue_wait_seconds`' sum and count, the change since the last line | Same |
| disk free, image age | Free space on the Tart volume; `agent-macos`'s build date | None: Cloud Run has no host |

**Session telemetry:** Claude Code's metrics and events over OTLP `http/protobuf` to
`telemetry.googleapis.com`. The bearer token comes from an `otelHeadersHelper` script
that Claude Code runs every 29 minutes.

**Lifecycle events:** one line per event, the same format on both backends.

| Source | Sends | Identity |
| --- | --- | --- |
| GCP orchestrator (`e2-micro` supervisor) | Capacity lines, and its reaper's lifecycle events, to its log, which already reaches Cloud Logging | `agent-orchestrator`, which already writes logs |
| GCP session | Session telemetry | `agent-runner`'s token from the metadata server, which sessions already reach for the buckets ([gcp.md](gcp.md)), plus the Telemetry API's writer role |
| Mac host | Capacity lines and lifecycle events, from one loop beside the orchestrator, to the Logging API's `entries:write` | `mac-telemetry`, with only the log and telemetry writer roles. Its one key, shared by every Mac host (C8), is in each host's Keychain, and is passed to `openssl` on stdin to mint a token, never written to disk |
| Mac session | Session telemetry | The same key, written into the VM by `vm-configure` at start (Q3) |

What a session can reach changes: a Mac session can read the telemetry key in its
VM, and a GCP session's `agent-runner` token can write telemetry. Both can only
write metrics and logs, never read them. The worst a session can do is write junk
data or run up ingestion cost. [secrets.md](secrets.md) records that
exception when m3 lands.

## Shape

Creates:
- `images/shared/gcp-token.sh`: mints an access token from the metadata server or a service account key; the Mac host loop and the session helper both need it, and no script does this today
- `images/shared/claude/otel-headers.sh`: the `otelHeadersHelper` script, a thin wrapper that prints `gcp-token.sh`'s token as headers
- `images/shared/capacity-line.sh`: turns an orchestrator's `/metrics` plus its slot counts into the capacity line; the GCP supervisor and the Mac host both use it
- `scripts/telemetry-report.sh`: the Mac host's loop (capacity line, queued lifecycle events, posted to Cloud Logging); it holds a credential, so it stays out of `orchestrator-run.sh`
- `tests/unit/test_gcp_token.py`, `tests/unit/test_capacity_line.py`, `tests/unit/test_telemetry_report.py`: tests for the new scripts
Modifies:
- `images/shared/claude/settings.json`
- `images/cloud/orchestrator/supervisor.sh`
- `images/cloud/runner/merge-settings.sh` (guess)
- `scripts/cloud/job-spec.sh` (guess: the GCP runner's resource attributes)
- `scripts/orchestrator-run.sh`
- `scripts/runner-once.sh`
- `scripts/vm-configure.sh`
- `hooks/spawn-runner`
- `scripts/lib.sh`
- `.env.example`
- `Makefile.md`
- `tests/unit/test_supervisor.py`, `test_host_runners.py`, `test_spawn_runner.py`, `test_shared_runner.py`
- `runbooks/mac-host.md`, `runbooks/rebuild.md`, `runbooks/README.md`
- `tests/sessions/mac.md`, `tests/sessions/linux.md`
- `triage.yaml`
- `specs/gcp.md`, `specs/design.md`, `specs/secrets.md`, `specs/README.md`, `specs/mac-hosts.md`
- lolay/infrastructure: the APIs, `mac-telemetry`, `agent-runner`'s role, the log-based metrics and the dashboard (guess: file names)

## Execution

Recommended: personal-plan-orchestrate, Opus high (rule 2). Two repos and six PRs; m6 (the Mac minis) runs alongside the telemetry chain. 15 steps: 1 `[deep]`, 9 `[exec]`, 5 `[fast]`, no `[xdeep]`. m1.s1 is `[deep]` because every source is an external contract (the orchestrator's metric names, the runner's `/healthz`, the Telemetry API's required attributes and role, `otelHeadersHelper` on a self-hosted runner), and a wrong guess draws a plausible but wrong dashboard or drops data with no error.
Runner-up: none worth it at this size. One session would carry two repos and six PRs in one context.
Chosen: personal-plan-orchestrate, Opus high (2026-12-15).

## PRs

| # | PR | Branch | Base | Steps | Tier, risk | State | Driver |
|---|---|---|---|---|---|---|---|
| 1 | [#208](https://github.com/lolay/agent-images/pull/208) | `feature/telemetry-design` | `main` | m1.s1 | `[study]` | merged, `ab26404` | session_01U87if4WYVviqJGozPhdSVj |
| 2 | [lolay/infrastructure#327](https://github.com/lolay/infrastructure/pull/327) | `feature/telemetry-infra` (lolay/infrastructure) | `main` | m1.s2 | `[check]` `[security]` | merged, `621df8a`; applied (run 52644942583) | session_01U87if73txgZ1TgsFv1Fnqs |
| 3 | - | `feature/m2-capacity-lines` | `main` | m2.s1-s4 | `[check]` `[security]` | - | |
| 4 | - | `feature/m3-session-telemetry` | `feature/m2-capacity-lines` | m3.s1-s3 | `[check]` `[security]` | - | |
| 5 | - | `feature/m4-lifecycle-events` | `feature/m2-capacity-lines` | m4.s1-s2, m5.s1 | `[check]` | - | |
| 7 | - | `feature/mac-telemetry-identity` (lolay/infrastructure) | `main` | m1.s3 | `[check]` `[security]` | - | |
| 6 | [#207](https://github.com/lolay/agent-images/pull/207) | `feature/m6-headless-mac-hosts` | `main` | m6.s1-s3 | `[skim]` | merged, `6b56360` | session_01U87if56Cox3ACvZoKmb7Gx |

PR 1 merges first: every later PR builds to its note. PRs 3 to 5 then follow it, and PR 2 waits on nothing but the note. Data shows up once PR 2 is applied. PR 6 has no ties to the others.

## Decision log

- 2026-12-08: Each Mac builds its own image; no registry (Owner). Q2 closed.
- 2026-12-08: Telemetry goes inside the orchestrators and runners with their own identities, nothing installed on a host (Owner). Replaces the per-host collector of the 2026-12-07 draft.
- 2026-12-08: Telemetry is opt-in: with `TELEMETRY_GCP_PROJECT` empty, or a Mac host with no key, every source skips quietly and behaves as today, so installs without GCP are unaffected (Owner).
- 2026-12-08: The Mac VM's telemetry key goes in through `vm-configure` at VM start, the same path as the environment secret, not the image (Owner). Q3 closed.
- 2026-12-08: The goal is a capacity dashboard by type over time (capacity, busy, backlog), plus Claude Code's per-session usage telemetry, runner tags, and runner lifecycle events (Owner).
- **D1, reversible: m1.s1's design note is its own spec, `specs/telemetry.md`, not a section of this file.** m1.s1 says "under this spec's Telemetry", but only the root writes this file and code PRs never touch it, so PR 1 carries the note as `specs/telemetry.md` (plus its `specs/README.md` row), and this file's "Telemetry" section links it once PR 1 merges. It is also the living spec for the capability after the run. Undo: fold the note into this file's "Telemetry" section in the closing PR and delete `specs/telemetry.md`. PR 1.
- **D2, reversible: m6.s1 names the telemetry key without a link.** m6.s1 links m5.s1's "Telemetry" section, which PR 5 writes later, and its check says every link resolves. PR 6 says the key is optional (only with telemetry on) in plain text; PR 5 adds the link when it adds the section. Undo: none needed once PR 5 lands. PR 6.
- **D3, reversible (PR 6's driver), confirmed (C1): the power checks are their own `Power` group in `triage.yaml`, not under `Restarts`.** Undo: move the two items into `Restarts`. PR 6.
- **D4, reversible (PR 6's driver), confirmed (C1): the checks run `sh -c "pmset -g | grep -Eq ..."`, not triage's `matches:`.** How `matches:` treats multi-line output wasn't confirmed. It is RE2 on the whole stdout, so `(?m)^...` anchors per line (checked on triage v0.5.0); the docs don't say so, filed as lolay/triage#17. Undo: swap in `matches: '(?m)^\s*sleep\s+0\b'` and its `autorestart` twin. PR 6.
- **D5, reversible (PR 6's driver), confirmed (C1): the headless section is a `###` under "Run", after "After a host restart" and before "Over SSH".** As the step says. Undo: move it to the end as a `##`. PR 6.
- **D6, reversible (m1.s1's author), confirmed (C9): the note's twelve design calls.** Listed in PR 1's description under "Decisions to confirm": one `agent-telemetry v=1 event=<name> ...` line format for capacity and events; GCP `capacity=-` (no type sets a session limit); GCP busy from `pool_active_sessions`; the real `claude_code_self_hosted_orchestrator_` series names; `TELEMETRY_GCP_PROJECT` kept, plus an optional Mac `TELEMETRY_GCP_LOCATION`; `gcp-token.sh` prefers a key on stdin; one lifecycle counter by `event`; the dashboard grouped by `type`; cumulative temporality with repository attributes; `otel-headers.sh` under `images/shared/claude/hooks/`; lines in `textPayload` with the supervisor posting through `entries:write`; Cloud Run events from the entrypoint, Compute Engine's from the reaper. Undo: edit the note before PR 1 merges. PR 1. PR 1's review round amended call 6 (`gcp-token.sh` mints from a key only with `--key-stdin`) and added three: Mac events are one spool file each in `build/telemetry-spool/`, named by `insertId`; a Mac VM that stops answering prints `busy=- standby=-`; the Compute Engine reaper dedupes with a `/dev/shm` state file.
- **D7, reversible: m1.s1's follow-ups go into the later steps' briefs, not new steps.** m2.s1's `gcp-token.sh` shares `hooks/gcp/lib.sh`'s metadata-token code rather than copying it (AGENTS.md "One source per fact"); m4.s2 passes the hook's spawn time so Cloud Run's `boot_s` counts the cold start; m4 finds a log path for the android guest's session events; the note's `images/shared/telemetry-events.sh` is the one source of the line format for m2 and m4; m4 adds the VM `ready` marker and the spool helper; m3.s3's `secrets.md` entry records that a writer identity can forge capacity and lifecycle lines, not only junk data. Undo: drop the line from the brief. PRs 3 to 5.
- **D8, reversible, applied with PR 2, confirmed (C6): PR 2 adds the 731-day log bucket and leaves out `mac-telemetry`.** The bucket is C6's recommendation and costs cents; `mac-telemetry` waits on C8, since without a key it has no use. Undo: drop `google_logging_project_bucket_config` and its sink before the merge (merging applies the stack), or add the account in a follow-up once C8 is answered. PR 2.
- **D9, reversible (PR 2's driver), confirmed (C10): nine Terraform calls, in PR 2's "Decisions to confirm".** PromQL charts repeated per monitored resource type (`telemetry_resource_types`), unverified until data flows; `runner_type` a free-text regex variable, no type list; the bucket in `global`; `_Default` keeps its own 30-day copy; two extra charts (Mac free disk, image age); `prevent_destroy` on the bucket; `TELEMETRY_GCP_PROJECT` appended last in the output keys; `idle_release` counted among failures; Google's dashboard defaults spelled out against drift. Undo: edit `telemetry.tf`, its variables or the template before the merge. PR 2.

## Deviations

1. **env: the doctor and the gate in an Anthropic cloud session.** Plan: `make doctor` then `make pre-commit`. Reality: this container is not a runner image (`AGENT_TYPE` unset), so `make doctor` takes the Linux host profile (VT-x, LXD, systemd), which can't pass here, and `triage`, `shellcheck` and `shfmt` aren't installed. Did: `GOBIN=/usr/local/bin go install github.com/lolay/triage@v0.5.0`, then `scripts/ci/install-lint-tools.sh /usr/local/bin` (CI's pinned shellcheck 0.11.0 and shfmt 3.15.0; Ubuntu's shellcheck 0.9.0 fails `cloud-lint` on main), then `AGENT_TYPE=linux make doctor` (the session profile, what `make pre-commit` needs) and `AGENT_TYPE=linux make pre-commit`: both green on main at `991a1cc`. Every brief carries these lines.
2. **No root merges.** Plan: silent. Reality: `AGENTS.md` on main has no `Merge deploys:` line, so the merge gate clears nothing and every PR waits for the Owner; `main`'s ruleset requires the `gate` check and squash merges. Did: every PR goes to the walk as a `merge` item once it is merge-ready.
3. **env: children get none of the personal plugin's skills.** Plan: a driver loads `personal-plan-orchestrate` and `personal-ship-it`. Reality: PR 6's driver had neither, nor `plan-models.md`, so it ran the ship flow by hand and built its `[fast]` steps on Sonnet. Did: later driver prompts carry the model map (`[deep]` opus high, `[exec]` sonnet high, `[fast]` haiku medium), the ship-it essentials (draft, `Review tier:` line and area tags, `/code-review` at the tier's level, `/security-review` for `[security]`, CI, ready) and the worker brief inline.
4. **env: commit subjects must be Conventional Commits.** Plan: step commits as `<step id> <subject>`. Reality: a commit hook refuses that. Did: subjects are `<type>(<scope>): <step id> <subject>` (`docs(specs): m1.s1 write the telemetry design note`); every brief says so.
5. **The spec's retention and cost were wrong.** Plan: log-based metrics kept 24 months, cost not stated. Reality (m1.s1, with Google's docs): metrics are kept 6 weeks, and the nine per-minute capacity metrics cost about $20 to $35 a month. Did: C6 for the Owner; the Goal and the capacity table's short metric names get fixed in the closing PR once C6 is answered, with the rest of the note's list of differences (one metric per event, a row per type, the helper's path, capacity from `infra/gcp/<type>.env`, `logWriter`).
6. **Merging PR 2 is the apply.** Plan: "the Owner applies it". Reality: `stacks/lolay/gcp/agents` is a `main` stack in lolay/infrastructure's `stacks.tsv`, so `apply.yml` applies it when PR 2 merges, and that repo's AGENTS.md has an agent never merge there. Did: nothing changes for the run; C10 says so when PR 2 is merge-ready.
7. **The Mac key conflicts with lolay/infrastructure's rules.** Plan: `mac-telemetry` with a key the Owner makes by hand (m1.s2, m5.s1). Reality: that repo's AGENTS.md rule 3 says "never create a service account key", and `estate/variables.tf:158` lists `iam.disableServiceAccountKeyCreation` among the org's constraints. Did: stopped the line on the Mac key (C8); PR 2 builds without the account (D8); the Mac steps stay parked. Resolved by C8: a scoped exception with one shared key, m1.s3.
8. **A child stalls on a permission prompt.** Plan: children run unattended in auto mode. Reality: PR 2's driver sat on a Bash permission prompt (a scratch render that began with `rm -rf` of its own scratch dir) from 09:07 to 09:48 UTC, found by the fallback wake. Did: interrupted it and told it to check the template without that command, and to report `blocked` naming any command that prompts. Later prompts carry that line.

## Check-in queue

### C1 Merge PR 6 (#207), headless Mac mini hosts
Kind: merge
Rec: (a) merge it as built, which confirms D3 to D5 (C2): `[skim]`, runbooks and two warn-only doctor checks, gate green (b) change something first: say what (c) hold
Outcome: decided: merge (the Owner merged #207 on GitHub, 2026-12-30), as built: D3 to D5 confirmed
Note: Merged by the Owner as `6b56360`.

### C2 Confirm PR 6's layout calls (D3 to D5)
Kind: decision
Rec: (a) keep all three as built (b) change one: say which
Outcome: decided with C1: D3 to D5 confirmed
Note:

### C9 Merge PR 1 (#208), the telemetry design note
Kind: merge
Rec: (a) merge it once you've reviewed it, which confirms the note's design calls (D6, C5) (b) change some calls first: say which, and its driver reworks the note (c) hold
Outcome: decided: merge (the Owner merged #208 on GitHub, 2026-12-30), as built: D6 confirmed
Note: Merged by the Owner as `ab26404`.

### C5 Confirm the note's design calls (D6) when you review PR 1
Kind: decision
Rec: (a) accept the twelve calls as written in PR 1's "Decisions to confirm" (b) change some: say which, and PR 1's driver reworks the note before it merges
Outcome: decided with C9: D6 confirmed
Note:

### C6 Two-year retention for the capacity data
Kind: decision
Rec: (a) the 731-day log bucket with Log Analytics for the telemetry lines (about $0.15 a month after two years), log-based metrics for the live dashboard; PR 2 already has it (D8) (b) send the capacity numbers as OTLP gauges (24-month metric retention, cuts the $20 to $35 a month, more code in m2) (c) accept 6 weeks
Outcome: decided: (a) keep the 731-day log bucket, log-based metrics for the live dashboard (Owner, 2026-12-30); D8 confirmed
Note: PR 2 merged with the bucket (D8), so (a) is what's live now; (b) or (c) is a follow-up PR in lolay/infrastructure, and (c) first lifts the bucket's `prevent_destroy`.

### C10 Merge PR 2 (lolay/infrastructure#327), which applies the agents stack
Kind: one-way
Rec: (a) merge it after C6, confirming its nine calls (D9): the plan adds 16 resources, changes and destroys nothing, and costs about $20 to $35 a month; then open the dashboard once data flows (b) change something first: say what (c) hold until C8 is decided
Outcome: decided: go (the Owner merged lolay/infrastructure#327, 2026-12-30), as built: D9 confirmed
Note: Merging runs `apply.yml` on `lolay-agents`. A blank Claude Code chart after the first session means the note's Unconfirmed item 10 (metric names); a 403 naming `serviceusage.services.use` on a session export means item 9 (`roles/serviceusage.serviceUsageConsumer` for `agent-runner`). Both are follow-ups, not blockers.

### C8 How a Mac host gets a GCP identity for telemetry
Kind: one-way
Rec: (a) a scoped exception: one key per host for `mac-telemetry` (write-only telemetry and log roles), a project-level override of `iam.disableServiceAccountKeyCreation` for `lolay-agents` (the precedent is `project.tf:75`) and an exception line in lolay/infrastructure's rule 3, as the plan assumed (b) no Mac telemetry from hosts or sessions: GCP types only, and Mac capacity stays in `make vm-status` (c) Workload Identity Federation from some Mac-side issuer: more design, and Tart VMs have no issuer today
Outcome: decided: (a), amended: one key shared by every Mac host, not one per host (Owner, 2026-12-30). The work is m1.s3, PR 7
Note: Q3 decided the key's path into a VM; this is whether the key may exist at all. PR 1's review adds that a writer identity can forge capacity and lifecycle lines anywhere in the project's logs.

### C7 Live check (m1): settle the note's unconfirmed host facts
Kind: decision
Rec: (a) on the MacBook, run items 1, 2, 4 to 8 of `specs/telemetry.md`'s "Unconfirmed" list (item 3 is one `gcloud logging read`) and paste the output; m2 to m4 build once it's in, and items 9 and 10 wait for PR 2's apply (b) build m2 to m4 on the note's assumptions now and check them on a host afterwards, accepting rework if one is wrong
Outcome: pending
Note:

### C3 Live check (m6): run the new doctor checks on the MacBook
Kind: decision
Rec: (a) on the MacBook run `make doctor` (both `Power` checks warn), then `sudo pmset -a sleep 0 autorestart 1` and `make doctor` again (both green), then put your settings back; batch it with the m1.s1 host commands if any come up (b) skip: the checks are warn-only
Outcome: pending
Note:

### C4 `specs/design.md` still says hosts are Macs with a display
Kind: fix
Rec: (a) fold a one-line fix into PR 5's docs step (m5.s1) so it lands with the Telemetry docs (b) a separate tiny PR now (c) drop it
Outcome: pending
Note:

## Steps

### m1 - Telemetry design and infrastructure

The formats every later milestone builds to, and the GCP resources they write into.

#### ✅ s1 - [deep] Telemetry design note (done)
State: done `fe5cca0`, PR 1. `specs/telemetry.md` (D1): one line format for capacity and events, the real orchestrator series names, token minting, session OTLP setup, Terraform resources, retention and cost; ten claims unconfirmed, each with its Owner command (C7).

A design note under this spec's "Telemetry", from Anthropic's self-hosted runner and
monitoring docs and Google's docs, with each claim's link:

- **Capacity line:** the exact `key=value` format, the same on both backends, and
  where each field comes from. Check every orchestrator and runner metric name against
  a real Mac host's `curl -s localhost:8080/metrics` and one runner VM's `/healthz`,
  which the Owner pastes. Say how a GCP type's capacity and busy count are read, and
  how the queue-wait histogram becomes per-minute numbers (the change in sum and
  count since the last line).
- **Lifecycle events:** the event names, their fields, and where each is emitted.
- **Session telemetry:** the endpoint, the resource attributes and headers the
  Telemetry API requires (`gcp.project_id`, the location label), the writer role,
  and whether `otelHeadersHelper` and the `env` block in the user settings the images
  ship take effect on a self-hosted runner.
- **Minting tokens:** how `gcp-token.sh` mints an OAuth token from a service account
  key with `openssl`, `curl` and `plutil` only, and when to take one from the
  metadata server instead.
- **Infrastructure:** the Terraform resources for m1.s2, and the monthly cost at this
  volume.

If a claim can't be confirmed, write the one command the Owner runs to settle it, and
stop for that answer.

#### ✅ s2 - [exec] GCP resources (done)
State: done `b229c75`, PR 2. Plan: 16 to add, 0 to change: the Telemetry API, `roles/telemetry.writer` for `agent-runner`, 11 log-based metrics, the 731-day bucket and its sink, one dashboard; `TELEMETRY_GCP_PROJECT` in the outputs. No `mac-telemetry` (C8).

In lolay/infrastructure's Terraform:
- **APIs:** enable the Telemetry API.
- **`agent-runner`:** give it the Telemetry API's writer role.
- **`mac-telemetry`:** a service account with only `roles/logging.logWriter` and the
  telemetry writer role. Keys aren't made in Terraform, so key material stays out of
  its state. First check the org policy `iam.disableServiceAccountKeyCreation`. If
  it's enforced, stop and ask the Owner.
- **Log-based metrics:** one per capacity field and one per lifecycle event, labelled
  by type and host.
- **One Cloud Monitoring dashboard,** a row per type:
  - capacity, busy and standby on one chart, then backlog, then queue wait;
  - sessions, active hours, cost and tokens from Claude Code's metrics;
  - VM boot seconds and failures by event.

Check: `terraform validate` and plan, and the Owner applies it.

#### ⬜ s3 - [exec] Mac host identity
State: todo. C8 (a), amended: one key shared by every Mac host.

In lolay/infrastructure, on `lolay-agents` only:
- **`mac-telemetry`:** a service account with only `roles/logging.logWriter` and
  `roles/telemetry.writer`.
- **Key policy:** a project-level override of `iam.disableServiceAccountKeyCreation`
  for `lolay-agents`, beside the one at `project.tf:75`, with a comment naming
  `mac-telemetry` as the reason.
- **Rule 3:** one line in `AGENTS.md` naming `mac-telemetry`'s one key as the
  exception.
- **No key in Terraform.** The PR description gives the Owner the fish commands to
  make the one key after the apply and load it into each Mac host's Keychain.

Done when the plan adds the account, its two bindings and the override and nothing
else, and the PR is merge-ready.

### ⬜ m2 - Capacity lines

Every orchestrator writes the capacity line each minute.

#### ⬜ s1 - [exec] Token minting
State: parked, C7: host facts unconfirmed. Its Mac half also needs m1.s3's identity (C8).

`images/shared/gcp-token.sh` prints an access token. It takes the token from the
metadata server when it can reach it. Otherwise it mints one from a service account
key read on stdin, using s1's method. It never prints or logs the key. Tests: fakes
for `curl` and `openssl` that reject malformed requests (AGENTS.md "Test fakes").
Cover the metadata path, the key path, neither, and an error from Google. Check:
`make pre-commit`.

#### ⬜ s2 - [exec] The capacity line
State: parked, C7: host facts unconfirmed. Its Mac half also needs m1.s3's identity (C8).

`images/shared/capacity-line.sh` takes an orchestrator's `/metrics` page and the slot
counts its caller passes, and prints m1.s1's line. A missing series prints as missing,
never as 0, so a broken scrape can't read as an idle pool. Tests: a fixture
`/metrics` page from m1.s1, a missing series, and two calls in a row for the
queue-wait change. Check: `make pre-commit`.

#### ⬜ s3 - [fast] GCP orchestrator writes the line
State: parked, C7: host facts unconfirmed. Its Mac half also needs m1.s3's identity (C8).

`images/cloud/orchestrator/supervisor.sh` writes the capacity line per type each
interval, beside its memory line, with the sources m1.s1 names. Extend
`tests/unit/test_supervisor.py` to assert the line for every type in
`infra/gcp/*.env`, not one named type (AGENTS.md "Tests that can fail"). Check:
`make pre-commit`.

#### ⬜ s4 - [exec] Mac host writes the line
State: parked, C7: host facts unconfirmed. Its Mac half also needs m1.s3's identity (C8).

`scripts/telemetry-report.sh` runs every 60 seconds beside the orchestrator, started
and stopped with it by `scripts/orchestrator-run.sh`. Each run:
1. reads `RUNNER_MAX`, each runner VM's `/healthz` (through `tart exec`), the
   orchestrator's `/metrics`, free disk and `agent-macos`'s build date;
2. builds the line with s2;
3. gets a token from s1, with the host's `gcp-telemetry-key` from the Keychain on
   stdin;
4. posts the line to Cloud Logging, with any lifecycle events m4 has queued.

With `TELEMETRY_GCP_PROJECT` empty, `orchestrator-run.sh` doesn't start the loop.
With it set and no key, the loop skips the post and says so once in its log. A failed post keeps
the queued events and retries next interval. The loop never stops the orchestrator,
and it ends with it. The key and the token never reach a log, a process list or a VM.

Add the GCP project setting to [.env.example](../.env.example) and
[Makefile.md](../Makefile.md). Add the Keychain entry to design.md's "Secrets in the
host Keychain" row. Tests: fakes for `security`, `tart`, `openssl` and `curl` that
reject unknown subcommands and malformed requests. Cover no key, a failed post that
keeps its events, and the key's absence from every log line. Check:
`make pre-commit`.

### ⬜ m3 - Session telemetry

Every session, Mac and GCP, exports Claude Code's metrics and events, tagged with
where it ran.

#### ⬜ s1 - [exec] Header helper and settings
State: parked, C7: host facts unconfirmed. Its Mac half also needs m1.s3's identity (C8).

`images/shared/claude/otel-headers.sh` prints m1.s1's headers as JSON, with a token
from `gcp-token.sh` (the metadata server on GCP, the VM's key on a Mac). With neither,
it exits non-zero and prints nothing. `images/shared/claude/settings.json`, which
every image ships, gets only `otelHeadersHelper`, which Claude Code calls only with
telemetry on. Telemetry itself (`CLAUDE_CODE_ENABLE_TELEMETRY`, the OTLP exporters,
protocol, endpoint and `gcp.project_id`) is turned on per session by s2's env, and
only when `TELEMETRY_GCP_PROJECT` is set (and on a Mac, the key was delivered), so an
unconfigured install never tries to export. Prompt, response and tool detail stay
off, the default. Check: `make pre-commit`.

#### ⬜ s2 - [exec] Where a session ran
State: parked, C7: host facts unconfirmed. Its Mac half also needs m1.s3's identity (C8).

Resource attributes: `runner.type`, `runner.host`, `runner.vm`, `image.version`.
- **Mac:** `scripts/vm-configure.sh` writes them into `runner.env`, whose lines reach
  every session.
- **GCP:** the job spec sets the type and execution, or the image's entrypoint does if
  the job spec can't.

Both paths also write s1's telemetry env, and only when `TELEMETRY_GCP_PROJECT` is
set. A test reads every image's settings and every type's env file (AGENTS.md "Tests
that can fail"), and fails if any type lacks the helper or the attributes, or if any
type turns telemetry on with the setting empty. Watch it fail with one type's
attributes removed, and again with the empty-setting guard removed. Check:
`make pre-commit`.

#### ⬜ s3 - [exec] The Mac VM's key
State: parked, C7: host facts unconfirmed. Its Mac half also needs m1.s3's identity (C8).

`vm-configure.sh` reads `gcp-telemetry-key` from the host Keychain before it touches
the guest, the way it reads the VM's environment key, and writes it with
`guest_write` (`tart exec -i` stdin, `umask 077`, written to `.partial` then renamed)
to `~/.config/agent-runner/gcp-telemetry-key`, before `runner.env`. With the setting
empty or no Keychain item, it writes no key and no telemetry env, and the VM runs as
today. Never through `runner.env`, an argument, a log, the image or the repo. Record the exception in
[secrets.md](secrets.md) and design.md's "No secrets for sessions" row: a session can
read a write-only telemetry key, and the rest of the deferral stands. Tests: the key
never shows in a process list or a log, checked with a fake `tart` that rejects
unknown subcommands, plus a run with no Keychain item that writes neither the key nor
the telemetry env. Check: `make pre-commit`.

### ⬜ m4 - Runner lifecycle events

Each VM's and execution's lifecycle and failures reach Cloud Logging.

#### ⬜ s1 - [exec] Mac events
State: parked, C7: host facts unconfirmed. Its Mac half also needs m1.s3's identity (C8).

`hooks/spawn-runner` and `scripts/runner-once.sh` add m1.s1's events to a local queue
file through one `scripts/lib.sh` helper. The watchdog and the runner's own ends (idle
release, the kill) run in the guest, so the host reads them from the guest log it
already copies, or m1.s1 names a better signal. The events are clone, ready
with boot seconds, session start and end, deletion, configure failed, the watchdog's
terminate, idle release and the 480-minute kill. m2.s4's loop ships the queue. With
`TELEMETRY_GCP_PROJECT` empty the helper does nothing, so the queue never grows on a
host with no loop to ship it. A failed write never fails the hook or the runner job,
and no event carries the work order. Tests: each emitter's event, checked by removing it and watching the test fail.
Check: `make pre-commit`.

#### ⬜ s2 - [fast] GCP events
State: parked, C7: host facts unconfirmed. Its Mac half also needs m1.s3's identity (C8).

The supervisor's reaper and the job's entrypoint log the same events in the same
format, for every type. Extend `tests/unit/test_supervisor.py`. Check:
`make pre-commit`.

### ⬜ m5 - Dashboard docs and checks

#### ⬜ s1 - [fast] Runbook and session checks

A "Telemetry" section in [runbooks/mac-host.md](../runbooks/mac-host.md), and a
matching note in [gcp.md](gcp.md). It covers:
- where the dashboard is, and what each chart means;
- a few saved queries: sessions and cost by repo, and session length from first to
  last event per `session.id`;
- adding a host, which is making its key with `gcloud` and running
  `make secret-set NAME=gcp-telemetry-key`, done by the Owner, and nothing else.

Add checks to [tests/sessions/mac.md](../tests/sessions/mac.md) and
[tests/sessions/linux.md](../tests/sessions/linux.md): during a session, the host's busy
count reaches 1 within two minutes, the session's metrics show with its `runner.*`
tags, and its ready event shows boot seconds. Add the monthly GCP cost from m1.s1 to
"Costs and payback". Check: `make pre-commit`.

### ✅ m6 - Headless Mac mini hosts (done)

New Mac minis can be added as `mac` run hosts from the runbook alone, and
`make doctor` catches a host that would sleep or stay off after a power cut.

#### ✅ s1 - [exec] Headless host setup in the runbook (done)
State: done `cb42e48`, PR 6. A "Headless host (Mac mini)" section in `runbooks/mac-host.md` (pmset, automatic login, remote access, display, joining the pool, sizing); `runbooks/README.md`'s line mentions minis.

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
  (m5.s1).
- Sizing: a 24 GB host sets `VM_MEMORY_GB=10` in `.env`.

Also add the spec to [specs/README.md](README.md) and update the mac-host.md line in
[runbooks/README.md](../runbooks/README.md) to mention Mac minis.
Check: the fish block parses (`fish --no-execute` where fish is installed), every
link resolves, and `make pre-commit` passes.

#### ✅ s2 - [fast] Doctor checks for a host that sleeps (done)
State: done `a9eb5cf`, PR 6. Two macOS-only `warn` checks (`sleep 0`, `autorestart 1`) in a new `Power` group of `triage.yaml`'s `default` profile; `Makefile.md`'s doctor list. Not yet run on a Mac (C3).

In [triage.yaml](../triage.yaml)'s `default` (run host) profile, add two `command`
checks at `severity: warn`, macOS only: `pmset -g` shows `sleep 0`, and `pmset -g`
shows `autorestart 1`. Each hint is the s1 `pmset` command. They are warnings because a
laptop host (the MacBook) can't keep `autorestart`. Check: `make doctor` on the
MacBook shows both as warnings, and they turn green after the `pmset` command. In a
cloud session, check that `triage.yaml` validates against its schema and that
`make pre-commit` passes.

#### ✅ s3 - [fast] Rebuild across hosts (done)
State: done `0238f6c`, PR 6. "Several hosts" in `runbooks/rebuild.md`: one host at a time.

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
- **Q3. How does a Mac VM get its telemetry key?** Answered: (a), 2026-12-08 (Owner):
  `vm-configure` writes it into each VM at start from the host Keychain, by the same
  path as the environment secret. (b), baking it into the image, was declined.
