# Sessions on VMs, with Docker

Status: approved 2026-12-29, not started. Owner: not needed.
Run branch: `claude/curlew/plan`
Root: none yet
Handle: curlew
Budget: about $80 for the run (API-equivalent). Spent: none.

## Goal

A session on any Linux runner type can run Docker, with no special steps (Owner,
2026-12-29). Cloud Run can't do that for the `ubuntu` user, so the Cloud Run types
(`linux`, `gis`, `linux-gpu`, `3d-gpu`) move to one Compute Engine VM per session, as
`android` already is. Each VM runs the type's container image, built by the same
Dockerfiles, toolsets, locks and smoke tests. `android` moves to the same path last, so
one kind of VM is left to manage. The types keep working while this lands.

The acceptance test, from an ordinary session:

- Stock `postgres`, PostGIS and MongoDB containers through Testcontainers.
- An image build whose Dockerfile runs `apt-get install`.
- `docker compose` with two containers that reach each other by name.

Not planned:

- Azure support (Owner, 2026-12-29). A second cloud means a second hook, reaper,
  deploy script and test fake to keep, with its own mounts, identity, access lists and
  egress.
- Rebuilding each type natively with Packer. It would consume the lock's build
  arguments a second time, outside the Dockerfiles.
- Docker in a `mac` VM session: a macOS guest can't nest a hypervisor
  ([design.md](design.md), "Constraints"). As with Apple Intelligence, a session that
  needs Docker uses the host runner, with whatever Docker is installed on that Mac
  (Owner, 2026-12-29).

## Shape of the change

```mermaid
flowchart LR
  bake[Container image<br/>same Dockerfiles and lock] --> vmimg[VM image<br/>Ubuntu, Docker, boot service,<br/>the container pre-pulled]
  hook[spawn-runner] -->|creates| vm[Session VM]
  vmimg --> vm
  vm -->|docker run| session[Session container]
  session -->|host socket| docker[The VM's dockerd]
```

| | Today (Cloud Run) | After |
| --- | --- | --- |
| Runs on | A job execution per session | A VM per session, deleted when the runner exits |
| What runs | `agent-<type>` container | The same container on that VM, host network |
| Docker | No | The VM's daemon, through its socket |
| Root | None | `sudo` in the container (already in the image), and root on the VM through Docker |
| Scratch, buckets | Job volumes | Boot disk or Local SSD, and gcsfuse on the VM, mounted at the same paths |
| Limits | 8 vCPU and 32 GiB without a GPU, 100 GiB a volume | Any machine type and disk |

**Root on the VM** is what a rootful Docker socket gives. `android` sessions have it
today. The VM serves one session, its service account has logging and the two buckets,
and Compute Engine deletes it at `maxRunDuration`, which nothing inside can change.

**One caveat of the socket.** `docker run -v` resolves paths on the VM, so only paths
mounted at the same place in both work: `/scratch` (the checkouts and `TMPDIR`),
`/tmp` and the two bucket mounts. A mount from `$HOME` comes up empty. m1.s3 checks what that breaks; the
fallback is a privileged session container with its own daemon.

**What gets worse: start time.** `linux` starts in about 55 s on Cloud Run. A VM has
to boot and read its image from a disk that is still restoring (the `android` emulator
takes 27 s on a new VM and 6 s warm). Unmeasured; m1 measures it. If it hurts,
`MIN_IDLE=1` keeps one VM waiting (about $140 a month for `n2-standard-4`, estimated
from the `n2-standard-8` figure in [gcp.md](gcp.md)). Default stays 0.

**What gets better:** `linux` costs about $0.20 an hour against $0.37, and the size,
disk and 12-hour GPU limits go.

**GPU types move last**, and stay on Cloud Run until they can:

- Compute Engine's G4 quota is separate from Cloud Run's grant. Request it early;
  Google has denied a GPU quota on this project once (the L4).
- G4 isn't offered in `us-central1-a`, `project.env`'s zone, and a type can't override
  a project key ([gcp.md](gcp.md), "Setup"). The hook, deploy and reaper need a zone
  per type.
