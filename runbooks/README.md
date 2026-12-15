# Runbooks

How to set up and run the self-hosted runners we operate by hand. The GCP backend
isn't here: it deploys from `main` through CI ([specs/gcp.md](../specs/gcp.md)).

| Runbook | What it covers |
| --- | --- |
| [mac-host.md](mac-host.md) | Build the macOS image and run `mac` runners on an Apple Silicon Mac or a headless Mac mini: requirements, setup, host restarts, headless setup, debug VMs |
| [host-runner.md](host-runner.md) | One runner on the Mac itself, as you, for Apple Intelligence and anything else a VM can't do |
| [linux-host.md](linux-host.md) | Run `android` runners on an x86_64 Linux box with LXD and nested KVM |
| [rebuild.md](rebuild.md) | Stop the runners, rebuild the image, and roll it out, on either host |
