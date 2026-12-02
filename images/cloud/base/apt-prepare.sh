#!/bin/bash
# The apt bootstrap of every Cloud Run image, and the lock's simulation of it
# (specs/gcp.md, "The lock"): one sequence, run by both, so the lock resolves
# what the build installs.
#
#   apt-prepare.sh <package>...
#   apt-prepare.sh --list <file>
#       the build: images/cloud/base/Dockerfile's apt layer installs the base's
#       packages (named, or a package list read with install-toolset.sh's
#       apt_list, as every toolset layer reads its own) from the snapshot
#       APT_SNAPSHOT names (required), and leaves the settings for every toolset
#       layer after it
#   apt-prepare.sh --simulate <package>...
#       the resolve (scripts/cloud/lock.sh resolve_apt): the same steps in a
#       stock container, against today's archive (no APT_SNAPSHOT: the resolve
#       picks the snapshot), then prints `apt-get install --simulate` of the
#       packages, every type's list
# The packages must include ca-certificates: the install is what puts the CA
# certificates in for good, from the snapshot (step 6).
#
# The steps:
#   1. apt-build.conf as /etc/apt/apt.conf.d/40agent-build: a part of the
#      archive that fails to download fails each update after it
#   2. apt_update, then the bootstrap CA certificates: snapshot.ubuntu.com is
#      HTTPS only, and the stock image has none. ca-certificates' package is
#      downloaded from today's archive (plain HTTP, its hash checked against the
#      signed index), unpacked to a temporary directory, not installed, and
#      apt's https reads its certificates (Acquire::https::CAInfo, in
#      /etc/apt/apt.conf.d/45agent-bootstrap-ca) until the script ends. Nothing
#      is installed from today's archive, so every package the build installs
#      is the snapshot's, as the lock resolves it: installing ca-certificates
#      here pulled in openssl, and with it libssl3t64, at today's version, and a
#      snapshot's libssl-dev, which needs its own libssl3t64 exactly, then
#      couldn't install
#   3. the build alone: APT::Snapshot at APT_SNAPSHOT
#      (/etc/apt/apt.conf.d/50agent-snapshot)
#   4. apt-pins.sh install $APT_PINS: each pin's own snapshot as a source, its
#      version the candidate. APT_PINS is lock.sh bake-args' (the build's) or
#      resolve_apt's, both read from the type's package lists
#   5. apt_update
#   6. the install, or its simulation, then the bootstrap certificates and
#      their setting removed: every toolset layer after it reads the installed
#      ca-certificates
# apt_update is install-toolset.sh's, the one apt-get update of the cloud builds:
# it runs the update again while the archive is out of sync (its header has the
# rules), so a repository mid-sync doesn't fail the build or the resolve.
# Every install, the simulation's included, takes install-toolset.sh's
# apt_install_options, which every toolset layer's install takes too: with -y,
# apt refuses a downgrade --allow-downgrades doesn't allow, so a pin below
# what's installed resolves only as the build installs it.
#
# apt-build.conf, apt-pins.sh and install-toolset.sh are read from beside this
# script: the base Dockerfile and resolve_apt mount all four in /tmp. Run as
# root, with dpkg-deb (dpkg's, in every Ubuntu image). APT_PREPARE_ROOT
# prefixes the paths it reads and writes under /etc and /var (tests).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly here
# shellcheck source=images/toolsets/install-toolset.sh
source "$here/install-toolset.sh"
TOOLSET_LOG_NAME=apt-prepare

readonly root="${APT_PREPARE_ROOT:-}"
readonly conf_dir="$root/etc/apt/apt.conf.d"

die() {
	printf 'apt-prepare: %s\n' "$*" >&2
	exit 1
}
usage() { die "usage: apt-prepare.sh [--simulate] <package>... | apt-prepare.sh --list <file>"; }

simulate=false
if [[ "${1:-}" == --simulate ]]; then
	simulate=true
	shift
elif [[ "${1:-}" == --list ]]; then
	(($# == 2)) || usage
	list="$(apt_list "$2")" || die "couldn't read $2"
	[[ -n "$list" ]] || die "no packages in $2"
	mapfile -t list <<<"$list"
	set -- "${list[@]}"
fi
(($# > 0)) || usage
[[ "$1" != -* ]] || usage
# A pinned entry counts: a list's pin reads as name=version.
has_ca=false
for package in "$@"; do
	[[ "${package%%=*}" != ca-certificates ]] || has_ca=true
done
$has_ca || die "no ca-certificates in the packages: the bootstrap's certificates go when this ends, so the install has to put them in"
if $simulate; then
	[[ -z "${APT_SNAPSHOT:-}" ]] || die "--simulate reads today's archive; APT_SNAPSHOT is the build's"
else
	[[ -n "${APT_SNAPSHOT:-}" ]] || die "no APT_SNAPSHOT: the build passes the lock's apt-snapshot (scripts/cloud/lock.sh bake-args)"
fi
read -ra pins <<<"${APT_PINS:-}"
mapfile -t options < <(apt_install_options)
export DEBIAN_FRONTEND=noninteractive

# step <command>...: one step before the install. The build shows its output;
# the simulation's stdout is apt's answer alone, so there a step's output is
# shown only when it fails.
step_log="$(mktemp)"
bootstrap="$(mktemp -d)"
readonly step_log bootstrap ca_conf="$conf_dir/45agent-bootstrap-ca"
trap 'rm -rf "$step_log" "$bootstrap" "$ca_conf"' EXIT
step() {
	if ! $simulate; then
		"$@"
	elif ! "$@" >"$step_log" 2>&1; then
		cat "$step_log" >&2
		die "failed: $*"
	fi
}

# bootstrap_ca: step 2's certificates, from ca-certificates' package unpacked
# in $bootstrap. Every command's failure is returned: the simulation runs it
# under `!` (step), where errexit is off. Sandbox::User=root: $bootstrap is root's, and apt checks the
# package's hash against the signed index either way. apt's https method runs as
# _apt, so the bundle and its directory are world-readable.
bootstrap_ca() {
	local debs certs
	(cd "$bootstrap" && apt-get download -o APT::Sandbox::User=root ca-certificates) || return
	debs=("$bootstrap"/ca-certificates_*.deb)
	((${#debs[@]} == 1)) && [[ -f "${debs[0]}" ]] || {
		echo "apt-get download left no single ca-certificates package in $bootstrap" >&2
		return 1
	}
	dpkg-deb -x "${debs[0]}" "$bootstrap/deb" || return
	certs=("$bootstrap"/deb/usr/share/ca-certificates/mozilla/*.crt)
	[[ -f "${certs[0]}" ]] || {
		echo "no certificates in ${debs[0]##*/}" >&2
		return 1
	}
	cat "${certs[@]}" >"$bootstrap/ca.crt" || return
	chmod 755 "$bootstrap" || return
	chmod 644 "$bootstrap/ca.crt" || return
	printf 'Acquire::https::CAInfo "%s";\n' "$bootstrap/ca.crt" >"$ca_conf"
}

step install -D -m 644 "$here/apt-build.conf" "$conf_dir/40agent-build"
step apt_update
step bootstrap_ca
if ! $simulate; then
	printf 'APT::Snapshot "%s";\n' "$APT_SNAPSHOT" >"$conf_dir/50agent-snapshot"
fi
step bash "$here/apt-pins.sh" install "${pins[@]}"
step apt_update
if $simulate; then
	apt-get install "${options[@]}" --simulate "$@"
else
	apt-get install "${options[@]}" "$@"
fi
