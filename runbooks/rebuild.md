# Stop, rebuild, restart

The same targets work on both host types, the Mac ([mac-host.md](mac-host.md)) and the
Linux box ([linux-host.md](linux-host.md)). Claude Code upgrades itself at every VM
start, so a rebuild is for everything else: the base image, Homebrew packages, the
Android SDK. VMs already running, standby ones included, keep the image they were
cloned from, so a rebuild reaches a runner only after its VM is replaced.

## Stop

To stop the runners and keep them stopped, take down the orchestrator along with the
VMs:

```fish
make runner-uninstall      # orchestrator and every runner VM; sessions on them requeue
```

`runner-stop` alone deletes the VMs, but a running orchestrator boots replacements
right away (`RUNNER_MIN_IDLE` standby), so use it to recycle VMs, not to stop. If you
started with `make runner-run`, Ctrl-C stops the orchestrator and leaves the VMs; run
`make runner-stop` to delete them.

## Rebuild with the runners down

```fish
make runner-uninstall
make build                 # pulls the newest base image and current packages
make runner-install        # or make runner-run
make runner-status         # orchestrator healthz, then each VM
```

The runners need to be down for the build when the host is full. On a Mac the build VM
counts toward the two-VM limit, so with both slots busy it can't start. On the Linux box
the build VM wants `BUILD_MEMORY_GB` (16) on top of the runners' 24 GB each, which
leaves a 64 GB host no headroom.

### Several hosts

With more than one Mac, rebuild one host at a time, so the pool loses only that host's
two slots and the rest keep taking sessions. On each host in turn:

```fish
make runner-uninstall
make build
make runner-install
make runner-status         # healthy before you start the next host
make image-prune           # drops the older cached base images (about 80 GB each)
```

Start the next host once `make runner-status` shows this one's orchestrator and VMs
healthy.

## Roll out without a gap

On a host with room for the build VM, or with a separate build host, build while the
runners work and recycle the VMs after:

```fish
make build                 # the new image replaces agent-macos / agent-android only once finished
make runner-stop           # the running orchestrator boots replacements from the new image
```

`runner-stop` requeues any session in progress, so run it between sessions if you can.
If a separate host builds and publishes the image, run `make image-pull` on each run
host, with `IMAGE_REF` in `.env` pointing at the new tag, before `make runner-stop`.
