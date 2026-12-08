# This machine

A disposable Linux VM (Ubuntu 24.04, x86_64) that serves this one session and is
deleted when it ends. You're the image's `ubuntu` user, with passwordless sudo:
`sudo apt-get install` whatever a project needs. On Google Cloud (the `android`
runner type) `$AGENT_SCRATCH` is `/scratch`, on the VM's own disk: build there.

## Tools

`/etc/agent-images/versions.md` lists every tool with its version, and
`/agent-toolset-checks` checks the toolchains. Notes on the ones with traps:

<!-- toolsets -->

`gh` works without signing in: a per-session shim sends it through the session's
GitHub access. If it asks for `gh auth login`, the shim isn't on PATH. There's no
gcloud, and the image has no cloud credentials.

## Android

- SDK: `$ANDROID_HOME`, owned by you. JDK 21 is `$JAVA_HOME`.
- Google's `android` CLI is installed, with its `android-cli` skill: use it for
  SDK packages (`android sdk install …`; sdkmanager is deprecated), screenshots,
  UI layout, and docs. Pass `--no-metrics`.
- An emulator (AVD `agent`, x86_64 Google APIs image, KVM-accelerated) boots when
  the VM starts and shows up as `emulator-5554`. Run `agent-emulator wait` before
  `connectedAndroidTest` or anything else that needs a device.
- The emulator runs the newest API level, which old test libraries can break on:
  Compose's `ui-test-junit4` pulls in `espresso-core` 3.5.0, which fails on API 37
  with `NoSuchMethodException: ...InputManager.getInstance`. Pin
  `androidTestImplementation("androidx.test.espresso:espresso-core:3.7.0")` or newer.
- `agent-emulator status|stop|start` manage it. It starts clean every time and
  saves nothing. For other flags or another AVD, `agent-emulator stop` and run
  `emulator` yourself; keep `-crash-report-mode disabled` (its hang detector
  kills slow boots in a VM), or pass extra flags with
  `AGENT_EMULATOR_ARGS="…" agent-emulator start`.
- The emulator runs without a window: take device screenshots with the
  `android` CLI. The virtual display (`$DISPLAY`) is for desktop apps.
- Gradle Managed Devices work too, since KVM is available. They start their own
  emulators, so stop this one first if memory is tight.
