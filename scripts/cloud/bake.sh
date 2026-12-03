#!/bin/bash
# Builds one cloud image with docker buildx bake (images/cloud/docker-bake.hcl),
# the way every local and pull request build does (make cloud-build, cloud-ci,
# cloud-build.yml):
#
#   bake.sh <type> [bake options]       a runner type, from its lock: the build
#                                       arguments scripts/cloud/lock.sh bake-args
#                                       gives, with the versions report
#                                       (versions-<type>, out/versions/<type>)
#   bake.sh orchestrator [bake options] the orchestrator, with the newest Claude
#                                       Code (the bake file's
#                                       ORCHESTRATOR_CLAUDE_VERSION), or
#                                       CLAUDE_VERSION from the environment: it
#                                       has no lock (specs/gcp.md, m5)
#
# COMMIT names the commit in the versions report (default HEAD). The deploy
# builds with docker/bake-action instead, from the same lock.sh bake-args.
# CLOUD_CACHE=read adds the deploy's layer cache as cache-from only
# (scripts/cloud/cache-args.sh, the one source of the scopes): the pull request
# check sets it, with the Actions runtime variables type=gha needs. Unset, the
# default, a build uses no cache; a pull request never writes it (it would evict
# main's entries). Run from the repo root.
set -euo pipefail
shopt -s inherit_errexit

(($# >= 1)) || {
	printf 'usage: bake.sh <type>|orchestrator [bake options]\n' >&2
	exit 2
}
target="$1"
shift
readonly bake=(docker buildx bake -f images/cloud/docker-bake.hcl)

# cache_sets <target>: --set options for the layer cache, as an array in
# cache_opts: empty unless CLOUD_CACHE=read. Captured in a variable, as the
# lock's below, so a failed cache-args.sh stops the build.
cache_opts=()
cache_sets() {
	local lines line
	case "${CLOUD_CACHE:-}" in
	"") return 0 ;;
	read) ;;
	*)
		printf 'bake: CLOUD_CACHE is read or unset, not %s\n' "$CLOUD_CACHE" >&2
		return 1
		;;
	esac
	lines="$(scripts/cloud/cache-args.sh "$1" read)"
	while read -r line; do
		cache_opts+=(--set "$line")
	done <<<"$lines"
}

if [[ "$target" == orchestrator ]]; then
	# Unset or empty leaves the bake file's default, so it has no second copy
	# here (r3.f22); a runner-type pin in CLAUDE_VERSION's default never reaches it.
	if [[ -n "${CLAUDE_VERSION:-}" ]]; then
		export ORCHESTRATOR_CLAUDE_VERSION="$CLAUDE_VERSION"
	fi
	cache_sets orchestrator
	exec "${bake[@]}" "${cache_opts[@]}" "$@" orchestrator
fi

# Read into a variable, not `mapfile < <(...)`: a failed process substitution
# doesn't fail mapfile, so a bake-args that printed some lines and then died
# (an unknown line kind in the lock) built with a partial set of --set values.
# Here its exit status stops bake.sh (set -e, inherit_errexit) before any build.
output="$(scripts/cloud/lock.sh bake-args "$target")"
# A bake-args that exits 0 with nothing would build with no lock at all.
[[ -n "$output" ]] || {
	printf 'bake: no build arguments from %s'"'"'s lock\n' "$target" >&2
	exit 1
}
mapfile -t args <<<"$output"
sets=()
for arg in "${args[@]}"; do
	sets+=(--set "$arg")
done
cache_sets "$target"
COMMIT="${COMMIT:-$(git rev-parse HEAD)}" exec "${bake[@]}" "${sets[@]}" "${cache_opts[@]}" "$@" "$target" "versions-$target"
