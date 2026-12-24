#!/bin/bash
# The heif toolset's own steps (images/toolsets/heif), run by install-toolset.sh
# at image build: pillow-heif, and the Pillow it plugs into, in Homebrew's python3
# (the python toolset's, with uv), so `python3` opens HEIC photos with no project
# environment. Wheels only, each checked against requirements.txt's hashes: when
# Homebrew moves to a CPython pillow-heif has no wheel for, the build stops here
# and requirements.txt needs moving, rather than a session finding out.
#
# log and die are install-toolset.sh's.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly here

python="$(brew --prefix)/bin/python3"
[[ -x "$python" ]] || die "no $python: the heif toolset needs the python toolset"
log "pillow-heif in $("$python" --version)"
# Homebrew marks its Python externally managed; this is the image's build, and
# nothing in Homebrew installs either package.
uv pip install --python "$python" --break-system-packages --only-binary :all: --require-hashes \
	-r "$here/requirements.txt" 2>&1
uv cache clean 2>&1
