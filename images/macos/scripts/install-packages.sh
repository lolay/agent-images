#!/bin/bash
# Installs Brewfile.core (images/toolsets/core/Brewfile, the session tools every
# image shares) and then the macOS Brewfile, as the guest user, who owns the
# base image's Homebrew and its trust store, so each runner can upgrade its own
# CLI and sessions can install what a project needs.
set -euo pipefail

: "${STAGING_DIR:?}"

readonly brewfiles=("$STAGING_DIR/Brewfile.core" "$STAGING_DIR/Brewfile")

# Homebrew first on PATH, as in a login shell, so it doesn't warn that its git
# is shadowed by /usr/bin/git; and no environment-variable hints in build logs.
eval "$(/opt/homebrew/bin/brew shellenv)"
export HOMEBREW_NO_ENV_HINTS=1

# Packer shows stderr in red, and brew update and tap print routine progress
# there (including a note that the base image's tuist tap had local edits it set
# aside). Send those two to stdout; brew bundle keeps stderr, so a real error
# still stands out, and set -e still fails the build on any non-zero exit.
brew update --quiet 2>&1

# Homebrew refuses to load formulae from untrusted third-party taps, so trust
# each Brewfile tap before the bundle loads them, with trust_taps, the reader
# of a Brewfile's taps every image shares (images/toolsets/install-toolset.sh,
# staged beside the Brewfiles). Sourcing it only defines functions, in syntax
# macOS's bash 3.2 reads, and trust_taps uses nothing newer
# (test_install_toolset.py checks both).
# shellcheck source=images/toolsets/install-toolset.sh
source "$STAGING_DIR/install-toolset.sh"
trust_taps "${brewfiles[@]}"

# The base image ships the stable claude-code cask, which conflicts with the
# claude-code@latest the Brewfile installs; the Brewfile's channel wins.
if brew list --cask claude-code >/dev/null 2>&1; then
	brew uninstall --cask claude-code
fi

for brewfile in "${brewfiles[@]}"; do
	brew bundle --file="$brewfile"
done

# Sessions expect the image's `asc` to be asc-cli (the Brewfile's asccli
# formula). Core's conflicting `asc` formula is a different App Store Connect
# CLI that installs the same name, so finding `asc` doesn't say which one it is;
# only asc-cli's profiles subcommand has --bundle-id-id. Fail the build rather
# than ship an image whose `asc` isn't the one projects are written against.
if ! asc_help="$(asc profiles list --help 2>/dev/null)" || [[ "$asc_help" != *--bundle-id-id* ]]; then
	echo "the image's asc is not asc-cli (asc: $(command -v asc || echo none))" >&2
	echo "install the 'asccli' formula, not core's 'asc' formula" >&2
	exit 1
fi
