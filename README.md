# agent-images

Self-hosted runners for Claude Code and the images they boot. A session in claude.ai
picks a runner type and gets a fresh machine built from this repo, thrown away when
the session ends: a macOS VM with Xcode and Simulator, an Android VM with an emulator,
or a Cloud Run container with our toolchains, with a GPU when the type has one.

What a session gets, for example:

- On `mac`, it builds a SwiftUI app and runs its tests on the iOS Simulator, in a Tart
  VM cloned for it on one of our Macs and deleted afterwards.
- On `android`, it finds the SDK installed and an emulator already booted as
  `emulator-5554` from a clean snapshot, on a Compute Engine VM with nested KVM.
- On `3d-gpu`, it renders a scene in Blender, runs COLMAP on CUDA and trains Gaussian
  splats on an RTX PRO 6000, on Cloud Run.

| Type | Runs on | Root | Status |
| --- | --- | --- | --- |
| `mac` | A Tart VM per session on our Apple Silicon Macs | sudo | Running |
| `android` | A Compute Engine VM per session; an LXD VM on a Linux box is built and waiting for hardware | sudo | Running (m2) |
| `linux` | A Cloud Run job execution per session | No | Running (m1) |
| `gis` | Cloud Run | No | Running (m2) |
| `linux-gpu`, `3d-gpu` | Cloud Run with an RTX PRO 6000 | No | Running (m3) |

What each type has installed is in
[specs/image-toolsets.md](specs/image-toolsets.md#what-each-type-has).

## Where to go next

| To | Read |
| --- | --- |
| Run VM runners on a Mac, or build the macOS image | [runbooks/mac-host.md](runbooks/mac-host.md) |
| Run one runner on the Mac itself, for Apple Intelligence | [runbooks/host-runner.md](runbooks/host-runner.md) |
| Run Android runners on a Linux box | [runbooks/linux-host.md](runbooks/linux-host.md) |
| Stop the runners, rebuild, or roll out a new image | [runbooks/rebuild.md](runbooks/rebuild.md) |
| See or change the GCP backend (`make cloud-status` shows what's live) | [specs/gcp.md](specs/gcp.md) |
| Look up a make target, including the `cloud-*` ones that build and check the GCP images locally | [Makefile.md](Makefile.md#cloud-gcp) |
| Find a component's version and where it's set | [docs/versions.md](docs/versions.md) |
| Understand why it's built this way | [specs/](specs/README.md) |
| Test a runner type end to end | [tests/sessions](tests/sessions/README.md) |

## Types and images

A **type** is what a session picks in claude.ai, named for what the work is for (plus
`-gpu` when it has one). Its **image** is `agent-<name>` (`agent-macos` for `mac`),
whatever it runs on. Where it runs is the backend's choice, not part of either name:
`android` runs on two backends from the same provisioning scripts.

Not types: `agent-base` and `agent-base-gpu` are build parents, never deployed;
`agent-orchestrator` runs Claude's orchestrator on the GCP `e2-micro`; the host runner
uses no image. Anthropic's own cloud environment isn't ours either; how it compares
with `linux` is in [specs/anthropic-cloud.md](specs/anthropic-cloud.md).

The agent is chosen per VM with `AGENT=` in `vms/<vm>.env`; today that's `claude`.
Cursor is researched but not implemented ([specs/cursor.md](specs/cursor.md)).

## License

[Apache 2.0](LICENSE), copyright 2026 Lolay, Inc. It covers the files in this repo, not
the software the images install, which keeps its own licenses.
