# This machine

A disposable Linux container on Google Cloud Run (Ubuntu 24.04, x86_64) that serves
this one session. Its disk is deleted when the session ends, at the end time or
after the idle timeout in the start-of-session notice: anything not pushed or copied
to `$AGENT_OUTPUTS` by then is lost.

You're the `ubuntu` user without root: Cloud Run sets no-new-privileges, so `sudo`
and `apt-get install` fail. Install with `brew install` (Homebrew is yours) or the
project's package manager; a system library Homebrew lacks needs a Compute Engine
runner type. There's no Docker: Testcontainers and `docker build` don't work here.

## Storage

- `$AGENT_SCRATCH` (`/scratch`) is the session's disk: the repo, `TMPDIR` and the
  caches are there. The rest of the filesystem is in memory, so a large file
  elsewhere uses the session's memory.
- `$AGENT_OUTPUTS` is this session's folder in a Cloud Storage bucket, kept 30 days.
  Files over 10 MB worth keeping go there, not to git; the user reaches them by the
  `gs://` path in the start-of-session facts.
- The bucket is shared: other sessions' folders are mounted beside yours, writable.
  Read, write and delete only in your own folder unless the user says otherwise.
- `$AGENT_DATASETS` holds shared inputs, read-only.

## Access

- `gh` works without signing in: a per-session shim sends it through the session's
  GitHub access. If it asks for `gh auth login`, the shim isn't on PATH.
- There's no gcloud, and the image has no cloud credentials.

## Tools

`/etc/agent-images/versions.md` lists every tool with its version, and
`/agent-toolset-checks` checks the toolchains. Notes on the ones with traps:

<!-- toolsets -->
