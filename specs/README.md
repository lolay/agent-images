# Specs

Why the runners and images are built the way they are. Start with
[design.md](design.md) for the Mac, or [gcp.md](gcp.md) for the cloud. A status comes
from the spec's own status line. `design.md`, `gcp-infrastructure.md` and
`anthropic-cloud.md` have none, and `image-toolsets.md`'s still says proposal, so those
four are summaries.

| Spec | Status | What it covers |
| --- | --- | --- |
| [design.md](design.md) | Running | The Mac runners: goals, constraints, the image, the orchestrator, and the decisions behind each |
| [linux.md](linux.md) | Built, not yet run on hardware | Android on an x86_64 Linux box with LXD, and the hardware to buy |
| [gcp.md](gcp.md) | m1 to m3 done | The GCP backend: Cloud Run types, GPU types, Android on Compute Engine, the image pipeline and the lock |
| [gcp-infrastructure.md](gcp-infrastructure.md) | Applied | What `lolay/infrastructure` sets up in GCP for the runners, and what it leaves to this repo |
| [image-toolsets.md](image-toolsets.md) | Proposal, since implemented (`images/toolsets`) | How each Linux-based type picks its tools, and what each type has |
| [anthropic-cloud.md](anthropic-cloud.md) | Measured 2026-11-06 | `linux` against Anthropic's default cloud environment: hardware, cold start, cost, tools |
| [runner-claude-md.md](runner-claude-md.md) | Approved 2026-12-08, built on the branch | What the image's `~/.claude/CLAUDE.md` and hooks say: machine facts and the bucket rule, no workflow advice |
| [claude-releases.md](claude-releases.md) | Research | How often Claude Code ships, and how fresh the images need to be |
| [secrets.md](secrets.md) | Deferred | Why sessions get no secrets, and the designs to pick from if they need some |
| [vm-sessions.md](vm-sessions.md) | Approved 2026-12-29, not started | Running every Linux type as a container on its own VM, so sessions can run Docker |
| [mac-hosts.md](mac-hosts.md) | Approved 2026-12-15, not started | Mac minis as headless run hosts, and opt-in telemetry for a capacity and usage dashboard by type |
| [telemetry.md](telemetry.md) | Design, 2026-12-15, not built | The telemetry formats and sources: capacity lines, lifecycle events, session OpenTelemetry, token minting, the GCP resources and their cost |
| [cursor.md](cursor.md) | Documented, not implemented | Running Cursor's agent instead of Claude, and where to restart if it comes back |

Reviews of `main` are logged in [reviews/](reviews/README.md). [handoffs/](handoffs/)
holds milestone handoffs and work in flight.
