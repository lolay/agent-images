#!/bin/bash
# The torch toolset's own steps (images/toolsets/torch), run by install-toolset.sh
# at image build, where there's no GPU: nothing here may need one. It needs uv (the
# python toolset's).
#
# - /opt/torch: Python and the locked environment (pyproject.toml, uv.lock), all
#   wheels: PyTorch's CUDA build, transformers, pillow-heif.
# - SAM 2.1 (Hiera-L) and SAM 3.1 in /opt/torch/models, in transformers' format,
#   each file at one revision and checked against its SHA-256. SAM 2.1 is Meta's
#   own upload. Meta gates its SAM 3 ones behind a manual approval, so SAM 3.1 is
#   Unsloth's bf16 copy, which carries the SAM License that redistributing it
#   requires; the license is installed with it.
#
# log and die are install-toolset.sh's.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly here
readonly root=/opt/torch

command -v uv >/dev/null || die "no uv: the torch toolset needs the python toolset"

log "Python and the locked environment in $root"
sudo install -d -o "$(id -un)" -g "$(id -gn)" -m 755 "$root"
install -m 644 "$here/pyproject.toml" "$here/uv.lock" "$root/"
export UV_PYTHON_INSTALL_DIR="$root/python" UV_PROJECT_ENVIRONMENT="$root/.venv" UV_LINK_MODE=copy
(cd "$root" && uv sync --frozen --python-preference only-managed 2>&1)
uv cache clean 2>&1

readonly sam21=https://huggingface.co/facebook/sam2.1-hiera-large/resolve/665f8e2ad61cf5f53d65644ff27c8ee525124610
readonly sam31=https://huggingface.co/unsloth/sam3.1/resolve/cd3538905f98152ba184d2791fc5aa5d06e2ae45
while read -r sum file; do
	case "$file" in
	sam2.1/*) url="$sam21/${file#*/}" ;;
	sam3.1/*) url="$sam31/${file#*/}" ;;
	*) die "no source for $file" ;;
	esac
	log "$file"
	install -d -m 755 "$root/models/${file%/*}"
	curl -fsSL --retry 3 -o "$root/models/$file" "$url"
	printf '%s  %s\n' "$sum" "$root/models/$file" | sha256sum -c --quiet -
done <"$here/models.txt"
