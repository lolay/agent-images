# Linux host (Android)

Run the `android` runners on a small x86_64 Linux box: one LXD VM per session with the
Android SDK and an emulator that runs inside the VM on nested KVM. Apple Silicon can't
run the emulator inside a VM, so Android needs this host. Hardware, the reasons for it,
and open items are in [specs/linux.md](../specs/linux.md). Any x86_64 box with VT-x or
AMD-V and 64 GB (two sessions) works; the pick there is an ASUS NUC 15 Pro.

```fish
# Ubuntu 24.04 Server, virtualization on in the firmware, this repo cloned.
make host-setup            # KVM nesting, LXD with a ZFS pool, Claude Code, lingering
sudo reboot                # picks up the lxd group and lingering
make init                  # .env from .env.linux.example
make doctor
make build                 # the agent-android LXD image (SDK, emulator snapshot)

# A separate self-hosted environment in claude.ai for this box, so sessions choose
# it for Android work. Its secret stays in ~/.config/agent-images (mode 600).
make secret-set NAME=claude-environment-secret   # prompts; or pipe it in
cp vms/example-linux.env vms/runner.env
make runner-run            # try it in the foreground
make runner-install        # systemd user unit; starts at boot, no login needed
make runner-status
```

Every session gets a fresh VM from `agent-android`, with the emulator booted as
`emulator-5554` from a clean snapshot. The VM powers off after its session and LXD
deletes it. Up to `RUNNER_MAX` (default 2) VMs, each `VM_CPU` (6) and `VM_MEMORY_GB`
(24).

To stop the runners or roll out a new image, see [rebuild.md](rebuild.md).
