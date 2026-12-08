#!/bin/bash
# What a push to main redeploys (specs/gcp.md, "What a push to main deploys"):
#
#   changed-targets.sh <base> <head>    the targets the diff touches
#   changed-targets.sh --all            every target
#   changed-targets.sh --schedule <class>
#                                       the types whose REBUILD is <class>
#                                       (nightly or weekly; unset is nightly),
#                                       and the orchestrator with nightly
#
# Prints {"types": [{"type": "linux", "build": true}, ...], "vms": [{"type":
# "android"}, ...], "orchestrator": bool, "prune": bool}. types are the Cloud
# Run types (BACKEND=run, the default): build is false when only the type's env
# file changed, so the deploy rewrites the job and reuses the live image, unless
# base had no job to reuse (deployed_at_base). vms
# are the Compute Engine types (BACKEND=compute) whose image needs a Packer
# build; their env file alone rebuilds nothing, since the hook reads it from
# the orchestrator image. prune is true when a type's env file was deleted (or
# renamed), so its jobs, VMs and images go too. A base that isn't a commit here (none yet, or
# gone after a force push) means everything. Run from the repo root.
set -euo pipefail

all=false
schedule=""
if [[ "${1:-}" == "--all" ]]; then
	all=true
elif [[ "${1:-}" == "--schedule" ]]; then
	if (($# != 2)) || [[ ! "$2" =~ ^(nightly|weekly)$ ]]; then
		printf 'usage: %s --schedule nightly|weekly\n' "$(basename "$0")" >&2
		exit 2
	fi
	schedule="$2"
elif (($# == 2)); then
	base="$1" head="$2"
	# A head that isn't here is an error, never an empty diff: that would
	# deploy, or build on a pull request, nothing.
	git cat-file -e "$head^{commit}" 2>/dev/null || {
		printf '%s: head %s is not a commit here\n' "$(basename "$0")" "$head" >&2
		exit 1
	}
	if [[ -z "$base" ]] || ! git cat-file -e "$base^{commit}" 2>/dev/null; then
		all=true
	fi
else
	printf 'usage: %s <base> <head> | --all | --schedule nightly|weekly\n' "$(basename "$0")" >&2
	exit 2
fi

# shellcheck source=scripts/cloud/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
AGENT_GCP_ENV_DIR=infra/gcp
# read_lines <array>: stdin's lines into the array. A read, not mapfile, which
# the Mac's bash 3.2 lacks (the Makefile runs this script there).
read_lines() {
	local IFS=$'\n'
	read -r -d '' -a "$1" || true
}

# An empty array is unset to bash 3.2 under set -u, so the ones that can be
# empty expand as ${a[@]+"${a[@]}"}.
types=()
read_lines types < <(gcp_types)

changed=()
deleted=()
if ! $all && [[ -z "$schedule" ]]; then
	# --no-renames: a renamed file is its old path deleted and its new one
	# added, so renaming a type's env file prunes the old type (r1.f7).
	# Read into variables, not `read_lines < <(...)`: a failed process substitution
	# doesn't fail the read, and an empty list would build and deploy nothing.
	diff="$(git diff --name-only --no-renames "$base" "$head")"
	gone="$(git diff --name-only --no-renames --diff-filter=D "$base" "$head" -- 'infra/gcp/*.env')"
	[[ -z "$diff" ]] || read_lines changed <<<"$diff"
	[[ -z "$gone" ]] || read_lines deleted <<<"$gone"
fi

touched() {
	local pattern path
	for path in ${changed[@]+"${changed[@]}"}; do
		for pattern in "$@"; do
			# shellcheck disable=SC2053 # the patterns are globs on purpose
			[[ "$path" == $pattern ]] && return 0
		done
	done
	return 1
}

# What every type is built from. A toolset's own directory rebuilds only the
# types that install it (cloud_image_paths); the scripts beside them, every type.
# lock.sh and the lib.sh it reads a type's toolsets with are build inputs too:
# the deploy's build arguments are `lock.sh bake-args` (the lock's lines as
# *_VERSION and the rest, and APT_PINS from the package lists), so a change to
# either changes what every type is built with (r3.f4). (A * in these patterns
# also matches /, so the scripts are named outright.)
readonly every_type=(
	"images/shared/*" "images/toolsets/install-toolset.sh" "images/toolsets/write-claude-md.sh"
	"images/toolsets/toolset-checks.sh" "images/toolsets/toolset-profile.sh" "images/toolsets/write-versions.sh"
	"images/toolsets/skills/*"
	"images/cloud/entrypoint.sh" "images/cloud/runner/*"
	"images/cloud/docker-bake.hcl" ".dockerignore" "infra/gcp/project.env"
	"scripts/cloud/lock.sh" "scripts/cloud/lib.sh"
)

# vm_image_paths <type>: a Compute Engine type's image is built by Packer from
# images/<type> (images/<type>/gce), with the toolsets in its toolsets.txt.
vm_image_paths() {
	local toolset
	printf 'images/%s/*\n' "$1"
	while read -r toolset; do
		printf 'images/toolsets/%s/*\n' "$toolset"
	done < <(sed -e 's/#.*//' -e 's/[[:space:]]*$//' -e '/^$/d' "images/$1/toolsets.txt" 2>/dev/null)
}

# What every Compute Engine image is built from, besides its own paths.
readonly every_vm=(
	"images/shared/*" "images/toolsets/install-toolset.sh" "images/toolsets/write-claude-md.sh"
	"images/toolsets/toolset-checks.sh" "images/toolsets/toolset-profile.sh" "images/toolsets/write-versions.sh"
	"images/toolsets/skills/*"
	"infra/gcp/project.env"
)

# A scheduled run rebuilds its class's types in full and nothing else; the
# orchestrator (Claude Code, the hooks) rides the nightly.
if [[ -n "$schedule" ]]; then
	jq -n --argjson types "$(for type in "${types[@]}"; do
		[[ "$(gcp_rebuild_class "$type")" == "$schedule" ]] || continue
		jq -cn --arg type "$type" --arg backend "$(gcp_backend "$type")" '{type: $type, backend: $backend}'
	done | jq -cs .)" --argjson orchestrator "$([[ "$schedule" == nightly ]] && echo true || echo false)" '
		{types: [$types[] | select(.backend == "run") | {type, build: true}],
		 vms: [$types[] | select(.backend == "compute") | {type}],
		 orchestrator: $orchestrator, prune: false}'
	exit 0
fi

# deployed_at_base <type>: whether <type> had a job at base, the last successful
# push deploy: its env file was there without DEPLOY=false. An env-only change to
# a type that didn't (a new env file, or DEPLOY=false just removed) has no live
# image for deploy.sh's --live to reuse, so it builds. Reads base's files with
# the same parser as everything else (gcp_deploys).
base_env=""
deployed_at_base() {
	if [[ -z "$base_env" ]]; then
		base_env="$(mktemp -d)"
		trap 'rm -rf "$base_env"' EXIT
	fi
	git show "$base:infra/gcp/project.env" >"$base_env/project.env" 2>/dev/null &&
		git show "$base:infra/gcp/$1.env" >"$base_env/$1.env" 2>/dev/null &&
		AGENT_GCP_ENV_DIR="$base_env" gcp_deploys "$1"
}

entries=()
vms=()
own=()
for type in "${types[@]}"; do
	if [[ "$(gcp_backend "$type")" == compute ]]; then
		read_lines own < <(vm_image_paths "$type")
		if $all || touched "${every_vm[@]}" ${own[@]+"${own[@]}"}; then
			vms+=("$(jq -cn --arg type "$type" '{type: $type}')")
		fi
		continue
	fi
	read_lines own < <(cloud_image_paths "$type")
	if $all || touched "${every_type[@]}" ${own[@]+"${own[@]}"} ||
		{ touched "infra/gcp/$type.env" && gcp_deploys "$type" && ! deployed_at_base "$type"; }; then
		entries+=("$(jq -cn --arg type "$type" '{type: $type, build: true}')")
	elif touched "infra/gcp/$type.env" "scripts/cloud/job-spec.sh"; then
		entries+=("$(jq -cn --arg type "$type" '{type: $type, build: false}')")
	fi
done

# The orchestrator image's build inputs beside its own directory: the hooks
# (hooks/lib.sh and hooks/gcp), the apt settings and the installer whose
# apt_update its build sources (images/cloud/orchestrator/Dockerfile).
orchestrator=false
if $all || touched "hooks/lib.sh" "hooks/gcp/*" "images/cloud/orchestrator/*" "infra/gcp/*.env" \
	"images/cloud/docker-bake.hcl" ".dockerignore" \
	"images/cloud/base/apt-build.conf" "images/toolsets/install-toolset.sh"; then
	orchestrator=true
fi

prune=false
if $all || ((${#deleted[@]} > 0)); then
	prune=true
fi

vms_json="$(printf '%s\n' ${vms[@]+"${vms[@]}"} | jq -cs 'map(select(. != null))')"
printf '%s\n' ${entries[@]+"${entries[@]}"} | jq -cs --argjson vms "$vms_json" --argjson orchestrator "$orchestrator" \
	--argjson prune "$prune" '{types: map(select(. != null)), vms: $vms, orchestrator: $orchestrator, prune: $prune}'