- G4 boots only from Hyperdisk Balanced, and needs terminate-on-maintenance.
- The smallest whole card is `g4-standard-48` (48 vCPU, 180 GB). The fractional sizes
  are a preview in one zone with a different driver, so they're left out.

The GPU images carry PyTorch, SAM and Spirula, which makes them much larger than the
rest, so m3 measures their VM build and start times.

## One tree of images

The images stack, so each adds only its own tools (Owner, 2026-12-29). Every Dockerfile
is written once and built on the base it needs, as `linux-gpu` already builds `linux`'s
on CUDA.

```
agent-base       (Ubuntu)
└── linux
    ├── gis                  + GDAL, PDAL, QGIS
    └── android              + Android SDK, emulator, NDK (m5)

agent-base-gpu   (CUDA)      the same Dockerfiles, built again
└── linux
    ├── linux-gpu            + PyTorch, SAM, gpu
    └── gis
        └── 3d-gpu           + 3d, Spirula, gpu
```

`mac` stays outside it, and `android` is a native VM image until m5. Today `gis` and `3d-gpu` each
start from the bare base, so `gis` gains `linux`'s languages and `3d-gpu` gains those
and GIS. Both grow. The `gis` and `3d` toolsets each put
their own Python first on `PATH`, so in `3d-gpu` `/opt/3d`'s `python3` wins and GIS
Python is run by its path.

A node is built once, and its children build on that image, not on their own copy.
Its pins come from one lock: `linux`'s for the Ubuntu base and `linux`, `linux-gpu`'s
for the CUDA ones, and each leaf's lock for what only it adds.

The session and a project's Dockerfiles share these layers. Each node's `-tools` stage
is the toolsets without Claude Code or the runner, and the session image adds those on
top. The deploy also pushes both bases and each `-tools` to Artifact Registry, with a
commit tag and `latest`, and the VM image pre-pulls the ones under its type, so `FROM`
one of them in a session needs no download.

| Tradeoff | What it means | Answer |
| --- | --- | --- |
| Size | An image built on a node carries everything above it | Build from the lowest node that has what's needed |
| Coupling | A CUDA, GDAL or Spirula update reaches everything below it. Wanted (Owner) | When an upgrade can't go to everyone at once, add it as a variant type. A commit tag is no pin: the registry keeps two versions |
| Updates | Stale layers | The weekly lock watch moves them; m3.s3 adds the Python environments it skips |
| Access | The registry is private: a tag that isn't preloaded, a laptop or CI needs read access | Grant it when the first one asks |

## `android` is managed like `linux`

`android` has its own VM image because Cloud Run has no KVM for the emulator. Once
every type is a container on a VM, that reason is gone, and it moves onto the tree
(Owner, 2026-12-29: managed just like the `linux` VM). It gets the same host image,
boot service, hook path, deploy, smoke, promote, reaper, settings, lock and weekly
watch, and pull request builds. It differs in three things only:

- its container image: `linux` plus the `android`, `android-rust` and `android-go`
  toolsets;
- nested virtualization on the VM, with `/dev/kvm` passed into the container;
- a warm-up step. A `docker build` has no KVM, so the host image build runs the image's
  warm-up script once, which boots the emulator and saves its quickboot snapshot into a
  host directory that the boot service mounts back. Not `docker commit`: the first write
  to a multi-gigabyte file in an image layer copies the whole file, at session start.

The bar is about today's emulator start: 27 s on a new VM and 6 s warm
([gcp.md](gcp.md)). The VM smoke times both, and more than 40 s or 10 s doesn't
promote: `android` then stays native and the Owner decides.

