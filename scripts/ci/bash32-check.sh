#!/bin/bash
# Checks the scripts that are kept runnable under macOS's /bin/bash, which is
# 3.2: the host scripts and hooks, the GCP library and changed-targets.sh.
# cloud-test's bash is 5 and hides a bash 4 construct, so ci.yml's macOS job
# runs this through make test. bake.sh, lock.sh, lock-watch.sh and
# record-check.sh need bash 4 and aren't covered.
#
# Usage: scripts/ci/bash32-check.sh
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo"

echo "bash: $(/bin/bash -c 'echo "$BASH_VERSION"')"

mac_files=(scripts/*.sh hooks/*.sh hooks/spawn-runner hooks/gcp/lib.sh scripts/cloud/lib.sh scripts/cloud/changed-targets.sh)
status=0

# Parse them, and the other cloud scripts and hooks: bash 3.2 refuses a bash 4
# test such as [[ -v ]] here.
for file in "${mac_files[@]}" scripts/cloud/*.sh hooks/gcp/*.sh; do
	/bin/bash -n "$file" || status=1
done

# Parsing passes a bash 4 builtin, which fails only when its line runs, so look
# for them by name. Comment lines don't count.
bash4='(^|[^[:alnum:]_])(mapfile|readarray|coproc)([^[:alnum:]_]|$)|(declare|local|typeset) -[a-zA-Z]*[Ang]|\$\{[^}]*(,,|\^\^)|\[\[ (! )?-v '
hits="$(grep -HnE "$bash4" "${mac_files[@]}")" || (($? == 1))
found="$(grep -vE '^[^:]+:[0-9]+:[[:space:]]*#' <<<"$hits")" || true
if [[ -n "$found" ]]; then
	printf 'bash 4 only:\n%s\n' "$found" >&2
	status=1
fi

# Run changed-targets.sh, since an empty array under set -u only fails when it
# executes. A diff against a commit with nothing in it names every file, so the
# changed and deleted lists get real input.
empty="$(GIT_AUTHOR_NAME=check GIT_AUTHOR_EMAIL=check@invalid GIT_COMMITTER_NAME=check \
	GIT_COMMITTER_EMAIL=check@invalid git commit-tree -m empty "$(git mktree </dev/null)")"
for args in "--all" "$empty HEAD" "HEAD $empty"; do
	# shellcheck disable=SC2086 # the words are the arguments
	/bin/bash scripts/cloud/changed-targets.sh $args >/dev/null || status=1
done

# Run the real env-file check: the constructs that only fail when executed.
/bin/bash -c '
	set -euo pipefail
	source hooks/gcp/lib.sh
	AGENT_GCP_ENV_DIR=infra/gcp
	for type in $(gcp_types); do
		gcp_check_type "$type"
	done
' || status=1

# And one it must refuse: a builtin that bash lacks can leave the project-key
# guard with no keys, and every file then passes.
fixture="$(mktemp -d)"
trap 'rm -rf "$fixture"' EXIT
printf 'PROJECT_ID=p\nREGION=r\n' >"$fixture/project.env"
printf 'REGION=elsewhere\n' >"$fixture/refused.env"
refusal="$(/bin/bash -c '
	set -euo pipefail
	source hooks/gcp/lib.sh
	AGENT_GCP_ENV_DIR="$1"
	gcp_check_type refused
' _ "$fixture" 2>&1)" || true
if [[ "$refusal" != *"REGION is a project key"* ]]; then
	printf 'gcp_check_type did not refuse a project key in a type file:\n%s\n' "$refusal" >&2
	status=1
fi

((status == 0)) || {
	echo "error: a script is not bash 3.2 compatible" >&2
	exit 1
}
echo "bash 3.2 check: OK"
