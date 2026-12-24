#!/bin/bash
# The spirula toolset's own steps (images/toolsets/spirula), run by
# install-toolset.sh at image build, where there's no GPU: nothing here may need
# one.
#
# - Spirula Studio's Linux release, one Vulkan binary, in /opt/spirula. It has no
#   code built per GPU, so CUDA_CAPABILITIES doesn't reach it: the driver compiles
#   its SPIR-V on the GPU the session has. Its CUDA backend would take sm_120, but
#   upstream calls it legacy, and it leaves out SfM and SAM
#   (specs/image-toolsets.md, "spirula").
# - SAM 2.1 (Hiera-L) and SAM 3 weights in /opt/spirula/models, which `spirula sam`
#   runs on the same Vulkan runtime, so no type needs PyTorch for them. They are
#   sam3.cpp's conversions, at one revision, each checked against its SHA-256.
#   Meta's own SAM 3 files are gated behind a manual approval; its license allows
#   redistribution with a copy of itself, so SAM-LICENSE.txt goes in beside them.
#
# log, die and github_latest are install-toolset.sh's.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly here
readonly root=/opt/spirula

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# SPIRULA_VERSION: a release tag (the lock's, scripts/cloud/lock.sh, or a pin),
# else the newest release.
version="${SPIRULA_VERSION:-latest}"
# Where its releases are, for the download here and for the lock, which reads it
# here (scripts/cloud/lock.sh, release_tools).
readonly SPIRULA_RELEASES=https://github.com/harry7557558/spirula-studio/releases
if [[ "$version" == latest ]]; then
	version="$(github_latest "$SPIRULA_RELEASES")"
fi
[[ "$version" =~ ^v[0-9]+(\.[0-9]+)+$ ]] || die "unexpected Spirula release '$version'"
log "Spirula Studio $version"
curl -fsSL --retry 3 -o "$work/spirula.zip" \
	"$SPIRULA_RELEASES/download/$version/spirula-${version#v}-ubuntu-vulkan-x86_64.zip"
unzip -q "$work/spirula.zip" spirula -d "$work"
sudo install -d -m 755 "$root" "$root/models"
sudo install -m 755 "$work/spirula" "$root/spirula"
sudo ln -sf "$root/spirula" /usr/local/bin/spirula
# Upstream publishes no checksums, so this catches a wrong asset or a library
# packages.txt doesn't list, not a tampered release.
reported="$(spirula --version)" || die "spirula doesn't run with the packages in packages.txt"
[[ "$reported" == "${version#v} "* ]] || die "spirula $version reports '$reported'"

readonly weights=https://huggingface.co/PABannier/sam3.cpp/resolve/a3892b63b918e872671322e116982a8910f0ffb7
while read -r sum file; do
	log "$file"
	curl -fsSL --retry 3 -o "$work/$file" "$weights/$file"
	printf '%s  %s\n' "$sum" "$work/$file" | sha256sum -c --quiet -
	sudo install -m 644 "$work/$file" "$root/models/$file"
	rm "$work/$file"
done <<'SUMS'
db302b5854ca86dc1b5af4a7de55a1b5827f81ca05325805eddb545ace7db74b sam2.1_hiera_large_f16.ggml
5dafc790c8493319f542f575e718084f4e0a452fd7e483c64853d33ffe3f1889 sam3-q4_0.ggml
SUMS
sudo install -m 644 "$here/SAM-LICENSE.txt" "$root/models/SAM-LICENSE.txt"