It costs a bigger image, since `android` leaves out `python`, `proto`, `terraform` and
`browser` today ([image-toolsets.md](image-toolsets.md), "`android` is not `linux` plus
Android", which this reverses for the VM). The LXD image on a Linux host keeps its own
toolset list and scripts, and the shared `android` toolsets stay usable by both.

## End state

Known: yes
Where this goes: every Linux runner type is a container on a VM, with one host image,
one backend and one deploy path to maintain.
Reuse goals: none.
Built for it now (under ~10% extra): none.
Deferred, with trigger: a standby or suspended-VM pool, when start time hurts.
Fractional G4, when it leaves preview and a half card would do.

## Shape

Creates:
- `images/cloud/host/` (Packer template, provision script, boot service): the VM that
  runs a type's container. `images/android/gce` installs tools natively, until m5.
- `images/toolsets/docker/`: the Docker CLI, Compose and buildx, their checks.
- `images/cloud/android/Dockerfile` (m5).
- `infra/gcp/linux-vm.env`: the canary type, deleted in m2.
- `tests/unit/test_host_boot.py`: the boot service against the fake metadata server.

Modifies:
- `hooks/gcp/spawn-runner`, `hooks/gcp/lib.sh`
- `scripts/cloud/deploy.sh`, `scripts/cloud/changed-targets.sh`, `scripts/cloud/lib.sh`,
  `scripts/cloud/lock.sh`, `scripts/cloud/pr-check.sh`, `scripts/cloud/job-spec.sh`
  (removed in m4), `Makefile`,
  `images/toolsets/toolset-checks.sh`
- `images/cloud/base/Dockerfile`, `images/cloud/entrypoint.sh`,
  `images/cloud/docker-bake.hcl`, `images/cloud/orchestrator/supervisor.sh`
- `images/cloud/gis/Dockerfile`, `images/cloud/3d-gpu/Dockerfile`
- `scripts/cloud/lock-watch.sh`, `.github/workflows/lock-watch.yml`
- `runbooks/host-runner.md`, `runbooks/README.md`, `specs/design.md`
- `images/android/gce/` (Docker in m2, deleted in m5), `images/toolsets/android/`
- `infra/gcp/linux.env`, `gis.env`, `linux-gpu.env`, `3d-gpu.env`, `android.env`
- `.github/workflows/cloud-deploy.yml`, `.github/workflows/cloud-build.yml`
- `tests/unit/` (hook, deploy, supervisor, fake_gcp, bake), `tests/sessions/`
- `AGENTS.md`, `README.md`, `Makefile.md`, `specs/README.md`, `specs/gcp.md`,
  `specs/image-toolsets.md`

## Execution

Recommended: personal-plan-orchestrate, Opus high. Seven PRs, each merge deploys, and
m1's results decide the later milestones (rule 2). No `[xdeep]`.
Runner-up: this session, if the plan shrinks to m1 alone.
Chosen: personal-plan-orchestrate, Opus high (2026-12-29).

## PRs

| # | PR | Branch | Base | Steps | Tier, risk | State | Driver |
|---|---|---|---|---|---|---|---|
| 1 | - | `claude/curlew/pr1` | `main` | m1.s1-s2 | `[study]` `[security]` | - | |
| 2 | - | `claude/curlew/pr2` | `claude/curlew/pr1` | m1.s3 | `[check]` | - | |
| 3 | - | `claude/curlew/pr3` | `main` | m2.s1-s2, s4 | `[check]` | - | |
| 4 | - | `claude/curlew/pr4` | `main` | m2.s3 | `[check]` | - | |
| 5 | - | `claude/curlew/pr5` | `main` | m3.s1-s3 | `[study]` | - | |
| 6 | - | `claude/curlew/pr6` | `main` | m4.s1 | `[check]` | - | |
| 7 | - | `claude/curlew/pr7` | `main` | m5.s1-s2 | `[study]` | - | |

## Done when

Run on each PR's final head before it is merge-ready; the PR description says what it
showed. A live deploy happens only on merge, so the session tests are steps.

- PR 1: `make pre-commit MODE=android` passes, its `cloud-lint` validates the host
  template too, and each new guard test goes red with its guard removed.
- PR 2: `make cloud-smoke` for `linux` passes with the `docker` toolset's checks, the
  live ones skipped and named.
- PR 3: `make cloud-test` passes with `linux` and `gis` as VM types and no
  `linux-vm.env`.
- PR 4: `make cloud-smoke` passes for `gis` built on `linux`, and `test_bake` sees the
  new parents.
- PR 5: `make cloud-test` passes with a per-type zone, and a test fails if the reaper
  looks only in `project.env`'s zone.
- PR 6: `git grep -n 'BACKEND=run\|job-spec'` returns nothing outside `specs/`.
- PR 7: the pull request's `android` build boots the emulator under KVM in the
  container, `images/android/gce` is gone, and `android-image-smoke` still passes.

## Decision log

None yet.

## Deviations

None yet.

## Check-in queue

None yet.

## Steps

Bars: dogfoodable after m1, done after m5.

### ⬜ m1 - A `linux` session on a VM runs Docker

Beside today's `linux`, as a second environment, so daily work is untouched.

#### ⬜ s1 - [deep] The host image and its boot service

`images/cloud/host/`: Ubuntu 24.04, Docker Engine, `mirror.gcr.io` as the daemon's
registry mirror (a shared NAT address hits Docker Hub's anonymous limit), and the
type's container pre-pulled by digest. A boot service, from
`agent-gce-order.sh`, reads the work order and settings from metadata, then runs the
container with host networking, `/scratch`, `/tmp`, `/mnt/outputs` and `/mnt/datasets`
at the same paths, the Docker socket and its group, a large `/dev/shm`, and
`TESTCONTAINERS_HOST_OVERRIDE=localhost`. It powers the VM off when the container
exits or on any failure. The base and `-tools` tags from "One tree of images" are
pre-pulled too. A smoke mode runs `agent-cloud-entrypoint smoke` in the
container and reports through guest attributes.
Checkpoint: the boot contract (metadata keys, mounts, container flags).
`make cloud-lint` validates this template as it does `android`'s.
Checks: `tests/unit/test_host_boot.py`; `make cloud-lint MODE=android`.

#### ⬜ s2 - [exec] Hook, deploy and reaper

A compute type that runs a container: `spawn-runner` creates it, `deploy.sh` builds
its VM image after the container image, smokes and promotes it, and the supervisor
reaps it. Nested virtualization becomes a per-type setting. `infra/gcp/linux-vm.env`
reuses `linux`'s container.
Checks: `test_spawn_runner`, `test_deploy`, `test_supervisor`, with `fake_gcp.py`
rejecting what Compute Engine would.

#### ⬜ s3 - [exec] Docker in the images, and the acceptance test

`images/toolsets/docker` (CLI, Compose, buildx) in `agent-base`. Its smoke is marked
for VMs: only the host image's smoke mode runs it, and Cloud Run and pull request
smokes skip it by name, since they have no daemon. Each check fits the 120 s limit
(pre-pull its test images). It runs the three checks in Goal with plain `docker`, and a build `FROM`
`agent-base` with no registry sign-in; `tests/sessions/linux.md`
adds the Testcontainers run. The session `CLAUDE.md` states what's true: Docker works
on a VM type, not on a Cloud Run one, and which paths can be mounted.

#### ⬜ s4 - Owner: the canary environment

Before PR 1 merges, since its deploy builds the host image. Create "Agent: Linux VM" in claude.ai and `claude-env-linux-vm` in Secret Manager.
In `lolay/infrastructure`, add a service account for the image build VM (it has none),
with read access to Artifact Registry, that CI may act as.
Request Compute Engine G4 quota.

#### ⬜ s5 - [exec] Session test and timings

Run `tests/sessions/linux.md` on the canary. Record start time, the first
`docker run`, and any path that failed to mount, in [gcp.md](gcp.md). A failed
acceptance check or a start over 3 minutes goes to the Owner before m2.

### ⬜ m2 - `linux`, `gis` and `android` run Docker

#### ⬜ s1 - [exec] Switch `linux` and `gis`

First, what picks container types by `BACKEND=run` (pull request builds and smokes,
the lock and its weekly watch, `test_bake`) picks them by their Dockerfile instead.
A `BACKEND` change builds that type's VM image, and the orchestrator isn't deployed
unless the image is promoted, so a failed build leaves the type on Cloud Run.
Then set their env files to the VM backend, mount the outputs and datasets buckets with
gcsfuse, delete `linux-vm`, and update the specs and `AGENTS.md` ("No Docker in a
session"). The smoke VM takes the type's service account, and its smoke fails unless
both bucket paths are real mounts. Cloud Run jobs stay deployed until m4, so reverting
an env file is the rollback.
Checks: `test_lock_watch`, `test_changed_targets`, `test_deploy`;
`tests/sessions/linux.md` and `gis.md` after the merge.

#### ⬜ s2 - [exec] Docker on `android`

`images/android/gce` installs the toolset and Docker Engine, with `ubuntu` in the
`docker` group. The LXD image is left as it is. m5 replaces this image, so keep it to
those lines: it's there so `android` has Docker without waiting for m5.
Checks: the three acceptance checks in `tests/sessions/android.md`.

#### ⬜ s3 - [exec] Stack the images

`gis` builds on `linux`, and `3d-gpu` on `gis` built on CUDA. Push each node's `-tools`
image. The parent lookup (`cloud_parent_of`) reads the final stage's `FROM`, not the
first, which in `3d-gpu` is the COLMAP builder's.
Checks: `test_bake`, `test_changed_targets`, and the `gis` and `3d-gpu` smoke tests.

#### ⬜ s4 - [fast] Docker on the Mac

Wherever the docs send Apple Intelligence work to the host runner (`README.md`,
`runbooks/`, `specs/design.md`), say the same for Docker: not in a `mac` VM; use the
host runner, with whatever that Mac has installed.
Checks: read the three.

### ⬜ m3 - The GPU types run Docker, with the GPU

#### ⬜ s1 - [deep] G4 host image and per-type zone

The NVIDIA driver and Container Toolkit on the host, `--gpus all` on the session
container, Hyperdisk boot, Local SSD scratch, and a zone per type. CUDA, EGL and
Vulkan smoke tests pass inside the session container, and `docker run --gpus all`
works from it.

#### ⬜ s2 - [exec] Switch `linux-gpu` and `3d-gpu`

Needs the G4 quota.
Checks: `tests/sessions/linux-gpu.md` and `3d-gpu.md`.

#### ⬜ s3 - [exec] Automate the Python locks

The weekly watch also runs `uv lock --upgrade` for the GPU environments, merging on a
green build and smoke as for the other locks. Model weights stay pinned by hand.
Checks: `test_lock_watch`.

### ⬜ m4 - One backend

#### ⬜ s1 - [exec] Remove the Cloud Run backend

First read Cloud Run's release notes and container contract. If Google has shipped or
announced a way for a session there to run Docker, stop and ask the Owner (Q1).
Otherwise delete the job paths in the hook, deploy, supervisor and specs, and each
type's `agent-<type>` and `agent-<type>-next` jobs by name: the deploy's prune skips a
type that still has an env file.

### ⬜ m5 - `android` is managed like `linux`

#### ⬜ s1 - [deep] `android` as a container type, with a warm emulator

`images/cloud/android/Dockerfile`, `FROM` `linux`, with the three Android toolsets and
no snapshot at build (`AGENT_EMULATOR_SNAPSHOT=0`). The host image build runs the
warm-up, and the boot service mounts its directory and passes `/dev/kvm`. Both are
generic: a type with no warm-up script skips them.
Checkpoint: the warm-up contract, and the emulator's start time on a VM.
Checks: `test_host_boot`, `test_bake`; the pull request smoke boots the emulator.

#### ⬜ s2 - [exec] Switch `android` and delete the native VM

`android.env` takes the same keys as `linux.env`, plus nested virtualization. Delete
`images/android/gce` and the native-image paths in the hook, deploy and
`changed-targets.sh`. Rewrite [image-toolsets.md](image-toolsets.md)'s "`android` is
not `linux` plus Android" section, which then describes the LXD image only.
The switch happens when the deploy promotes the new image to `agent-android`, so a
failed smoke leaves the native image serving, and the hook works with both until then.
Checks: the start-time bar above in the deploy's smoke; `tests/sessions/android.md`
after the merge.

## Open questions

- **Q1. Delete the Cloud Run backend once every type runs on VMs?** Answered
  (2026-12-29): yes, as m4, unless Google plans to allow access on Cloud Run that fixes
  this. Nothing announced that day: the
  [container contract](https://docs.cloud.google.com/run/docs/container-contract) has
  no privileged mode and disables privilege escalation, and the previews (sandboxes,
  instances) don't mention Docker.
