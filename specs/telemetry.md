# Runner telemetry

Status: design, written 2026-12-15 as step m1.s1 of [mac-hosts.md](mac-hosts.md);
nothing is built yet. Every later step of that plan (m1.s2 to m5.s1) builds to the
formats here. The [Unconfirmed](#unconfirmed) list at the end names what the Owner's
checks on a Mac host settle, and what this note assumes until then.

Where this note and mac-hosts.md differ, this note is the one to build to (mac-hosts.md
is the root's to edit, and D1 there makes this note the capability's living spec):

- Log-based metrics keep 6 weeks, not 24 months ([Retention](#retention)).
- One lifecycle counter labelled by `event`, not one metric per event; no dashboard row
  per type, a filter ([Infrastructure](#infrastructure)).
- The session helper is `images/shared/claude/hooks/otel-headers.sh`, not
  `images/shared/claude/otel-headers.sh` ([Session telemetry](#where-the-variables-are-set-and-what-takes-effect-on-a-self-hosted-runner)).
- A GCP type's capacity is `-`: no `infra/gcp/*.env` sets a limit
  ([GCP capacity](#gcp-capacity-busy-and-standby)).
- `mac-telemetry` needs only `roles/telemetry.writer` ([Infrastructure](#infrastructure)).
- The cost is about $20 to $35 a month, not zero ([Cost](#cost)).
- The series names carry a long prefix ([The orchestrator's series](#the-orchestrators-series)).

Telemetry is opt-in and has three sources, each in a plain format so the same data can
later go to Datadog:

1. **Capacity lines**: one line per runner type per orchestrator each minute, saying
   what's there, what's in use and what's waiting.
2. **Lifecycle events**: one line per event in a runner's life (clone, ready, session
   start and end, deletion) and per failure (configure failed, the watchdog's
   terminate, idle release, the 480-minute kill).
3. **Session telemetry**: Claude Code's own OpenTelemetry metrics and events from every
   session, tagged with where it ran.

The first two are text lines in Cloud Logging, which log-based metrics turn into time
series; the third goes to Google's Telemetry API. One Cloud Monitoring dashboard shows
all three. Everything lands in the lolay-agents project.

## Contents

- [The setting](#the-setting)
- [Line format](#line-format)
- [Capacity line](#capacity-line)
- [Lifecycle events](#lifecycle-events)
- [Getting lines into Cloud Logging](#getting-lines-into-cloud-logging)
- [Session telemetry](#session-telemetry)
- [Minting tokens](#minting-tokens)
- [Infrastructure](#infrastructure)
- [Retention](#retention)
- [Cost](#cost)
- [What a session can reach](#what-a-session-can-reach)
- [Unconfirmed](#unconfirmed)

## The setting

**`TELEMETRY_GCP_PROJECT`**, the project ID telemetry is written to. The name stays as
[mac-hosts.md](mac-hosts.md) proposed: it says what the value is (a GCP project ID) and
what it's for, and it sorts with nothing else. Empty, the default, means off
everywhere: no loop starts, no event is queued, no key goes into a VM, and no session
has telemetry on.

| Backend | Where it's set | Notes |
| --- | --- | --- |
| Mac host | `.env`, read with `setting TELEMETRY_GCP_PROJECT ""` ([scripts/lib.sh:158](../scripts/lib.sh)) | Off also when the Keychain item `agent-images.gcp-telemetry-key` (account `default`, the form `keychain_secret` reads, [scripts/lib.sh:69](../scripts/lib.sh)) is missing: the loop says so once in its log |
| GCP | `infra/gcp/project.env`, as a Terraform output | project.env holds Terraform's outputs and nothing else ([infra/gcp/project.env:1](../infra/gcp/project.env)), so m1.s2 adds `TELEMETRY_GCP_PROJECT` to the stack's `agent_images_env` output (`stacks/lolay/gcp/agents/outputs.tf:2` and its key list at `:30`), and the copy brings it here. Terraform is then the one source: the output appears in the same apply that enables the API and grants the roles |

On GCP the value is the same string as `PROJECT_ID`, but it's a separate fact (where
telemetry goes, and whether the infrastructure for it exists), so it isn't derived
from `PROJECT_ID`.

The session metrics need a Google Cloud region as their `location`
([below](#resource-attributes)). On GCP that's `REGION` from project.env
([infra/gcp/project.env:7](../infra/gcp/project.env)). On a Mac it's
`TELEMETRY_GCP_LOCATION`, an optional `.env` setting whose default, `us-central1`, lives
only in the helper that reads it. It decides only where Cloud Monitoring stores the
points, so nobody needs to set it.

## Line format

Capacity lines and lifecycle events share one format, identical on both backends:

```
agent-telemetry v=1 event=<name> type=<type> host=<host> [vm=<vm>] <key>=<value>...
```

- The line starts with `agent-telemetry v=1`, so a filter finds every line with one
  prefix and a later format can bump `v`.
- Then `event=`, `type=`, `host=` and, on lifecycle events, `vm=`, in that order, then
  the event's own fields in the order the tables below give.
- Keys are lowercase with underscores. Values have no spaces, quotes or `=`: numbers
  (integers, or decimals with a `.`), names from `[A-Za-z0-9._-]`, or `-`.
- **`-` means missing**: the field applies, but its source didn't answer (a failed
  scrape, a series not in the page). A missing value is never printed as `0`, so a
  broken scrape can't read as an idle pool. A field that doesn't apply on a backend is
  left out instead, such as disk free on GCP.
- No line carries a work order, an order ID, a session ID, a token or a key.
- The shared helper maps every character outside `[A-Za-z0-9._-]` in a free-text value
  (`host` comes from `.env`'s `RUNNER_LABEL_PREFIX` or the Mac's name) to `_`, and an
  empty value to `-`, so a space in a label can't split a field. A test sets a prefix
  with a space and checks the line still parses.

One shared helper prints both kinds of line and holds the guest-log patterns
([below](#how-the-host-learns-of-guest-side-ends)). The Shape in mac-hosts.md has no
file for it yet; this note recommends `images/shared/telemetry-events.sh`, sourced by
`scripts/lib.sh`, `capacity-line.sh`, the supervisor and the cloud entrypoint, so the
format has one source (AGENTS.md, "One source per fact").

## Capacity line

One per runner type per orchestrator per minute: each Mac host writes one line (type
`mac`), and the GCP supervisor writes one per deployed type.

```
agent-telemetry v=1 event=capacity type=mac host=mini-1 capacity=2 busy=1 standby=1 queued=0 backlog=0 wait_sum_s=41.250 wait_count=2 disk_free_gb=131 image_age_h=52
agent-telemetry v=1 event=capacity type=linux host=gcp capacity=- busy=0 standby=0 queued=0 backlog=0 wait_sum_s=0.000 wait_count=0
```

| Field | Mac host | GCP type |
| --- | --- | --- |
| `type` | `mac`, a constant in `scripts/lib.sh` (the type's name, [gcp.md](gcp.md) "Runner types") | The type's name: its env file's name ([images/cloud/orchestrator/supervisor.sh:75](../images/cloud/orchestrator/supervisor.sh)) |
| `host` | `RUNNER_LABEL_PREFIX`, default the Mac's `LocalHostName`, as `vm-configure` reads it ([scripts/vm-configure.sh:48](../scripts/vm-configure.sh), [Makefile.md](../Makefile.md)) | `gcp` |
| `capacity` | `RUNNER_MAX`, default 2, the same `setting` call the orchestrator and the hook make ([scripts/orchestrator-run.sh:17](../scripts/orchestrator-run.sh), [hooks/spawn-runner:47](../hooks/spawn-runner)) | `-`: see [GCP capacity](#gcp-capacity-busy-and-standby) |
| `busy` | Runner VMs whose `/healthz` reports `active_sessions` above 0 | The orchestrator's `pool_active_sessions` |
| `standby` | Runner VMs that exist and aren't busy, booting ones included | Running executions (or VMs) minus `busy`, floored at 0 |
| `queued` | The orchestrator's `queue_pending_sessions`: spawn requests claimable now | Same |
| `backlog` | The orchestrator's `pool_pending_sessions`: sessions waiting on a runner in the environment | Same |
| `wait_sum_s`, `wait_count` | The change in `session_queue_wait_seconds`' `_sum` and `_count` since the last line | Same |
| `disk_free_gb` | Free GiB on the volume holding `TART_HOME` (default `~/.tart`, [scripts/lib.sh:172](../scripts/lib.sh)), from `df -k` | Left out: Cloud Run has no host |
| `image_age_h` | Hours since `IMAGE_REF` (default `agent-macos`, [scripts/runner-once.sh:22](../scripts/runner-once.sh)) was built: the modification time of its `disk.img` in `TART_HOME/vms/` (Unconfirmed) | Left out |

### The orchestrator's series

The orchestrator serves Prometheus metrics at `GET /metrics` on its health port, the
same port as `/healthz`
([reference, "Prometheus metrics"](https://code.claude.com/docs/en/self-hosted-environments-reference#prometheus-metrics)).
The series carry a long prefix, which mac-hosts.md's table leaves off. The full names:

| Line field | Series |
| --- | --- |
| `queued` | `claude_code_self_hosted_orchestrator_queue_pending_sessions` |
| `backlog` | `claude_code_self_hosted_orchestrator_pool_pending_sessions` |
| `busy` (GCP) | `claude_code_self_hosted_orchestrator_pool_active_sessions` |
| `wait_sum_s`, `wait_count` | `claude_code_self_hosted_orchestrator_session_queue_wait_seconds_sum` and `_count`, the histogram's Prometheus sum and count |

Where each port is:

- **Mac:** `ORCHESTRATOR_HEALTH_PORT`, default 8080
  ([scripts/orchestrator-run.sh:20](../scripts/orchestrator-run.sh), passed as
  `--health-port` at `:45`).
- **GCP:** one orchestrator per type, on `HEALTH_PORT_BASE` (8080) plus the type's index
  ([images/cloud/orchestrator/supervisor.sh:41](../images/cloud/orchestrator/supervisor.sh)
  and `:216`). The supervisor already reads each type's `/healthz` on that port for its
  memory line (`:343`).

The docs say `pool_pending_sessions` and `pool_active_sessions` are environment-wide
and identical on every orchestrator in the environment, so read them with `MAX`, not
`SUM`, across orchestrators. That matters for `mac`, where every host's orchestrator
serves the same environment: on the dashboard, `backlog` and `queued` for `mac` are
the maximum across hosts, while `busy`, `standby`, `capacity` and the wait sums add.
Each GCP type has its own environment and one orchestrator
([gcp.md](gcp.md) "Runner types": types never share capacity), so there the question
doesn't arise.

`queued` and `backlog` differ: `queue_pending_sessions` counts spawn requests this
orchestrator can claim now, and `pool_pending_sessions` counts every session waiting on
a runner; the docs recommend the second for queue-depth scaling. `backlog` is the
number that says another mini is worth buying.

A series missing from the page (an older Claude Code, or a scrape that failed) prints
as `-`. A page that doesn't answer makes every field from it `-`.

### Queue wait per minute

`session_queue_wait_seconds` is a histogram of how long each session waited before
the orchestrator claimed it (pre-warming spawns aren't sampled). Its `_sum` and
`_count` only grow, so each line carries the change since the previous line:

- `wait_sum_s = sum_now - sum_prev`, printed with three decimals, and
  `wait_count = count_now - count_prev`.
- If either value went down, the orchestrator restarted and its counters reset: the
  line carries the current values as the change, as Prometheus treats a reset.
- The first line after the reporter starts has no previous values, so both are `-`.
  So is a line after a scrape that failed.
- The previous values live in a state file the caller names (the Mac loop's under
  `build/`, the supervisor's under `/dev/shm`), so `capacity-line.sh` needs no memory of
  its own, and m2.s2's test can call it twice in a row.

A chart divides the summed `wait_sum_s` by the summed `wait_count` for the mean wait
per minute.

### Mac busy and standby

The Mac loop reads each runner VM the hook has claimed: a directory
`build/runners/runner-N` ([scripts/lib.sh:17](../scripts/lib.sh),
[hooks/spawn-runner:63](../hooks/spawn-runner)). For each, it reads the runner's
`/healthz` in the guest through `tart exec`, the way `make vm-status` does:
`tart exec <vm> curl -fsS --max-time 5 http://127.0.0.1:8080/healthz`
([scripts/vm-status.sh:14](../scripts/vm-status.sh) and `:38`; the runner's port is
8080 by default, [images/shared/runners/claude.sh:36](../images/shared/runners/claude.sh)).

The runner's `/healthz` body is documented as
`{"status":"ok","runner_id":"ccrunner_...","active_sessions":2,"last_poll_at":...,"last_poll_age_ms":842}`,
served once the runner has registered and finished its startup checks
([reference, "Health endpoint"](https://code.claude.com/docs/en/self-hosted-environments-reference#health-endpoint)).
No fixture in this repo pins it, so it's on the Unconfirmed list.

- A VM whose `active_sessions` is above 0 is busy. Every Mac runner has `--capacity 1`
  ([images/shared/runners/claude.sh:112](../images/shared/runners/claude.sh)), so busy
  counts sessions too.
- A claimed VM that is cloning, booting or not yet registered doesn't answer: it counts
  as standby, a slot taken but not serving. The loop knows it is still starting because
  `runner-once.sh`'s poll ([below](#where-each-is-emitted)) writes a `ready` marker
  file in the runner's directory the first time `/healthz` answers.
- A VM that has the marker but doesn't answer (a `tart exec` or `curl` timeout under
  load, say) makes both `busy` and `standby` `-` for that line: it was serving, so the
  loop can't tell whether a session is running, and it won't call it idle.
- A VM that answers without a number in `active_sessions` makes both `busy` and
  `standby` `-` for that line too.

### GCP capacity, busy and standby

**Capacity.** mac-hosts.md says a GCP type's capacity is its concurrent session limit
from `infra/gcp/<type>.env`. No env file has one: each holds job resources, timeouts
and runner settings ([infra/gcp/linux.env](../infra/gcp/linux.env)), and the hook
starts one execution per session with no cap of its own. The real limits are project
quotas, such as the two RTX PRO 6000s that `linux-gpu` and `3d-gpu` share
([gcp-infrastructure.md](gcp-infrastructure.md), "GPU quota"), which no one type owns.
So a GCP line prints `capacity=-`, and the dashboard draws no capacity line for GCP
types. If a type ever gets a cap the hook enforces, its env file names it and the line
prints it.

**Busy.** `pool_active_sessions` from the type's own orchestrator: sessions assigned to
an alive runner in the type's environment. Nothing else serves that environment, so
it's the type's busy count.

**Standby.** The type's runners that exist, minus `busy`:

- A Cloud Run type: its running executions, from the Cloud Run Admin API's executions
  list for job `agent-<type>`, counting those with `runningCount` above 0. The
  orchestrator's account already runs and reads jobs (`roles/run.developer`,
  `stacks/lolay/gcp/agents/iam.tf:179`).
- A Compute Engine type (`android`): its VMs that are `RUNNING`, from the same listing
  the reaper makes ([images/cloud/orchestrator/supervisor.sh:140](../images/cloud/orchestrator/supervisor.sh)),
  skipping the deploy's smoke VMs as the reaper does (`:150`).

Every type has `MIN_IDLE=0` today ([infra/gcp/linux.env:28](../infra/gcp/linux.env)), so
GCP standby is runners still starting, plus any that finished a session and wait out
`EXIT_IF_UNUSED_MIN`.

## Lifecycle events

One line per event, in the [line format](#line-format). Every event carries `type`,
`host` and `vm`. On a Mac, `vm` is the runner name (`runner-N`, unique on its host at
any moment); on GCP it's the Cloud Run execution's name or the VM's instance name.

| Event | Its own fields | Meaning |
| --- | --- | --- |
| `clone` | none | A runner's VM or execution was created |
| `ready` | `boot_s` | The runner's `/healthz` first answered: it has registered and can take a session |
| `session_start` | `standby_s` | `active_sessions` went above 0; `standby_s` is the time since `ready` |
| `session_end` | `session_s` | `active_sessions` went back to 0, or the runner ended while busy |
| `delete` | `lived_s` | The VM was deleted |
| `configure_failed` | none | The runner never started: `vm-configure` failed, or the entrypoint exited before the runner |
| `watchdog_terminate` | none | The watchdog stopped the runner so its session requeues |
| `idle_release` | none | The runner released an idle session (`--release-idle-session-min`) |
| `session_killed` | none | The session reached `--kill-session-after-min` (480 minutes) |

```
agent-telemetry v=1 event=ready type=mac host=mini-1 vm=runner-1 boot_s=94
agent-telemetry v=1 event=session_end type=linux host=gcp vm=agent-linux-x7k2p session_s=5410
```

`idle_release` and `session_killed` aren't the same as `session_end`'s reasons in the
runner's own `post-session` hook: that hook's `CLAUDE_RUNNER_EXIT_REASON` reports both,
and a drain, as `interrupted`
([configuration, "post-session"](https://code.claude.com/docs/en/self-hosted-environments-configuration#post-session)),
so it can't tell them apart. They come from the runner's own log lines instead
([below](#how-the-host-learns-of-guest-side-ends)).

### Where each is emitted

| Event | Mac host | GCP, Cloud Run types | GCP, Compute Engine types |
| --- | --- | --- | --- |
| `clone` | `runner-once.sh`, after `tart clone` succeeds ([scripts/runner-once.sh:72](../scripts/runner-once.sh)) | The entrypoint, as it starts | The reaper, the first pass that sees the VM |
| `ready` | `runner-once.sh`'s poll of the guest's `/healthz`; `boot_s` counts from `tart run` (`:75`) | The entrypoint's monitor loop; `boot_s` counts from the entrypoint's start, so it leaves out image pull and cold start | The reaper, the first pass that sees guest attribute `agent-images/order` read (`supervisor.sh:187`); `boot_s` from the VM's `creationTimestamp`, to the reaper's 60-second resolution |
| `session_start`, `session_end` | `runner-once.sh`'s poll | The entrypoint's monitor loop | None: no log path from the guest is confirmed ([gcp.md](gcp.md#open-items), the serial-port row) |
| `delete` | `runner-once.sh`'s cleanup, after `tart delete` (`:45` to `:49`) | None: the execution ends with the runner, and nothing outlives it to say so; Cloud Run's own logs record the end | The reaper's `reap_delete` (`supervisor.sh:172`) |
| `configure_failed` | `runner-once.sh`, where `vm-configure` failed (`:86`) | The entrypoint, on any exit before it execs the runner (`die`, [images/cloud/entrypoint.sh:47](../images/cloud/entrypoint.sh)) | None |
| `watchdog_terminate`, `idle_release`, `session_killed` | `runner-once.sh`, from the guest log it copies | The entrypoint's output filter | None |

**The reaper's events are deduplicated.** The reaper is a stateless 60-second loop, so
it would see the same VM on every pass. It keeps a state file in `/dev/shm`, one line
`<event>:<instance>` per event already emitted, and emits an event only when its line
is absent. A line is dropped when its instance no longer appears in the listing. A
supervisor restart empties the file, so each live VM can repeat `clone` and `ready`
once; that is rare and small. `delete`'s `lived_s` is the time since the VM's
`creationTimestamp`. m4.s2's test runs two passes over the same VM and asserts one
event each.

`hooks/spawn-runner` emits nothing itself: it only claims a name and submits
`runner-once.sh` ([hooks/spawn-runner:86](../hooks/spawn-runner)), and the clone is
what the VM's life starts with.

**The polls.** `runner-once.sh` already runs background `tart exec` streams while it
waits for the VM ([scripts/runner-once.sh:58](../scripts/runner-once.sh)); it adds one
more that reads the guest's `/healthz` every 10 seconds and emits `ready`,
`session_start` and `session_end` on the changes. On `ready` it also creates the
runner directory's `ready` marker, which the loop's busy count reads
([above](#mac-busy-and-standby)). The Cloud Run entrypoint already
starts a background loop for the watchdog before it execs the runner
([images/cloud/entrypoint.sh:250](../images/cloud/entrypoint.sh) and `:257`); the
monitor is a second loop of the same kind, reading `http://127.0.0.1:8080/healthz` in
its own container.

**On a Mac, events are queued in a spool directory.** `runner-once.sh` writes each
event as its own file under `build/telemetry-spool/`, through one `scripts/lib.sh`
helper: the line, with its UTC time, written to a temporary name and renamed into
place, so a reader never sees half a file and no two writers touch the same file. The
file's name is the entry's `insertId` (UTC time in nanoseconds, then the VM, the event
and a random suffix). The telemetry loop ships the spool
([below](#getting-lines-into-cloud-logging)). The helper writes only when the loop has
a key: the loop keeps a marker file beside the spool while it has one. So with the setting empty, or with no Keychain item, nothing is
queued, and nothing waits on disk to be sent later. A failed write never fails the
hook or the runner job.

### How the host learns of guest-side ends

The watchdog's terminate, the idle release and the 480-minute kill happen in the
guest. Each already writes a line to the guest's logs:

| Event | The line it matches | Source |
| --- | --- | --- |
| `watchdog_terminate` | `watchdog: session <id>: git proxy port <port> is gone; stopping the runner so the session requeues` | [images/shared/agent-runner-watchdog.sh:165](../images/shared/agent-runner-watchdog.sh) (with the `watchdog:` prefix from `:31`) |
| `idle_release` | The runner's own line when it releases an idle session | Unconfirmed: the docs don't give its text |
| `session_killed` | The runner's own line at the `--kill-session-after-min` limit | Unconfirmed |

- **On a Mac,** `runner-once.sh` already copies the guest's `agent-runner` and
  `agent-runner-watchdog` logs to `build/logs/<vm>.guest.out` and `.err` as they're
  written ([scripts/runner-once.sh:58](../scripts/runner-once.sh)). The same streams
  pass through the matcher on their way to those files, and each match queues the event.
  No new channel out of the guest, and nothing in the guest needs the setting.
- **On Cloud Run,** the entrypoint execs the runner
  ([images/cloud/entrypoint.sh:257](../images/cloud/entrypoint.sh)), so its output goes
  straight to Cloud Logging. Before it starts its loops and execs, the entrypoint sends
  its own stdout and stderr through the matcher with
  `exec > >(filter) 2> >(filter >&2)`, the pattern the supervisor uses to prefix each
  orchestrator's lines (`supervisor.sh:288`). The filter passes every line through
  unchanged and prints the event line after a match. The runner stays the process that
  gets Cloud Run's signals. A line written in the instant the runner exits can be lost
  with the container; that's the last line of a session, after the events.

The patterns live in the one shared helper, so the Mac host and the entrypoint match
the same text.

## Getting lines into Cloud Logging

Every telemetry line ends up as a log entry whose **`textPayload`** is the line. The
log-based metrics read only that field, so every source has to put the line there.

| Source | How | Log entry |
| --- | --- | --- |
| Mac host loop | Posts to the Logging API's `entries:write` ([reference](https://cloud.google.com/logging/docs/reference/v2/rest/v2/entries/write)) with `mac-telemetry`'s token | `logName` `projects/<project>/logs/agent-telemetry`, resource `global`, `textPayload` the line, `timestamp` the time the event happened (from the queue) |
| Cloud Run entrypoint | Prints the line to stdout | Cloud Run puts a plain-text line in `textPayload` ([Cloud Run logging](https://cloud.google.com/run/docs/logging), "Use simple text vs structured JSON"); the deploy already reads executions' logs from that field ([scripts/cloud/deploy.sh:117](../scripts/cloud/deploy.sh)) |
| GCP supervisor | Unconfirmed: the orchestrator VM runs Container-Optimized OS with `google-logging-enabled` (`stacks/lolay/gcp/agents/orchestrator.tf:330` and `:354`), whose container logs land in log `cos_containers` ([COS logging](https://cloud.google.com/container-optimized-os/docs/how-to/logging)), but the docs don't say which payload field | Assumed `jsonPayload.message`, so the supervisor posts its lines with `entries:write` like the Mac, with its own token (it already writes logs: `roles/logging.logWriter`, `iam.tf:182`). If the Owner's check shows `textPayload`, printing to stdout is enough |

**The Mac loop** (`scripts/telemetry-report.sh`) runs every 60 seconds beside the
orchestrator. Each pass builds the capacity line and reads the spool's files (up to 500,
oldest first). It posts them with the capacity line in one `entries:write` call with
`partialSuccess` on, then deletes the files that call covered. A failed post deletes
nothing: the files stay for the next pass, with no read-modify-write to race the
runners' writers. The spool is capped (10,000 files, the oldest deleted first) so a
long outage can't fill the disk, and a file older than a day is deleted whether or not
it was sent, so an entry the API keeps rejecting as invalid can't be retried forever.
It keeps its access token in memory and mints a new one when the old one has under 10
minutes left, rather than every pass.

**A retry doesn't double a count.** Each entry carries an `insertId`: the spool file's
name for an event, and `capacity-<host>-<epoch minute>` for a capacity line. Cloud
Logging drops an entry whose `insertId`, timestamp and log match one it already holds
([LogEntry](https://cloud.google.com/logging/docs/reference/v2/rest/v2/LogEntry),
`insertId`), so re-sending a batch that the server had already taken (a timeout after a
write, or a partial success) is safe. The deduplication is best effort, by Google's
own description, so a rare double count is possible and the charts are not an audit.

Events that sat in the queue through an outage still chart at the time they happened:
log-based metrics count an entry in the interval its timestamp falls in, and an entry
that arrives late updates the counts already written for that interval
([log-based metrics, "Handling of late-arriving and future log entries"](https://cloud.google.com/logging/docs/logs-based-metrics#handling_of_late-arriving_and_future_log_entries)).

## Session telemetry

Each session's Claude Code exports its metrics and events over OTLP to the Telemetry
API, with a bearer token from a headers helper.

### Endpoint and protocol

- **Endpoint:** `https://telemetry.googleapis.com`, the root URL; the exporter appends
  `/v1/metrics` and `/v1/logs`
  ([Telemetry API overview](https://cloud.google.com/stackdriver/docs/reference/telemetry/overview),
  "Best practices"). Metrics land in Cloud Monitoring as Prometheus time series, and
  events land in Cloud Logging as log entries
  ([OTLP ingestion](https://cloud.google.com/stackdriver/docs/otlp/overview)).
- **Protocol:** `http/protobuf`. The API takes it ([OTLP ingestion](https://cloud.google.com/stackdriver/docs/otlp/overview),
  "Protocol support"), and it's required here: Claude Code applies `otelHeadersHelper`
  headers only to `http/protobuf` and `http/json`, never to `grpc`
  ([monitoring, "Dynamic headers"](https://code.claude.com/docs/en/monitoring-usage#dynamic-headers)).
- **Headers:** `Authorization: Bearer <token>` only. The Telemetry API needs a quota
  project ([overview](https://cloud.google.com/stackdriver/docs/reference/telemetry/overview),
  "Authentication"), and for a service account that's the account's own project unless
  a request names another with `x-goog-user-project`
  ([Set the quota project](https://cloud.google.com/docs/quotas/set-quota-project)).
  Both accounts are in lolay-agents, so no header is sent. Whether the API also wants
  `roles/serviceusage.serviceUsageConsumer`, which the overview lists, is on the
  Unconfirmed list.
- **Role:** `roles/telemetry.writer` ("Cloud Telemetry Writer"), which holds
  `logging.logEntries.create`, `monitoring.timeSeries.create` and
  `telemetry.traces.write`
  ([Telemetry roles](https://cloud.google.com/iam/docs/roles-permissions/telemetry)).

### Resource attributes

Set through `OTEL_RESOURCE_ATTRIBUTES`, comma-separated `key=value` pairs with no
spaces, quotes, commas, semicolons or backslashes in values
([monitoring, "Multi-team organization support"](https://code.claude.com/docs/en/monitoring-usage#multi-team-organization-support)).
Claude Code sends them in the resource block and, with
`OTEL_METRICS_INCLUDE_RESOURCE_ATTRIBUTES` at its default `true`, as labels on every
metric point and event, which is what lets the dashboard split usage by type and host.

| Attribute | Value, Mac | Value, GCP | Why |
| --- | --- | --- | --- |
| `gcp.project_id` | `TELEMETRY_GCP_PROJECT` | `TELEMETRY_GCP_PROJECT` | The project a log entry is written to ([attribute mapping](https://cloud.google.com/stackdriver/docs/reference/telemetry/otlp-attribute-to-logging-resource), "Infer project ID") |
| `cloud.region` | `TELEMETRY_GCP_LOCATION`, default `us-central1` | `REGION` | Metrics need the `prometheus_target` label `location`, a region or zone; a point without one is rejected ([v1.metrics](https://cloud.google.com/stackdriver/docs/reference/telemetry/v1.metrics), "Prometheus mapping"; [prometheus_target](https://cloud.google.com/monitoring/api/resources)) |
| `service.instance.id` | The runner label, `<host>-<vm>` ([scripts/vm-configure.sh:49](../scripts/vm-configure.sh)) | The execution or instance name | Metrics also need `instance`, and a point without one is rejected; for events it makes the log entry a `generic_task` |
| `runner.type` | `mac` | `AGENT_TYPE` ([scripts/cloud/job-spec.sh:106](../scripts/cloud/job-spec.sh)) | Where it ran |
| `runner.host` | `RUNNER_LABEL_PREFIX` | `gcp` | |
| `runner.vm` | `runner-N` | `CLOUD_RUN_EXECUTION`, which Cloud Run sets in every job container ([container contract, "Environment variables for jobs"](https://cloud.google.com/run/docs/container-contract#jobs-env-vars)), or the instance name | |
| `image.version` | The image's build time, UTC, as `20261214T031200Z`: from `IMAGE_REF`'s `disk.img`, as `image_age_h` | The same format, from the image's versions report, whose `- Built:` line records it ([images/toolsets/write-versions.sh:44](../images/toolsets/write-versions.sh)) | One meaning on both backends: which build the session ran on |

Claude Code doesn't document setting `service.instance.id` itself, and with
`OTEL_RESOURCE_INCLUDE_HOST` off it sends no `host.id`, the fallback for `instance`
([monitoring, "Identify the machine a session ran on"](https://code.claude.com/docs/en/monitoring-usage#identify-the-machine-a-session-ran-on)),
so the attribute is set explicitly. Label keys like `runner.type` pass the Telemetry
API's rule for metric labels, `[a-zA-Z_][a-zA-Z0-9_.]*`
([OTLP ingestion](https://cloud.google.com/stackdriver/docs/otlp/overview), "Metric
data ingestion"). In PromQL, a dotted name or label is quoted inside braces:
`{"claude_code.cost.usage", "runner.type"="mac"}`.

### The variables that turn it on

| Variable | Value | Why |
| --- | --- | --- |
| `CLAUDE_CODE_ENABLE_TELEMETRY` | `1` | Required ([monitoring, "Common configuration variables"](https://code.claude.com/docs/en/monitoring-usage#common-configuration-variables)) |
| `OTEL_METRICS_EXPORTER` | `otlp` | Sessions, active time, cost, tokens, commits, pull requests |
| `OTEL_LOGS_EXPORTER` | `otlp` | An event per prompt, API request and tool call |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` | The helper's headers need it |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `https://telemetry.googleapis.com` | |
| `OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE` | `cumulative` | Claude Code defaults to `delta`, and Google warns that sparse delta metrics might not query properly ([OTLP ingestion](https://cloud.google.com/stackdriver/docs/otlp/overview), "Querying"); a session's counters are sparse |
| `OTEL_METRICS_INCLUDE_REPOSITORY` | `true` | Adds `vcs.repository.name` and the rest, for m5's sessions and cost by repo ([monitoring, "Repository attributes"](https://code.claude.com/docs/en/monitoring-usage#repository-attributes)) |
| `OTEL_RESOURCE_ATTRIBUTES` | As above | |

Prompt, response and tool detail stay off: `OTEL_LOG_USER_PROMPTS`,
`OTEL_LOG_ASSISTANT_RESPONSES` and `OTEL_LOG_TOOL_DETAILS` are left unset, and their
defaults keep that text out. Claude Code still sends `user.email` whenever it's known;
no variable turns that one off
([monitoring, "Standard attributes"](https://code.claude.com/docs/en/monitoring-usage#standard-attributes)).

### Where the variables are set, and what takes effect on a self-hosted runner

Sessions inherit the runner's environment
([configuration](https://code.claude.com/docs/en/self-hosted-environments-configuration),
"Sessions inherit the runner's environment"), and when a self-hosted runner launches
Claude Code with an OTLP endpoint in that environment, the endpoint, headers and
protocol are pinned there: developer-set settings can't redirect them
([monitoring, "How managed settings lock the OTLP destination"](https://code.claude.com/docs/en/monitoring-usage#how-managed-settings-lock-the-otlp-destination)).
So the variables go in the runner's environment, and only when telemetry is on:

- **Mac:** `vm-configure` writes them into `runner.env`
  ([scripts/vm-configure.sh:113](../scripts/vm-configure.sh)), which `agent-runner`
  exports to the runner ([images/shared/agent-runner.sh:28](../images/shared/agent-runner.sh)),
  but only when `TELEMETRY_GCP_PROJECT` is set and the key was written into the VM
  (m3.s3).
- **GCP:** the job spec sets the static ones when project.env has
  `TELEMETRY_GCP_PROJECT` ([scripts/cloud/job-spec.sh:105](../scripts/cloud/job-spec.sh)).
  `OTEL_RESOURCE_ATTRIBUTES` needs the execution's name, which the job spec can't
  know, so the entrypoint composes it from `CLOUD_RUN_EXECUTION` and adds it to
  `runner.env` beside the settings it already writes
  ([images/cloud/entrypoint.sh:228](../images/cloud/entrypoint.sh)).

**The user settings' `env` block** in the images' `~/.claude/settings.json` would take
effect too, but it's the wrong place: the runner seeds each session's config from a
snapshot of `~/.claude/` taken at the runner's start, as the user-level baseline
([configuration, "How each session's config is assembled"](https://code.claude.com/docs/en/self-hosted-environments-configuration#how-each-sessions-config-is-assembled)),
and a settings `env` value applies unless the runner's launch environment already sets
that variable ([settings, "How env values interact with your shell"](https://code.claude.com/docs/en/settings-reference#env)).
An `env` block baked into the image would turn telemetry on for every install,
configured or not. So the images ship no `env` block.

**`otelHeadersHelper`** takes effect from that same seeded `settings.json`: its scope is
any settings file
([settings, "otelHeadersHelper"](https://code.claude.com/docs/en/settings-reference#otelheadershelper)),
and the user-level file is part of the snapshot. Claude Code runs it at startup and
every 29 minutes (`CLAUDE_CODE_OTEL_HEADERS_HELPER_DEBOUNCE_MS`, default 1,740,000 ms),
and it must print a JSON object of string headers
([monitoring, "Dynamic headers"](https://code.claude.com/docs/en/monitoring-usage#dynamic-headers)).
Google's access tokens last an hour, so a 29-minute refresh is always in time. A
helper that fails stops the session's export until it works again, with one warning in
an interactive session. Two limits:

- The snapshot copies `settings.json`, `CLAUDE.md`, hooks, agents, commands and skills;
  the docs don't say other files come along. The existing hook commands run from
  `$CLAUDE_CONFIG_DIR/hooks/` ([images/shared/claude/settings.json:9](../images/shared/claude/settings.json)),
  so the helper belongs there too, as `images/shared/claude/hooks/otel-headers.sh`,
  installed by the loops that already install every hook
  ([images/cloud/runner/Dockerfile:34](../images/cloud/runner/Dockerfile),
  [images/macos/scripts/setup-user.sh:51](../images/macos/scripts/setup-user.sh)), and
  referenced as `"\"$CLAUDE_CONFIG_DIR/hooks/otel-headers.sh\""`. The Shape's
  `images/shared/claude/otel-headers.sh` would not be installed by either.
- A repository's committed `.claude/settings.json` sits above user settings and may set
  its own `otelHeadersHelper`, which would replace ours for that session and stop its
  export. Only that session's telemetry is lost.

Whether Claude Code runs the helper at all when telemetry is off is on the Unconfirmed
list: m3.s1 assumes it doesn't, so an install without the setting never sees a helper
warning.

## Minting tokens

`images/shared/gcp-token.sh` prints an access token, and nothing else, on stdout. The
Mac loop, the Mac session helper and (on GCP) the session helper all call it.

**Which source.** The caller says. `gcp-token.sh --key-stdin` reads a key from stdin and
mints from it; with no flag it takes the metadata server's token and never reads stdin.
The script doesn't sniff stdin, because a read on an inherited, never-closed pipe (the
way Claude Code spawns a headers helper) would hang. A Mac caller always has a key to
give (the loop from the Keychain, the session helper from the VM's key file), so a Mac
never waits on a metadata server that isn't there; a GCP caller never has one. Only the
key path is needed on a Mac and only the metadata path on GCP.

**The metadata path** (GCP): `GET
http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token`
with header `Metadata-Flavor: Google`, printing `.access_token` from the JSON. That's
what `gcp_token` in [hooks/gcp/lib.sh:221](../hooks/gcp/lib.sh) already does for the
supervisor and the hook, so one of the two becomes the other's caller rather than a
second copy. A Cloud Run container gets its service account's token from that path
([Cloud Run container contract, "Instance metadata server"](https://cloud.google.com/run/docs/container-contract#metadata-server)),
so a session's helper gets `agent-runner`'s.

**The key path** (Mac), with `openssl`, `curl` and `plutil` only, following Google's
server-to-server flow
([Using OAuth 2.0 for server to server applications](https://developers.google.com/identity/protocols/oauth2/service-account#authorizingrequests)):

1. Read the key, a service account JSON key as `gcloud iam service-accounts keys
   create` writes it, from stdin into a shell variable. It never touches the disk and
   never appears in an argument.
2. Take `client_email`, `private_key_id`, `private_key` and `token_uri` from it with
   `plutil -extract <field> raw -o - -`, which reads JSON on stdin (the repo already
   reads JSON with `plutil -extract ... raw`, [scripts/lib.sh:110](../scripts/lib.sh)).
   Feed it with `printf '%s' "$key" |`, never a here-string: macOS's `/bin/bash` 3.2,
   which runs these scripts, writes here-strings to a temporary file.
3. Build the header `{"alg":"RS256","typ":"JWT","kid":"<private_key_id>"}` and the claim
   set `{"iss":"<client_email>","scope":"https://www.googleapis.com/auth/cloud-platform","aud":"https://oauth2.googleapis.com/token","iat":<now>,"exp":<now+3600>}`.
   `exp` can be at most an hour after `iat`. The scope is the broad one because the
   account's roles, not the scope, are what limit it.
4. Base64url-encode each (`openssl base64 -A | tr '+/' '-_' | tr -d '='`) and join them
   with a `.`: the signing input.
5. Sign it with RS256, the only algorithm Google takes, with the private key on
   openssl's stdin and the signing input on another descriptor:
   `printf '%s\n' "$private_key" | openssl dgst -sha256 -binary -sign /dev/stdin /dev/fd/3 3< <(printf '%s' "$input")`.
   Base64url-encode the signature and append it: the JWT.
6. POST `grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer&assertion=<jwt>`,
   form-encoded, to `token_uri` (`https://oauth2.googleapis.com/token`), with the body
   on curl's stdin (`--data-binary @-`). The JWT is a credential for an hour, so it
   stays out of arguments too.
7. Print `access_token` from the response with `plutil`. An error response prints
   nothing and exits non-zero, with Google's error code (not the body) on stderr.

The session helper wraps it: `otel-headers.sh` prints `{"Authorization":"Bearer
<token>"}`, reading the VM's key from `~/.config/agent-runner/gcp-telemetry-key` on a
Mac, or nothing on GCP. With neither source it prints nothing and exits non-zero.

## Infrastructure

What m1.s2 adds in lolay/infrastructure, `stacks/lolay/gcp/agents/`, from the Terraform
google provider's resources
([provider docs](https://registry.terraform.io/providers/hashicorp/google/latest/docs)):

| Resource | File | What |
| --- | --- | --- |
| `telemetry.googleapis.com` in `local.apis` | `project.tf:41` | Enables the Telemetry API. Logging and Monitoring are already on (`:53` and `:54`) |
| `google_service_account.mac_telemetry`, account `mac-telemetry` | `iam.tf` | Beside the other accounts (`:136` to `:161`). No key in Terraform, so no key material in its state |
| `google_project_iam_member.mac_telemetry`, for each of `roles/logging.logWriter` and `roles/telemetry.writer` | `iam.tf` | As mac-hosts.md specifies. `roles/telemetry.writer` already holds `logging.logEntries.create`, which is all `entries:write` checks, so `logWriter` is redundant but harmless |
| `google_project_iam_member.runner_telemetry`, `roles/telemetry.writer` for `agent-runner` | `iam.tf`, beside `runner_logs` (`:209`) | Sessions on GCP export with `agent-runner`'s token |
| `google_logging_metric`, one per capacity field: `agent_capacity_slots`, `_busy`, `_standby`, `_queued`, `_backlog`, `_wait_sum`, `_wait_count`, `_disk_free_gb`, `_image_age_h` | new `telemetry.tf` | Distribution metrics (a log-based metric takes a number from a line only as a distribution, [distribution metrics](https://cloud.google.com/logging/docs/logs-based-metrics/distribution-metrics)). Filter `textPayload=~"^agent-telemetry v=1 event=capacity "` plus the field with a number (`textPayload=~" busy=[0-9]"`), so a `-` writes no point. Value extractor `REGEXP_EXTRACT(textPayload, " busy=([0-9.]+)")`. The patterns use a literal space, not `\s`, so no backslash has to survive Terraform's string escaping and the filter language's. Labels `type` and `host`, each from its own `REGEXP_EXTRACT` |
| `google_logging_metric` `agent_lifecycle_events` | `telemetry.tf` | One counter, labels `type`, `host` and `event`. mac-hosts.md asks for one metric per event; one metric with an `event` label gives the same series, and a new event needs no Terraform change |
| `google_logging_metric` `agent_boot_seconds` | `telemetry.tf` | Distribution of `ready`'s `boot_s`, labels `type` and `host` |
| `google_monitoring_dashboard`, its JSON in `templates/` | `telemetry.tf` | [Below](#the-dashboard) |
| `TELEMETRY_GCP_PROJECT` in `agent_images_env` and its key list | `outputs.tf:2`, `:30` | [The setting](#the-setting) |
| A row for `telemetry.tf` | `README.md`'s file table | |
| Proposed: `google_logging_project_bucket_config` `agent-telemetry` (retention 731 days, Log Analytics on) and a `google_logging_project_sink` routing `textPayload=~"^agent-telemetry v=1 "` to it | `telemetry.tf` | Only if the root takes the [retention](#retention) proposal |

Before the account, m1.s2 checks the org policy `iam.disableServiceAccountKeyCreation`,
as mac-hosts.md says, and stops for the Owner if it's enforced. The project already
overrides one org policy for itself (`project.tf:75`), which is the precedent if the
Owner decides to.

Log-based metrics over several resource types work, though Google recommends one
([log-based metrics, "Resource types"](https://cloud.google.com/logging/docs/logs-based-metrics#resources)):
the Mac's entries are `global`, Cloud Run's `cloud_run_job`. The charts group by the
`type` and `host` labels, which come from the line, so the resource type doesn't
split them in practice.

### The dashboard

mac-hosts.md asks for a row per type. A row per type written into the dashboard JSON
would be a second copy of the type list, in another repo, that drifts when a type is
added. Instead each chart groups by its type label (and, for `mac`, by host where it helps),
and one dashboard variable picks one type, which gives the row-per-type view without a
list. The label is `type` on the log-based metrics and `runner.type` on Claude Code's
metrics, and a dashboard filter matches a label by its own key, so the variable is
bound to each chart's own label (a dashboard template variable, used in each chart's
query) rather than one key shared by all. If a PromQL chart can't take the variable,
those charts fall back to the row-per-type layout, which m1.s2's plan shows. The charts:

- capacity, busy and standby on one chart (summed across hosts);
- backlog and queued (the maximum across a type's orchestrators);
- queue wait: summed `wait_sum` over summed `wait_count`, per minute;
- sessions, active hours, cost and tokens from Claude Code's metrics
  (`claude_code.session.count`, `claude_code.active_time.total`,
  `claude_code.cost.usage`, `claude_code.token.usage`,
  [monitoring, "Metrics"](https://code.claude.com/docs/en/monitoring-usage#metrics)),
  grouped by `runner.type`; with cumulative temporality each lands in Cloud Monitoring
  as `prometheus.googleapis.com/<name>/counter`
  ([v1.metrics](https://cloud.google.com/stackdriver/docs/reference/telemetry/v1.metrics),
  "Metric mapping");
- VM boot seconds, and lifecycle events by `event` (the failures among them).

## Retention

mac-hosts.md says the log-based metrics keep 24 months. They don't: Cloud Monitoring
keeps log-based metrics for **6 weeks**, while custom metrics and OTLP metrics from the
Telemetry API keep 24 months
([Monitoring quotas, "Data retention"](https://cloud.google.com/monitoring/quotas#data_retention_policy)).
The log entries themselves keep 30 days in the `_Default` bucket.

So as specified:

- Claude Code's session metrics keep 24 months (they arrive over the Telemetry API).
- The capacity and lifecycle charts show 6 weeks.
- The capacity lines and events themselves are gone after 30 days.

Proposal, for the root to decide: route the `agent-telemetry` lines to their own log
bucket with 731-day retention and Log Analytics on, and draw the long-range capacity
charts from Log Analytics SQL over the lines, beside the 6-week log-based charts. It
costs $0.01 per GiB per month beyond 30 days
([pricing](https://cloud.google.com/stackdriver/pricing), "Logging retention"), under
$0.15 a month at this volume after two years.

## Cost

Volume assumed: 4 to 6 Mac hosts and the 5 GCP types (`linux`, `linux-gpu`, `gis`,
`3d-gpu`, `android`), so 9 to 11 capacity lines a minute; about 60 sessions a day
across both backends with 7 events each; and 300 to 1,500 session-hours a month of
Claude Code telemetry. Prices from [Google Cloud Observability pricing](https://cloud.google.com/stackdriver/pricing),
checked 2026-12-15.

| Item | Volume a month | Price | Cost a month |
| --- | --- | --- | --- |
| Capacity lines and events in Cloud Logging | About 475,000 lines, about 0.5 GiB | $0.50/GiB after the first 50 GiB per project | $0 |
| Claude Code events (Telemetry API, then Cloud Logging) | About 600 events a session-hour at about 2 KiB each (the resource is copied into each entry), 0.4 to 1.8 GiB | Same, within the same 50 GiB | $0 |
| Capacity log-based metrics | 66 to 84 series (9 fields a Mac host, 6 a GCP type), one 80-byte distribution point a minute each: 220 to 280 MiB | $0.2580/MiB after the first 150 MiB per billing account | **$18 to $34** |
| Lifecycle and boot metrics | Sparse counters at 8 bytes a point, well under 1 MiB | Same | Under $1 |
| Claude Code metrics (Prometheus samples) | About 30 series a session, a sample a minute: 0.5 to 2.7 million samples | $0.06 per million | Under $0.20 |
| Telemetry API calls, Logging API writes, dashboard reads | | No charge, or within the free allotments | $0 |
| **Total** | | | **About $20 to $35** |

The capacity metrics are nearly all of it: nine distribution metrics a source, each
written every minute. If the free 150 MiB is already used elsewhere on the billing
account, they cost $57 to $72. Two cheaper routes, for the root to decide:

- **Chart capacity from Log Analytics** over the lines (the retention proposal above)
  and keep log-based metrics only for the few fields worth alerting on, such as
  `backlog`: about $0, with 24 months of history.
- **Send the capacity numbers as OTLP gauges** to the Telemetry API alongside the line:
  Prometheus samples at $0.06 per million, about $0.25 a month, kept 24 months.

## What a session can reach

Telemetry changes what a session can do, in two ways:

- A Mac session can read `mac-telemetry`'s key in its VM.
- A GCP session's `agent-runner` token can write telemetry.

Both can only write: `roles/telemetry.writer` creates log entries, time series and
traces, and `roles/logging.logWriter` creates log entries; neither reads anything. But
`logging.logEntries.create` isn't per log: a session holding either identity can write
an entry to any log in lolay-agents, under any resource labels, so it can forge
capacity and lifecycle lines, and no log-based metric filter can tell its entry from
the real one. A Mac key also outlives its VM: a copy taken out of a VM stays valid until
the key is deleted. So the dashboard's capacity and lifecycle numbers are advisory, and
nothing here may read these logs to decide anything. Nothing in the repo does today:
`scripts/cloud/deploy.sh`'s `smoke_log` only prints a log and never fails on its text.
What limits the damage:

- One key per Mac host, so one leak is one key, rotated with `make secret-set` and
  deleting the old key in GCP.
- The writer roles read nothing, so a leak exposes no data.
- The cost of junk is Logging and Monitoring ingestion, which the
  [cost](#cost) section prices and a budget alert would catch.

A short-lived per-VM token in place of the key was considered. It doesn't fit: a session
can run 480 minutes and Google's tokens last an hour, so the VM would need a way to
refresh, which is the key again. Narrowing the role with an IAM condition on the log
name isn't something the docs confirm for `logging.logEntries.create`, so it isn't
assumed here. [secrets.md](secrets.md) records this exception when m3 lands, with the
forgery path above.

## Unconfirmed

Each item is something this note couldn't settle from the repo's code or fixtures or
from the docs. Each has one command for the Owner to run on a Mac host (from the repo
checkout where it reads files), and the assumption the steps build to until the answer
is in.

1. **The orchestrator's `/metrics` series names and shape.** No fixture in the repo
   pins them; the names here are the docs'.
   `curl -s localhost:8080/metrics | grep -E '^claude_code_self_hosted_orchestrator_(queue_pending_sessions|pool_pending_sessions|pool_active_sessions|session_queue_wait_seconds_(sum|count))'`
   Assumed: those five lines, each with no labels and a number, the histogram present
   (as zeros) before the first session. A paste of the output becomes m2.s2's fixture.
2. **A runner VM's `/healthz` body.** Run it while a runner VM is up (`tart list` shows
   one):
   `tart exec runner-1 curl -s localhost:8080/healthz`
   Assumed: the docs' JSON, with a numeric `active_sessions` (0 when idle, 1 in a
   session).
3. **Which field the supervisor's lines land in.**
   `gcloud logging read 'logName="projects/lolay-agents/logs/cos_containers" AND "supervisor: memory"' --project lolay-agents --limit 1 --format json`
   Assumed: `jsonPayload.message`, so the supervisor posts its telemetry lines through
   `entries:write`. If the entry shows `textPayload`, it prints them to stdout instead.
4. **The runner's log lines for an idle release and the 480-minute kill.** The docs
   don't give their text.
   `grep -hiE 'idle|releas|lifetime|kill' build/logs/runner-*.guest.out build/logs/runner-*.guest.err | sed -E 's/^[0-9TZ:.-]+ //' | sort | uniq -c | sort -rn | head -40`
   Assumed: none known yet. m4 builds the matcher with the watchdog's pattern and adds
   the two runner patterns from this output; until then `idle_release` and
   `session_killed` aren't emitted, and those sessions show only `session_end`.
5. **LibreSSL's `openssl` on macOS signing with the key on stdin.** A throwaway key,
   so no secret is involved:
   `openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 2>/dev/null | /bin/bash -c 'openssl dgst -sha256 -binary -sign /dev/stdin /dev/fd/3 3< <(printf test) | wc -c'`
   Assumed: `256`, a 2048-bit signature.
6. **`plutil` extracting a string from JSON on stdin.**
   `printf '{"a":"b\\nc"}' | plutil -extract a raw -o - -`
   Assumed: two lines, `b` and `c`: the escaped newlines of a private key come out as
   real ones.
7. **The Mac image's build time from its disk's modification time.**
   `stat -f '%Sm %N' ~/.tart/vms/agent-macos/*`
   Assumed: `disk.img`'s time is when the last `make build` finished, and nothing
   touches it afterwards (clones don't).
8. **Whether Claude Code runs `otelHeadersHelper` with telemetry off.**
   `printf '#!/bin/sh\ntouch /tmp/otel-helper-ran\necho "{}"\n' >/tmp/otel-helper.sh; chmod +x /tmp/otel-helper.sh; rm -f /tmp/otel-helper-ran; env -u CLAUDE_CODE_ENABLE_TELEMETRY claude -p --settings '{"otelHeadersHelper":"/tmp/otel-helper.sh"}' 'say ok' >/dev/null; ls /tmp/otel-helper-ran`
   Assumed: `No such file`: the helper runs only with telemetry on, so the images can
   ship it in every install. If it does run, the helper prints `{}` and exits 0 when it
   has no key and no metadata server, instead of failing.
9. **Whether the Telemetry API takes `mac-telemetry`'s writes with no
   `x-goog-user-project` header and no Service Usage Consumer role.** After m1.s2 is
   applied, m2.s1 has merged and a key is in the Keychain:
   `security find-generic-password -s agent-images.gcp-telemetry-key -a default -w | images/shared/gcp-token.sh --key-stdin | sed 's/^/Authorization: Bearer /' | curl -s -o /dev/null -w '%{http_code}\n' -H @- -H 'Content-Type: application/json' -X POST https://telemetry.googleapis.com/v1/logs -d '{"resourceLogs":[{"resource":{"attributes":[{"key":"gcp.project_id","value":{"stringValue":"lolay-agents"}}]},"scopeLogs":[{"logRecords":[{"body":{"stringValue":"telemetry check"}}]}]}]}'`
   Assumed: `200`. A `403` that names `serviceusage.services.use` means m1.s2 adds
   `roles/serviceusage.serviceUsageConsumer` for both accounts.
10. **How Claude Code's metrics are named in Cloud Monitoring.** After the first
    session with telemetry on:
    `curl -s -H "Authorization: Bearer $(gcloud auth print-access-token)" 'https://monitoring.googleapis.com/v3/projects/lolay-agents/metricDescriptors?filter=metric.type%3Dstarts_with(%22prometheus.googleapis.com/claude_code%22)' | grep '"type"'`
    Assumed: each name verbatim with a `/counter` suffix, such as
    `prometheus.googleapis.com/claude_code.cost.usage/counter`, which the dashboard's
    queries use.
