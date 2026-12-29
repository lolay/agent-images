#!/bin/bash
# Makes sure this user has an available simulator for each platform below (an
# iPhone and an Apple Watch), creating what's missing on the platform's newest
# runtime. Simulator devices are per user, while the runtimes are machine-wide
# (ensure-xcode.sh). The two aren't paired: xcodebuild builds and tests a watch
# app on an unpaired watch, with or without an iOS companion. A session that
# tests the two apps talking to each other runs `simctl pair` itself.
# Idempotent. Installed as ~/bin/agent-ensure-simulator; agent-runner-claude
# runs it at every start, and the image build tries it once.
#   agent-ensure-simulator              create the missing simulators
#   agent-ensure-simulator --platforms  print the platforms, for ensure-xcode.sh
set -euo pipefail

# The platforms the image supports, and the only list of them: simctl's and
# -downloadPlatform's name, device SDK, simulator SDK, and simctl's product
# family, which is also in every such device's name. The family is last because
# it can hold a space.
readonly platforms='iOS iphoneos iphonesimulator iPhone
watchOS watchos watchsimulator Apple Watch'

case "$*" in
"") ;;
--platforms)
	printf '%s\n' "$platforms"
	exit 0
	;;
*)
	echo "usage: agent-ensure-simulator [--platforms]" >&2
	exit 64
	;;
esac

log() { printf '%s agent-ensure-simulator: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

# create_simulator PLATFORM FAMILY
create_simulator() {
	local platform="$1" family="$2" pair runtime device_type
	# The newest available runtime (by version number, not list order) and, among
	# the family's devices it supports, the newest model: the highest
	# minRuntimeVersion, the OS it first shipped with. Choosing from
	# supportedDeviceTypes keeps the two compatible.
	pair="$(xcrun simctl list -j | jq -r --arg platform "$platform" --arg family "$family" '
		(.devicetypes | map({key: .identifier, value: (.minRuntimeVersion // 0)}) | from_entries) as $first_os
		| [.runtimes[] | select(.isAvailable and .platform == $platform)]
		| max_by(.version | split(".") | map(tonumber? // 0)) // empty
		| [.identifier,
			([.supportedDeviceTypes[]? | select(.productFamily == $family)]
				| max_by($first_os[.identifier] // 0) | .identifier // empty)]
		| select(length == 2) | join(" ")')" || return 1
	read -r runtime device_type <<<"$pair"
	if [[ -z "${runtime:-}" || -z "${device_type:-}" ]]; then
		log "no available $platform runtime with an $family device type" >&2
		return 1
	fi
	xcrun simctl create "$family" "$device_type" "$runtime" >/dev/null || return 1
	log "created an $family simulator ($device_type on $runtime)"
}

# One simctl call covers every platform when nothing is missing, the usual case.
devices="$(xcrun simctl list devices available)" || devices=""
status=0
# On fd 3, so nothing in the loop can read the list as its stdin.
while read -r platform _ _ family <&3; do
	if [[ "$devices" == *"$family"* ]]; then
		log "$family simulator available"
	else
		# One platform's failure must not cost a session the other's simulator.
		create_simulator "$platform" "$family" || status=1
	fi
done 3<<<"$platforms"
exit "$status"
