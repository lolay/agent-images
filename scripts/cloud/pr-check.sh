#!/bin/bash
# The pull request check's decisions (.github/workflows/cloud-build.yml;
# specs/gcp.md, "Only main deploys"), here so they're tested: main's ruleset
# and the lock bot's auto-merge rest on `gate`.
#
#   pr-check.sh relevant              the changed paths on stdin, one a line:
#                                     print true when any is something the check
#                                     builds, smokes or tests (a cloud image's
#                                     inputs, a lock, the tests, any workflow),
#                                     else false
#   pr-check.sh targets <base> <head> the images the pull request builds, a JSON
#                                     array: what a push of <head> would deploy
#                                     (changed-targets.sh <base> <head>: the
#                                     Cloud Run types with build true, and
#                                     `orchestrator`), or every target when the
#                                     diff touches the PR build's own machinery
#                                     (forcing_paths below). <base> is the merge
#                                     base, not the base's tip
#   pr-check.sh gate <changes> <relevant> <check> <build> <targets>
#                                     the jobs' results (success, failure,
#                                     cancelled, skipped), `changes`' output and
#                                     `plan`'s targets: succeed when nothing the
#                                     check covers changed, or when check passed
#                                     and build did too (targets non-empty) or
#                                     was skipped (targets []); fail, saying
#                                     why, on anything else
set -euo pipefail

# What the check covers: the paths that build, smoke or test a cloud image
# (images/cloud/<type>/versions.lock included: a lock pull request must build),
# and every path the unit tests read, so a change to one can't pass gate
# without them: every image (the macOS template and scripts included), every
# script and hook, every workflow, and the Renovate config that bumps CI's
# tools. Docs (specs/, *.md outside images/) aren't. test_pr_check.py derives
# the paths the tests name and checks each is covered.
readonly relevant_paths='^(images/|hooks/|infra/gcp/|scripts/|tests/unit/|\.dockerignore$|Makefile$|version\.txt$|triage\.yaml$|\.github/(workflows/[^/]*\.yml|renovate\.json)$)'

# What the pull request build runs that a deploy doesn't, so changed-targets.sh
# can't see it: a change to any one builds every target. (The deploy's own
# inputs are changed-targets.sh's, the one map of which inputs rebuild which type.)
readonly forcing_paths=(
	# the workflow: its steps are what builds, smokes and reports
	.github/workflows/cloud-build.yml
	# cloud-build, cloud-smoke and cloud-targets are what the workflow's jobs run
	Makefile
	# the build and the new-lock leg's resolver
	scripts/cloud/bake.sh
	# the layer cache settings bake.sh reads
	scripts/cloud/cache-args.sh
	scripts/cloud/new-lock.sh
	# the check the build leg's records are held to
	scripts/cloud/record-check.sh
	# the orchestrator leg's check, which a deploy runs only after the merge
	scripts/cloud/check-orchestrator-flags.sh
	# the scripts that make this decision: a broken map must not certify
	# itself by skipping every build. hooks/gcp/lib.sh is the map's type list
	# and settings (gcp_types, gcp_backend), and every type's build arguments
	# read it too (lock.sh sources scripts/cloud/lib.sh, which sources it)
	scripts/cloud/changed-targets.sh
	scripts/cloud/pr-check.sh
	hooks/gcp/lib.sh
)

usage() {
	printf 'usage: pr-check.sh relevant < paths | targets <base> <head> | gate <changes> <relevant> <check> <build> <targets>\n' >&2
	exit 2
}

cmd_relevant() {
	local paths
	paths="$(cat)"
	if grep -qE "$relevant_paths" <<<"$paths"; then
		printf 'true\n'
	else
		printf 'false\n'
	fi
}

cmd_targets() {
	local base="$1" head="$2" map path forcing forced=false
	local dir
	dir="$(dirname "${BASH_SOURCE[0]}")"
	# A base that isn't a commit here makes changed-targets.sh say everything;
	# a head that isn't fails it. The diff is read into a variable, not through
	# `< <(...)`: a failed git diff there would read as no change, and build
	# nothing.
	if git cat-file -e "$base^{commit}" 2>/dev/null && git cat-file -e "$head^{commit}" 2>/dev/null; then
		local paths
		paths="$(git diff --name-only --no-renames "$base" "$head")"
		while IFS= read -r path; do
			for forcing in "${forcing_paths[@]}"; do
				[[ "$path" == "$forcing" ]] && forced=true
			done
		done <<<"$paths"
	fi
	if $forced; then
		map="$("$dir/changed-targets.sh" --all)"
	else
		map="$("$dir/changed-targets.sh" "$base" "$head")"
	fi
	jq -c '[.types[] | select(.build) | .type] + (if .orchestrator then ["orchestrator"] else [] end)' <<<"$map"
}

cmd_gate() {
	local changes="$1" relevant="$2" check="$3" build="$4" targets="$5"
	printf 'changes=%s relevant=%s check=%s build=%s targets=%s\n' "$changes" "$relevant" "$check" "$build" "$targets"
	if [[ "$changes" != success ]]; then
		printf '::error::changes: %s\n' "$changes"
		return 1
	fi
	case "$relevant" in
	false)
		printf 'Nothing cloud-build checks changed.\n'
		return 0
		;;
	true) ;;
	*)
		printf '::error::changes gave relevant=%s, not true or false\n' "$relevant"
		return 1
		;;
	esac
	# plan's targets: a JSON array, and when it's empty `build` is skipped (an
	# empty matrix is an error), which is a pass only then. A skipped build
	# with targets is a wrongly skipped one; an empty or unreadable list means
	# plan failed.
	if [[ "$targets" != '['* ]]; then
		printf '::error::plan gave targets=%s, not a JSON array\n' "$targets"
		return 1
	fi
	local want=success
	if [[ "$targets" == '[]' ]]; then
		want=skipped
	fi
	if [[ "$check" != success || "$build" != "$want" ]]; then
		printf '::error::check: %s, build: %s (targets: %s)\n' "$check" "$build" "$targets"
		return 1
	fi
}

case "${1:-}" in
relevant)
	(($# == 1)) || usage
	cmd_relevant
	;;
targets)
	(($# == 3)) || usage
	cmd_targets "$2" "$3"
	;;
gate)
	(($# == 6)) || usage
	cmd_gate "$2" "$3" "$4" "$5" "$6"
	;;
*) usage ;;
esac
