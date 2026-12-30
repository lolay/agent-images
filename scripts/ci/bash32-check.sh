#!/bin/bash
# Checks the host scripts and the GCP library still run under /bin/bash, which
# on macOS is bash 3.2: no mapfile, declare -A, [[ -v ]], ${x,,}. They are kept
# runnable there to try things on a Mac, but cloud-test's bash is 5 and hides a
# bash 4 construct, so ci.yml's macOS job runs this through make test.
#
# Usage: scripts/ci/bash32-check.sh
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo"

echo "bash: $(/bin/bash -c 'echo "$BASH_VERSION"')"

# Parse every host-side script and library: a bash 4 test or syntax fails here.
status=0
for file in scripts/*.sh scripts/cloud/*.sh hooks/*.sh hooks/gcp/*.sh; do
	/bin/bash -n "$file" || status=1
done

# The scripts the Makefile runs on the Mac: run them, since an empty array
# under set -u or a bash 4 builtin only fails when it executes.
for args in "--all" "HEAD HEAD"; do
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

((status == 0)) || {
	echo "error: a script is not bash 3.2 compatible" >&2
	exit 1
}
echo "bash 3.2 check: OK"
