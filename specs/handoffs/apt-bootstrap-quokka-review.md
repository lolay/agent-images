Today `images/cloud/base/apt-prepare.sh` installs `ca-certificates` from today's Ubuntu archive before it points apt at the type's locked snapshot (snapshot.ubuntu.com is HTTPS only, and the stock image has no CA certificates). On plain Ubuntu that install pulls in `openssl`, and with it `libssl3t64` at today's version. Ubuntu shipped `libssl3t64` 3.0.13-0ubuntu3.17 after the linux and gis snapshots, so the snapshot's `libssl-dev` (which needs `libssl3t64` 3.0.13-0ubuntu3.16 exactly) can't install, and `build (linux)` and `build (gis)` fail in the native toolset on every PR (lolay/agent-images#188 is blocked on it). Moving the snapshot fixes it until the next openssl update.

This changes the bootstrap to install nothing from today's archive: it downloads the `ca-certificates` package (plain HTTP, hash checked against the signed index), unpacks its certificates to a temporary directory, and points apt's https at them (`Acquire::https::CAInfo`) until the script ends. `ca-certificates` itself now comes from the snapshot with the base's packages.

## Before and after

| Step 2 of the apt bootstrap | Before | After |
| --- | --- | --- |
| From today's archive | `ca-certificates`, `openssl`, `libssl3t64` installed | `ca-certificates` .deb downloaded, unpacked to a temp dir |
| apt's TLS trust for the snapshot | installed `ca-certificates` | temp bundle via `Acquire::https::CAInfo`, removed at exit |
| `ca-certificates` in the image | today's version | the snapshot's |
| Lock simulation's package state | a copy saved before step 2 | the live state (step 2 no longer changes it) |
| Package list without `ca-certificates` | allowed | refused |

## Review guide

Review tier: [study] [security], because it changes how every image's apt layer establishes TLS trust.
Blast radius: every Cloud Run image's base layer (all types) and the lock's resolve; a revert is safe, nothing persists past the layer.
Review time: ~10 min

1. [study] [`images/cloud/base/apt-prepare.sh`](https://github.com/lolay/agent-images/compare/main...claude/epic-dijkstra-qlb6sx#diff-f52cf4a21d25f9aac2dda924a0e16eb60eab8b63d4507e0781c20690a3fd86a2): `bootstrap_ca` changes no dpkg state, the bundle is readable by `_apt`, and the trap removes the setting and files on every exit
2. [check] [`tests/unit/test_apt_prepare.py`](https://github.com/lolay/agent-images/compare/main...claude/epic-dijkstra-qlb6sx#diff-93522a04c233b5a7da352a3c8bc253ea8c71a203e105f1cdc344a390ac93c8f2): the fake apt's HTTPS update fails without certificates, and every installed package is marked as the snapshot's
3. [skim] [`specs/gcp.md`](https://github.com/lolay/agent-images/compare/main...claude/epic-dijkstra-qlb6sx#diff-fc114caed302857ba31cdac6577a99dfcfa67c70382c6f74172f4cb17baddbd3)
4. [skim] [`images/cloud/base/Dockerfile`](https://github.com/lolay/agent-images/compare/main...claude/epic-dijkstra-qlb6sx#diff-cb081bf0498648e21c9fdd0995408ac8ccd6e5ddc655ebcb7dd9965186051099): comment only

## Validation

- `make pre-commit` (cloud-lint, cloud-test): pass, 828 tests
- Each new guard deleted in turn (install from today restored, cleanup trap, `ca-certificates` check, `CAInfo` write, empty-package check): the tests go red for each
- Against the real archive from a session: a bundle unpacked from today's `ca-certificates` .deb (112 certificates) lets `apt-get update` fetch `https://snapshot.ubuntu.com/ubuntu/20261129T125305Z`; an empty bundle fails with a certificate error
- Image build: runs in cloud-build on this PR (no Docker in a session)

## Rollback

Revert the squash commit. The bootstrap's files live only inside the base layer's `RUN`, and no lock changes.

<details open>
<summary>[study] Security: where the trust comes from</summary>

The bootstrap bundle is the same Mozilla set the `ca-certificates` package installs, from the same signed archive: `apt-get download` checks the .deb's hash against the `Packages` index, whose `InRelease` signature apt verified on the update. `APT::Sandbox::User=root` applies to that download only, since the temp directory is root's; apt's https method still runs as `_apt` and reads the bundle from a 755 directory. The bundle and `/etc/apt/apt.conf.d/45agent-bootstrap-ca` are removed when the script exits, failed or not, so toolset layers trust the snapshot's installed `ca-certificates`.

</details>

<details>
<summary>Decisions</summary>

- Unpack instead of installing and rolling back: an upgraded `libssl3t64` can't be rolled back, since today's archive may no longer have the stock image's version.
- Not pinning `openssl` to the stock image's `libssl3t64` in step 2: same reason, the version disappears from noble-updates.
- Not putting the snapshot's versions back after step 2 with `--allow-downgrades`: works for openssl's exact-version pair, but a package upgraded under a looser dependency would end at a version the lock's simulation never resolved.

</details>

Assisted-by: Claude Code

https://claude.ai/code/session_01BNKwNZ91gPNWraAT5ahVt2
