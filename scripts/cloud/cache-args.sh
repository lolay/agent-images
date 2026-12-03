#!/bin/bash
# The BuildKit layer cache settings for one build, as `docker buildx bake --set`
# values (and docker/bake-action's `set:` lines), one per line. The one source
# for them: the deploy (cloud-deploy.yml) writes the cache and the pull request
# check (cloud-build.yml, through bake.sh) reads it.
#
#   cache-args.sh <type>|orchestrator read        cache-from, for every target in
#                                                 the build chain
#   cache-args.sh <type>|orchestrator readwrite   cache-from and cache-to
#                                                 (mode=max)
#
# The chain is read from images/cloud/docker-bake.hcl: the type's target and
# each target its `target:` contexts name, down to the root (linux-gpu:
# linux-gpu, linux-gpu-tools, linux-tools-gpu, base-gpu). Each gets the Actions
# cache scope of its own name, except the root, base or base-gpu, which gets a
# scope per type (base-<type>, base-gpu-<type>): with a lock each, two types'
# bases differ whenever their locks do, and one scope would thrash between them.
# The orchestrator is one target, scope orchestrator. The scopes are the ones
# the deploy has always written, so its existing cache stays hit.
#
# Only the deploy writes: a pull request's cache is scoped to its own ref, and
# a write would evict main's entries (specs/gcp.md, "Deploy: build, smoke,
# promote"). The type=gha backend needs the Actions runtime variables in the
# environment of whatever runs buildx (cloud-build.yml's build step exports them).
# Run from the repo root.
set -euo pipefail
shopt -s inherit_errexit

readonly bake_file=images/cloud/docker-bake.hcl

usage() {
	printf 'usage: cache-args.sh <type>|orchestrator read|readwrite\n' >&2
	exit 2
}
(($# == 2)) || usage
type="$1"
mode="$2"
[[ "$type" =~ ^[a-z0-9][a-z0-9-]*$ ]] || usage
[[ "$mode" == read || "$mode" == readwrite ]] || usage

# bake_deps <target>: the targets its own block names as `target:<name>`.
bake_deps() {
	awk -v want="$1" '
		$0 == "target \"" want "\" {" { inside = 1; found = 1; next }
		inside && $0 == "}" { inside = 0 }
		inside && match($0, /"target:[A-Za-z0-9_-]+"/) { print substr($0, RSTART + 8, RLENGTH - 9) }
		END { if (!found) exit 3 }
	' "$bake_file"
}

# chain <target>: the target, then its dependencies, depth first. A
# target the bake file lacks fails it (read into a variable: a failed process
# substitution wouldn't).
chain() {
	local target="$1" deps dep
	deps="$(bake_deps "$target")" || return 1
	printf '%s\n' "$target"
	while read -r dep; do
		[[ -z "$dep" ]] || chain "$dep" || return 1
	done <<<"$deps"
}

targets="$(chain "$type")" || {
	printf 'cache-args: no target %s in %s\n' "$type" "$bake_file" >&2
	exit 1
}
while read -r target; do
	scope="$target"
	# The root of a type's chain is shared by name; give it the type.
	[[ "$target" != base && "$target" != base-gpu ]] || scope="$target-$type"
	printf '%s.cache-from=type=gha,scope=%s\n' "$target" "$scope"
	if [[ "$mode" == readwrite ]]; then
		printf '%s.cache-to=type=gha,mode=max,scope=%s\n' "$target" "$scope"
	fi
done <<<"$targets"
