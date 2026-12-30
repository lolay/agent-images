# agent-3d-gpu's toolsets (specs/gcp.md, "Runner types"; specs/image-toolsets.md,
# "3d"): 3D reconstruction on the GPU, on agent-base-gpu (CUDA's devel image):
# core, native, display, 3d, spirula, then gpu last as in linux-gpu. No Go,
# Rust, Terraform, JDK or Chromium libraries: a session that needs one installs
# it.
# base-gpu sets the driver capabilities and the CUDA targets every build here
# reads (images/cloud/base/Dockerfile, its gpu stage). images/cloud/runner then
# adds the runner files and Claude Code. Build it with
# images/cloud/docker-bake.hcl, which supplies agent-base (base-gpu).

# COLMAP from source with CUDA (images/toolsets/3d/build-colmap.sh), from the
# packages in build-packages.txt. Only its install tree reaches the image, with
# the Ubuntu packages its binary links (the build list's at the versions it was
# built against), which the 3d toolset installs. COLMAP_VERSION is the lock's.
FROM agent-base AS colmap
ARG COLMAP_VERSION
RUN --mount=type=bind,source=images/toolsets/install-toolset.sh,target=/tmp/toolsets/install-toolset.sh \
	--mount=type=bind,source=images/toolsets/3d,target=/tmp/toolsets/3d \
	bash /tmp/toolsets/3d/build-colmap.sh

FROM agent-base

ARG APT_DROP_LISTS=true
RUN --mount=type=bind,source=images/toolsets/install-toolset.sh,target=/tmp/toolsets/install-toolset.sh \
	--mount=type=bind,source=images/toolsets/native,target=/tmp/toolsets/native \
	bash /tmp/toolsets/install-toolset.sh native
RUN --mount=type=bind,source=images/toolsets/install-toolset.sh,target=/tmp/toolsets/install-toolset.sh \
	--mount=type=bind,source=images/toolsets/display,target=/tmp/toolsets/display \
	bash /tmp/toolsets/install-toolset.sh display
COPY --from=colmap /opt/colmap /opt/colmap
# The locked Blender release (scripts/cloud/lock.sh bake-args).
ARG BLENDER_VERSION
RUN --mount=type=bind,source=images/toolsets/install-toolset.sh,target=/tmp/toolsets/install-toolset.sh \
	--mount=type=bind,source=images/toolsets/3d,target=/tmp/toolsets/3d \
	bash /tmp/toolsets/install-toolset.sh 3d

# The locked Spirula Studio release (scripts/cloud/lock.sh bake-args).
ARG SPIRULA_VERSION
RUN --mount=type=bind,source=images/toolsets/install-toolset.sh,target=/tmp/toolsets/install-toolset.sh \
	--mount=type=bind,source=images/toolsets/spirula,target=/tmp/toolsets/spirula \
	bash /tmp/toolsets/install-toolset.sh spirula

# The locked VirtualGL release (scripts/cloud/lock.sh bake-args).
ARG VIRTUALGL_VERSION
RUN --mount=type=bind,source=images/toolsets/install-toolset.sh,target=/tmp/toolsets/install-toolset.sh \
	--mount=type=bind,source=images/toolsets/gpu,target=/tmp/toolsets/gpu \
	bash /tmp/toolsets/install-toolset.sh gpu
