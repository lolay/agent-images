# agent-linux-gpu's toolsets (specs/gcp.md, "Runner types"; specs/image-toolsets.md):
# linux plus the GPU. agent-linux here is images/cloud/linux's toolsets built on
# base-gpu (CUDA's devel image) rather than on agent-base, so linux-gpu has
# everything linux has and can't drift from it; this adds heif, spirula (with the
# SAM weights), then gpu last, since it changes most while GPU rendering on Cloud
# Run is being worked out. base-gpu sets the driver capabilities and the CUDA
# targets every GPU type needs (images/cloud/base/Dockerfile, its gpu stage).
# images/cloud/runner then adds the runner files and Claude Code. Build it with
# images/cloud/docker-bake.hcl, which supplies agent-linux.
FROM agent-linux

ARG APT_DROP_LISTS=true
RUN --mount=type=bind,source=images/toolsets/install-toolset.sh,target=/tmp/toolsets/install-toolset.sh \
	--mount=type=bind,source=images/toolsets/heif,target=/tmp/toolsets/heif \
	bash /tmp/toolsets/install-toolset.sh heif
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
