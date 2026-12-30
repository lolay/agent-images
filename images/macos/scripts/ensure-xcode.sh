#!/bin/bash
# Makes sure Xcode is ready for the guest user and fails the build if not. The
# base image follows :latest, so this checks rather than assumes. Every step is
# a no-op when already done. Runs in the guest as that user (passwordless sudo),
# after setup-user.sh (installs agent-ensure-simulator, which has the list of
# platforms) and install-packages.sh (needs jq).
#
# Machine-wide: an Xcode.app selected (its developer dir provides the command
# line tools, so no separate CLT package is needed), license accepted, first
# launch done, each platform's SDKs and simulator runtime (iOS and watchOS),
# developer tools security, and automation mode for macOS UI tests. Per user:
# membership in _developer and a simulator for each platform, which
# agent-runner-claude also ensures at every start.
set -Eeuo pipefail
# set -e exits without a word when the failing command prints nothing, or when
# $(...) caught what it printed, so name it. -E: functions have the trap too,
# where $* is what the function was given. No line number: macOS's bash 3.2
# gets $LINENO wrong here inside if and loop blocks.
trap 'printf "ensure-xcode: exit %s: %s%s\n" "$?" "$BASH_COMMAND" "${FUNCNAME:+ (in $FUNCNAME $*)}" >&2' ERR

: "${GUEST_USER:?}"

eval "$(/opt/homebrew/bin/brew shellenv)"

log() { printf '==> ensure-xcode: %s\n' "$*"; }
# A login shell, so the user's PATH (~/.zprofile) applies, as it does at runtime.
login_shell() { /bin/zsh -lc "$1"; }
fail() {
	printf 'ensure-xcode: %s\n' "$*" >&2
	exit 1
}
runtime_available() {
	local runtimes
	runtimes="$(xcrun simctl list runtimes available)" && grep -q "^$1 " <<<"$runtimes"
}

developer_dir="$(xcode-select -p)"
if [[ "$developer_dir" != */Xcode*.app/Contents/Developer ]]; then
	xcode_app="$(find /Applications -maxdepth 1 -name 'Xcode*.app' | sort | tail -n 1)"
	[[ -n "$xcode_app" ]] || {
		echo "no Xcode*.app in /Applications and xcode-select points at $developer_dir" >&2
		exit 1
	}
	log "selecting $xcode_app (was $developer_dir)"
	sudo xcode-select -s "$xcode_app/Contents/Developer"
fi
log "using $(xcode-select -p)"

log "accepting the license and running first launch"
sudo xcodebuild -license accept
sudo xcodebuild -runFirstLaunch

# The SDKs ship inside Xcode; the simulator runtimes are separate downloads that
# a base image may lack. The list is on fd 3, so nothing here reads it as stdin.
platforms="$("$HOME/bin/agent-ensure-simulator" --platforms)"
while read -r platform device_sdk simulator_sdk _ <&3; do
	for sdk in "$device_sdk" "$simulator_sdk"; do
		sdk_path="$(xcrun --sdk "$sdk" --show-sdk-path)" || fail "this Xcode has no $sdk SDK"
		log "$sdk SDK at $sdk_path"
	done
	if ! runtime_available "$platform"; then
		log "no $platform simulator runtime; downloading it"
		xcodebuild -downloadPlatform "$platform" || fail "couldn't download the $platform simulator runtime"
		runtime_available "$platform" || fail "no available $platform simulator runtime, even after downloading it"
	fi
	log "$platform simulator runtime available"
done 3<<<"$platforms"

log "enabling developer tools for $GUEST_USER"
sudo DevToolsSecurity -enable
sudo dseditgroup -o edit -a "$GUEST_USER" -t user _developer
# macOS UI tests (XCUITest on a Mac app) otherwise stop at an authentication
# prompt. Checked, not set: from macOS 27.3 the tool refuses root and changes the
# setting only from the GUI session, which Packer's SSH isn't, so the Cirrus base
# image sets it. With no argument the tool only reports, and any user can ask.
automation_status="$(automationmodetool 2>&1)" || {
	printf 'automationmodetool failed: %s\n' "$automation_status" >&2
	exit 1
}
[[ "$automation_status" == *"DOES NOT REQUIRE user authentication"* ]] || {
	printf 'the base image must allow Automation Mode without authentication; automationmodetool says:\n%s\n' "$automation_status" >&2
	exit 1
}
log "Automation Mode needs no authentication"

log "verifying as $GUEST_USER"
login_shell 'xcodebuild -version'
login_shell 'xcrun --sdk macosx --show-sdk-path'
dseditgroup -o checkmember -m "$GUEST_USER" _developer

# Packer's SSH session isn't the GUI session, so CoreSimulator may not serve it;
# agent-runner-claude retries in the real session at every start.
if ! login_shell 'agent-ensure-simulator'; then
	log "warning: couldn't create every simulator at build time; the runner retries at start"
fi
