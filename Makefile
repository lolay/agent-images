# agent-images Makefile
#
# Single source of truth for building the macOS agent-runner image and running
# VMs cloned from it. Humans, agents, and CI run the same verbs; CI calls
# `make <target>`.
#
# Two host roles (make doctor checks each with triage; see triage.yaml):
#   build host  tart, packer, python3, shellcheck, shfmt, triage  (make build, ci)
#   run host    tart, claude, triage                              (make runner-*)
# A Linux host (x86_64, KVM) is both, for the Linux runner image: build,
# doctor, runner-*, and secret-set run scripts/linux/ there, and make
# host-setup prepares it (LXD, nesting, claude). See specs/linux.md.
# The cloud-* targets build and check the GCP runner images on Linux with Docker
# (specs/gcp.md); they never deploy, which only a push to main does.
#
# Conventions:
#   - `.DEFAULT_GOAL := help`; bare `make` prints grouped targets.
#   - Self-documenting: `## comment` after a target; `##@ Section` for headers.
#   - Remote-mutating targets under `##@ Danger` with CONFIRM_* guards.
#
# See Makefile.md for the narrative reference.

SHELL := bash

.DEFAULT_GOAL := help

# Local settings and overrides (IMAGE_REF, REGISTRY, RUNNER_*). Never committed.
-include .env
export

.PHONY: help init build lint format test ci pre-commit doctor clean host-setup \
        runner-run runner-install runner-uninstall runner-stop runner-status \
        host-runner-run host-runner-install host-runner-uninstall host-runner-status \
        image-pull image-prune vm-create vm-start vm-configure vm-up vm-stop vm-status vm-logs \
        vm-versions vm-list vm-delete secret-set \
        gh-runs-list gh-runs-watch gh-runs-status bump publish \
        cloud-build cloud-smoke cloud-lint cloud-test cloud-ci cloud-targets cloud-status

MODE ?= run
HOST_OS := $(shell uname -s)
GH_LIMIT ?= 50
LEVEL ?= patch

MACOS_DIR := images/macos
SHARED_DIR := images/shared
ANDROID_DIR := images/android
# The android type's Compute Engine image (Packer), built by the deploy on main.
ANDROID_GCE_DIR := $(ANDROID_DIR)/gce
BUILD_DIR := build
LOG_DIR := $(BUILD_DIR)/logs
IMAGE_NAME := agent-macos
# Packer builds here, then build swaps it into IMAGE_NAME, so runner VMs (which
# clone IMAGE_NAME) never clone a half-built image.
PKR_VAR_vm_name := $(IMAGE_NAME)-next
ifeq ($(HOST_OS),Linux)
# The LXD image alias scripts/linux/build-image.sh publishes.
IMAGE_REF ?= agent-android
else
IMAGE_REF ?= $(IMAGE_NAME)
endif
VM ?=
# The host runner's context directory: where make was started (make -C keeps it).
DIR ?= $(PWD)
ifeq ($(HOST_OS),Linux)
VM_CPU ?= 6
VM_MEMORY_GB ?= 24
else
VM_CPU ?= 4
VM_MEMORY_GB ?= 12
endif
LOG_LINES ?= 100
TART_CACHE_GB ?= 200
VERSION := $(shell cat version.txt)
REGISTRY ?=
SECRET_NAMES := claude-environment-secret
# The base image's own user, which runs the runner: Cirrus's admin on macOS,
# Ubuntu's cloud image user on Linux.
ifeq ($(HOST_OS),Linux)
GUEST_USER := ubuntu
HOST_SCRIPTS := scripts/linux
ENV_EXAMPLE := .env.linux.example
else
GUEST_USER := admin
HOST_SCRIPTS := scripts
ENV_EXAMPLE := .env.example
endif

# Base image: the newest Xcode image for the build host's macOS, pulled fresh on
# every build. A guest can't run a newer macOS than its host, so the host decides.
# Cirrus names images by macOS codename; a new major version needs one line here.
HOST_MACOS_MAJOR := $(shell sw_vers -productVersion 2>/dev/null | cut -d. -f1)
MACOS_CODENAME_15 := sequoia
MACOS_CODENAME_26 := tahoe
MACOS_CODENAME_27 := golden-gate
MACOS_CODENAME ?= $(MACOS_CODENAME_$(HOST_MACOS_MAJOR))
PKR_VAR_base_image ?= ghcr.io/cirruslabs/macos-$(MACOS_CODENAME)-xcode:latest

# The GCP runners (specs/gcp.md): the Cloud Run images, the orchestrator
# container, the hook and the deploy scripts. Built and tested on Linux with
# Docker; the deploy itself runs only from main, in GitHub Actions. With them,
# the scripts CI installs its tools with (scripts/ci), which both workflows run,
# and the setup script that gives Anthropic's cloud agent-linux's toolsets
# (scripts/anthropic), so a session's gate (cloud-lint) lints them too.
CLOUD_SCRIPTS := $(wildcard images/cloud/*.sh images/cloud/base/*.sh images/cloud/runner/*.sh images/cloud/runner/claude/hooks/*.sh \
                   images/toolsets/*.sh images/toolsets/*/*.sh \
                   images/cloud/orchestrator/*.sh scripts/cloud/*.sh scripts/ci/*.sh scripts/anthropic/*.sh hooks/lib.sh hooks/gcp/*.sh \
                   images/android/*.sh images/android/gce/*.sh images/android/gce/files/*.sh) hooks/gcp/spawn-runner
# Every Cloud Run type (the BACKEND=run files in infra/gcp) and the orchestrator:
# what TYPE=all and cloud-ci build, and the pull request check's matrix.
CLOUD_TARGETS = $(shell scripts/cloud/changed-targets.sh --all | jq -r '.types[].type, "orchestrator"')
# Not exported: the bare `export` above expands every exported variable for each
# recipe, so any target would run the script, which needs a newer bash than macOS's.
unexport CLOUD_TARGETS
# The workflows that build, check and deploy the cloud images, and the lock
# watch: what cloud-lint runs actionlint on. actionlint comes through Go's module
# proxy (checksummed by sum.golang.org), at a version that knows schedules'
# `timezone`.
CLOUD_WORKFLOWS := $(wildcard .github/workflows/cloud-*.yml) .github/workflows/lock-watch.yml
ACTIONLINT_VERSION := v1.7.12
# TYPE=all builds every type and the orchestrator (CLOUD_TARGETS).
TYPE ?= linux
# CLAUDE_VERSION=<version or channel> builds the orchestrator with that Claude
# Code; unset, it takes the bake file's ORCHESTRATOR_CLAUDE_VERSION, the newest.
# Runner types take theirs from their lock (scripts/cloud/bake.sh).

SHELL_SCRIPTS := $(wildcard $(MACOS_DIR)/scripts/*.sh $(MACOS_DIR)/files/*.sh \
                   $(SHARED_DIR)/*.sh $(SHARED_DIR)/runners/*.sh $(SHARED_DIR)/claude/hooks/*.sh \
                   $(ANDROID_DIR)/scripts/*.sh $(ANDROID_DIR)/files/*.sh \
                   scripts/*.sh scripts/linux/*.sh hooks/spawn-runner hooks/linux/spawn-runner) \
                 $(CLOUD_SCRIPTS)

confirm = @if [ -z "$($(1))" ]; then \
  printf 'Refusing to run "make %s": %s\nRe-run with %s=1.\n' "$@" "$(2)" "$(1)"; \
  exit 1; \
fi

# Tart targets; a Linux host manages its VMs with lxc.
require_macos = @[ "$(HOST_OS)" = "Darwin" ] || { printf 'make %s needs Tart (macOS). On Linux: lxc list, lxc exec <vm> -- bash, lxc console <vm>\n' "$@" >&2; exit 1; }

require_vm = @[ -n "$(VM)" ] || { printf 'Set VM=<name>, e.g. make $@ VM=debug-1\n' >&2; exit 1; }

# runner-N names belong to the orchestrator; a manual VM by that name would block a slot.
require_manual_vm = @[ -n "$(VM)" ] || { printf 'Set VM=<name>, e.g. make $@ VM=debug-1\n' >&2; exit 1; }; \
  if [[ "$(VM)" =~ ^runner-[0-9]+$$ ]]; then printf '%s is reserved for runner VMs; pick another name\n' "$(VM)" >&2; exit 1; fi

##@ Develop

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z0-9_.-]+:.*?##/ {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2} /^##@/ {printf "\n\033[1m%s\033[0m\n", substr($$0,5)}' $(MAKEFILE_LIST)

init: ## Install Packer plugins (build hosts) and create .env if missing
	@[ -f .env ] || { cp $(ENV_EXAMPLE) .env; printf 'Created .env from $(ENV_EXAMPLE).\n'; }
	@if command -v packer >/dev/null 2>&1; then packer init $(MACOS_DIR); \
	else printf 'packer not found; skipping plugin install (fine on a run host).\n'; fi

doctor: ## Check this host with triage (read-only). MODE=run|build (macOS); a session: MODE=android adds Packer; Linux has one profile
ifneq ($(AGENT_TYPE),)
	@# A Cloud Run runner session (AGENT_TYPE is set) isn't a host: the Linux
	@# profile's checks (VT-x, LXD, vms/runner.env) would all fail there, so it
	@# checks what make cloud-lint and make cloud-test need instead (MODE's
	@# default, run), plus Packer for make cloud-lint MODE=android.
	@command -v triage >/dev/null 2>&1 || { printf 'triage not found; see https://github.com/lolay/triage\n' >&2; exit 1; }
	@case "$(MODE)" in run) profile=session;; android) profile=session-android;; \
	  *) printf 'MODE must be run or android in a session\n' >&2; exit 1;; esac; \
	triage --profile "$$profile"
else ifeq ($(HOST_OS),Linux)
	@command -v triage >/dev/null 2>&1 || { printf 'triage not found; see https://github.com/lolay/triage\n' >&2; exit 1; }
	triage --profile linux --var image_ref=$(IMAGE_REF)
else
	@command -v triage >/dev/null 2>&1 || { printf 'triage not found; run:\n  brew tap lolay/tap && brew trust lolay/tap && brew install lolay/tap/triage\n' >&2; exit 1; }
	@case "$(MODE)" in run) profile=default;; build) profile=build;; \
	  *) printf 'MODE must be run or build\n' >&2; exit 1;; esac; \
	triage --profile "$$profile" --var image_ref=$(IMAGE_REF)
endif

host-setup: ## Linux: set up this host (KVM nesting, LXD with a ZFS pool, claude, lingering)
	@[ "$(HOST_OS)" = "Linux" ] || { printf 'make host-setup is for the Linux host; see runbooks/mac-host.md for macOS\n' >&2; exit 1; }
	scripts/linux/host-setup.sh

build: ## Build the image: macOS on the newest Xcode image for this host's macOS; Linux via LXD
ifeq ($(HOST_OS),Linux)
	@# ALLOW_STDERR publishes a build that isn't green, so it's for one build: the
	@# command line or the environment. Assigned in .env (any form: =, +=, ?=, :=,
	@# export, override), which this file exports to every target, it would
	@# publish every bad build; make's origin says where it came from.
	@case "$(origin ALLOW_STDERR)" in undefined | environment | "command line") ;; \
	  *) printf 'ALLOW_STDERR is set in .env, so every build that is not green would publish; remove it and pass it for one build: ALLOW_STDERR=1 make build\n' >&2; exit 1 ;; esac
	scripts/linux/build-image.sh
else
	@[ -n "$(MACOS_CODENAME)" ] || { printf 'No Cirrus image codename for macOS %s; add MACOS_CODENAME_%s to the Makefile\n' \
	  "$(HOST_MACOS_MAJOR)" "$(HOST_MACOS_MAJOR)" >&2; exit 1; }
	@# A build killed before Packer cleaned up leaves its VM, and the Tart plugin
	@# ignores -force: tart clone then refuses the name. A running one may be
	@# another build's, so that stops here.
	@if vm="$$(tart get $(PKR_VAR_vm_name) --format json 2>/dev/null)"; then \
	  if grep -Eq '"State" *: *"running"' <<<"$$vm"; then \
	    printf '%s is running: another build may be using it. If none is, run: make vm-delete VM=%s\n' \
	      "$(PKR_VAR_vm_name)" "$(PKR_VAR_vm_name)" >&2; exit 1; fi; \
	  printf 'Deleting %s, left by a build that did not finish\n' "$(PKR_VAR_vm_name)"; \
	  tart delete $(PKR_VAR_vm_name); fi
	@# Clone would reuse a cached :latest; pull checks for a newer one first.
	tart pull $(PKR_VAR_base_image)
	mkdir -p $(BUILD_DIR)
	packer build -force $(MACOS_DIR)
	@# Only a finished build reaches IMAGE_NAME. A runner VM cloning in the moment
	@# between delete and rename fails its spawn, and the session is re-offered.
	@if tart get $(IMAGE_NAME) >/dev/null 2>&1; then tart delete $(IMAGE_NAME); fi
	tart rename $(PKR_VAR_vm_name) $(IMAGE_NAME)
	@printf 'Built %s on %s\n' "$(IMAGE_NAME)" "$(PKR_VAR_base_image)"
endif

lint: ## Check formatting and static analysis (no writes)
	packer fmt -check -recursive $(MACOS_DIR)
	shellcheck -x $(SHELL_SCRIPTS)
	shfmt -d $(SHELL_SCRIPTS)
	@for plist in $(MACOS_DIR)/files/*.plist; do plutil -lint "$$plist"; done
	@python3 -m json.tool $(SHARED_DIR)/claude/settings.json >/dev/null && printf '%s: OK\n' $(SHARED_DIR)/claude/settings.json

format: ## Auto-fix Packer and shell formatting
	packer fmt -recursive $(MACOS_DIR)
	shfmt -w $(SHELL_SCRIPTS)

test: ## Validate the macOS Packer template (packer validate) and that the host scripts run under /bin/bash 3.2; the unit tests are make cloud-test
	packer validate $(MACOS_DIR)
	scripts/ci/bash32-check.sh

# The gate is lint + test, what ci.yml runs on macOS. A cloud session (AGENT_TYPE
# set) can't run those (plutil, the macOS template) or cloud-ci's image builds (no
# Docker), so there it's the cloud half of cloud-build.yml: cloud-lint and
# cloud-test, with MODE passed through (MODE=android adds the android template).
# It matches make doctor's profile for the same MODE, so a passing doctor means
# the gate can run.
ifneq ($(AGENT_TYPE),)
CI_GATE := cloud-lint cloud-test
else
CI_GATE := lint test
endif

ci: $(CI_GATE) ## Run the pre-push gate (what CI runs; in a cloud session cloud-lint cloud-test, MODE=android adds the android template)

pre-commit: ci ## Run the local gate before committing or pushing (alias of ci)

clean: ## Remove host logs (not VMs, images, or runner claims in build/runners)
	rm -rf $(LOG_DIR)

##@ Runners

runner-run: ## Run the orchestrator in the foreground; runner VMs outlive Ctrl-C (see runner-stop)
	$(HOST_SCRIPTS)/orchestrator-run.sh

runner-install: ## Keep the orchestrator running: a LaunchAgent (macOS, at login) or systemd user unit (Linux, at boot)
	$(HOST_SCRIPTS)/orchestrator-service.sh install

runner-uninstall: ## Stop the orchestrator and every runner VM (their sessions requeue)
	$(HOST_SCRIPTS)/orchestrator-service.sh uninstall

runner-stop: ## Stop and delete every runner VM; a running orchestrator boots new ones
	$(HOST_SCRIPTS)/orchestrator-service.sh stop-runners

runner-status: ## Orchestrator state and health, then each runner VM
	@$(HOST_SCRIPTS)/orchestrator-service.sh status

##@ Host runner (this Mac itself, no VM; for Apple Intelligence)

host-runner-run: ## Run a runner on this Mac in the foreground, from your shell's context for DIR (default: where make started)
	$(require_macos)
	scripts/host-runner-service.sh run "$(DIR)"

host-runner-install: ## Start the host runner as a LaunchAgent now and at login, from the context for DIR
	$(require_macos)
	scripts/host-runner-service.sh install "$(DIR)"

host-runner-uninstall: ## Stop the host runner and remove its LaunchAgent (its session requeues)
	$(require_macos)
	scripts/host-runner-service.sh uninstall

host-runner-status: ## Host runner state, context, health, and log tail
	$(require_macos)
	@scripts/host-runner-service.sh status

##@ VMs (manual, persistent; for debugging)

image-pull: ## Pull IMAGE_REF from the registry (run hosts)
	$(require_macos)
	tart pull $(IMAGE_REF)

image-prune: ## Shrink Tart's image cache (old base images) to TART_CACHE_GB (default 200)
	$(require_macos)
	tart prune --entries caches --space-budget $(TART_CACHE_GB)

vm-create: ## Clone IMAGE_REF into a VM and size it: VM=debug-1 [VM_CPU=4 VM_MEMORY_GB=12]
	$(require_macos)
	$(require_manual_vm)
	tart clone $(IMAGE_REF) $(VM)
	tart set $(VM) --cpu $(VM_CPU) --memory $$(( $(VM_MEMORY_GB) * 1024 ))

vm-start: ## Start a VM headless: VM=debug-1. Max two macOS VMs run at once
	$(require_macos)
	$(require_vm)
	@mkdir -p $(LOG_DIR)
	@nohup tart run --no-graphics $(VM) >"$(LOG_DIR)/$(VM).log" 2>&1 & \
	  printf 'started %s (log: %s/%s.log)\n' "$(VM)" "$(LOG_DIR)" "$(VM)"

vm-configure: ## Write runner config and secrets into a running VM and restart its runner: VM=debug-1
	$(require_macos)
	$(require_vm)
	scripts/vm-configure.sh $(VM)

vm-up: vm-start vm-configure ## Start a VM and configure its runner: VM=debug-1

vm-stop: ## Stop a VM: VM=debug-1
	$(require_macos)
	$(require_vm)
	tart stop $(VM)

vm-status: ## Runner health for VMs: VM=runner-1 or VM="runner-1 runner-2"
	$(require_macos)
	$(require_vm)
	@scripts/vm-status.sh $(VM)

vm-logs: ## Tail a running VM's runner stdout and stderr: VM=runner-1 [LOG_LINES=100]
	$(require_macos)
	$(require_vm)
	tart exec $(VM) tail -n $(LOG_LINES) /Users/$(GUEST_USER)/Library/Logs/agent-runner.out \
	  /Users/$(GUEST_USER)/Library/Logs/agent-runner.err

vm-versions: ## Report macOS, Xcode, simulator runtimes, simulators, and Claude Code in a VM: VM=runner-1
	$(require_macos)
	$(require_vm)
	@tart exec $(VM) sw_vers -productVersion | sed 's/^/  macOS   /'
	@tart exec $(VM) xcodebuild -version | head -n 1 | sed 's/^/  /'
	@tart exec $(VM) /bin/zsh -lc 'claude --version' | sed 's/^/  claude  /'
	@tart exec $(VM) xcode-select -p | sed 's/^/  developer dir  /'
	@tart exec $(VM) /bin/zsh -lc 'xcrun simctl list runtimes available' | sed -n 's/^\([A-Za-z]*OS [^ ]*\).*/  runtime  \1/p'
	@tart exec $(VM) /bin/zsh -lc 'xcrun simctl list devices available | grep -c iPhone || true' | sed 's/^/  iPhone simulators  /'
	@tart exec $(VM) /bin/zsh -lc 'xcrun simctl list devices available | grep -c "Apple Watch" || true' | sed 's/^/  Apple Watch simulators  /'

vm-list: ## List local VMs and images
	$(require_macos)
	tart list

vm-delete: ## Stop and delete a VM (the image is kept): VM=debug-1
	$(require_macos)
	$(require_vm)
	-tart stop $(VM)
	tart delete $(VM)

secret-set: ## Store a runner secret (prompts, or pipe it in): NAME=claude-environment-secret [VM=debug-1]. Keychain (macOS) or ~/.config/agent-images (Linux)
	@if [[ " $(SECRET_NAMES) " != *" $(NAME) "* ]]; then \
	  printf 'NAME must be one of: %s\n' "$(SECRET_NAMES)" >&2; exit 1; fi
	@$(HOST_SCRIPTS)/secret-set.sh "$(NAME)" "$(or $(VM),default)"

##@ Cloud (GCP runners; specs/gcp.md. Deploys run only from main, in GitHub Actions)

cloud-build: ## Build a cloud image locally as agent-<TYPE>:local, a runner type from its lock with its versions report in out/versions/<TYPE>: TYPE=linux|orchestrator|all [COMMIT=<sha>]
	@for target in $(if $(filter all,$(TYPE)),$(CLOUD_TARGETS),$(TYPE)); do \
	  CLAUDE_VERSION=$(CLAUDE_VERSION) scripts/cloud/bake.sh "$$target" --load || exit 1; \
	done

# Stand-ins for the job's mounts: anonymous volumes for scratch (a disk) and
# outputs (writable), which --rm removes, and an empty read-only tmpfs for
# datasets (Docker refuses a read-only anonymous volume). SMOKE=pr (the default, what the
# pull request check runs) skips the smoke tests that need what a plain host
# lacks, a GPU; SMOKE= runs them all, as the deploy does.
SMOKE ?= pr
cloud-smoke: ## Check a built image's toolset record, then run its binary checks and smoke tests against stand-in volumes: TYPE=linux [SMOKE=pr]
	scripts/cloud/record-check.sh $(TYPE) agent-$(TYPE):local
	docker run --rm -v /scratch -v /mnt/outputs --tmpfs /mnt/datasets:ro \
	  agent-$(TYPE):local smoke $(SMOKE)

# cloud-lint's MODE=android steps: the android Compute Engine template's Packer
# checks. Behind MODE so a session that doesn't touch the template doesn't need
# Packer, which the linux image doesn't ship: make doctor's session profile leaves
# it out, and MODE=android (session-android) adds it.
define CLOUD_LINT_ANDROID
packer init $(ANDROID_GCE_DIR) >/dev/null
packer fmt -check -recursive $(ANDROID_GCE_DIR)
packer validate -var project_id=check -var zone=check -var network=check -var subnetwork=check -var image_name=agent-android-check -var image_family=agent-android-check -var commit=check $(ANDROID_GCE_DIR)
endef

cloud-lint: ## Lint the cloud scripts, workflows and settings; MODE=android adds the android Packer template (no writes; needs Go, and Packer for android)
	@case "$(MODE)" in run|android) ;; *) printf 'MODE must be run or android for cloud-lint\n' >&2; exit 1;; esac
	shellcheck -x $(CLOUD_SCRIPTS)
	shfmt -d $(CLOUD_SCRIPTS)
	go run github.com/rhysd/actionlint/cmd/actionlint@$(ACTIONLINT_VERSION) $(CLOUD_WORKFLOWS)
	@jq empty images/cloud/runner/claude/settings.json && printf '%s: OK\n' images/cloud/runner/claude/settings.json
	$(if $(filter android,$(MODE)),$(CLOUD_LINT_ANDROID))

cloud-test: ## Run the cloud unit tests (Linux: they use /proc and GNU tools)
	@[ "$(HOST_OS)" = "Linux" ] || { printf 'make cloud-test needs Linux (/proc, GNU date); CI runs it\n' >&2; exit 1; }
	python3 -m unittest discover -s tests/unit

# cloud-ci is the whole pull request check, so its cloud-lint always takes in
# the android template.
cloud-ci: override MODE := android
cloud-ci: cloud-lint cloud-test ## Lint, unit tests and a build of every cloud image, no push (the pull request check)
	@for target in $(CLOUD_TARGETS); do \
	  CLAUDE_VERSION=$(CLAUDE_VERSION) scripts/cloud/bake.sh "$$target" || exit 1; \
	done

# The lock's diff, or the whole candidate when the type has no lock yet. The
# watch (m5) writes locks through pull requests, and cloud-build resolves a new
# type's first one (scripts/cloud/new-lock.sh). WRITE=1 is for a local
# `make cloud-build` against a candidate lock (bake-args overrides a release pin
# with the lock's value, so trying a pin change takes the lock rewritten). That
# lock is never committed: the watch and cloud-build write the ones in git.
cloud-lock: ## Resolve a runner type's lock from upstream now and show what moved (Linux, Docker, Homebrew): TYPE=linux [WRITE=1 writes it for a local cloud-build, never to commit]
	@set -o pipefail; lock="$$(scripts/cloud/lock.sh path $(TYPE))" || exit 1; new="$$(mktemp)"; \
	scripts/cloud/lock.sh resolve $(TYPE) >"$$new" || { rm -f "$$new"; exit 1; }; \
	if [ -f "$$lock" ]; then scripts/cloud/lock.sh diff "$$lock" "$$new"; else cat "$$new"; fi; \
	if [ -n "$(WRITE)" ]; then scripts/cloud/lock.sh write $(TYPE) <"$$new" || { rm -f "$$new"; exit 1; }; \
	  printf 'wrote %s\n' "$$lock"; fi; \
	rm -f "$$new"

cloud-targets: ## Print every Cloud Run type and the orchestrator, one a line: what TYPE=all and cloud-ci build
	@printf '%s\n' $(CLOUD_TARGETS)

cloud-status: ## Read-only: each job's image, commit and last run, and the orchestrator's image (your gcloud login)
	@scripts/cloud/deploy.sh status

##@ GitHub

gh-runs-list: ## List this repo's in-flight Actions runs (status != completed)
	@out=$$(gh run list --limit $(GH_LIMIT) \
	  --json status,workflowName,headBranch,event,url \
	  --jq '.[] | select(.status != "completed") | "  \(.status)\t\(.workflowName)\t\(.headBranch)\t\(.event)\t\(.url)"' 2>&1) \
	  || { printf '  \033[33m⚠\033[0m gh run list failed (auth? run `gh auth login`)\n'; exit 0; }; \
	if [ -z "$$out" ]; then printf '  \033[2mno active runs\033[0m\n'; \
	else printf '%s\n' "$$out" | column -t -s "$$(printf '\t')"; fi

gh-runs-watch: ## Watch this repo's in-flight Actions runs until each completes
	@ids=$$(gh run list --limit $(GH_LIMIT) --json status,databaseId \
	  --jq '.[] | select(.status != "completed") | .databaseId' 2>/dev/null); \
	if [ -z "$$ids" ]; then printf '  \033[2mno active runs\033[0m\n'; exit 0; fi; \
	for id in $$ids; do \
	  gh run watch "$$id" --compact || printf '  \033[33m⚠\033[0m watch failed for run %s\n' "$$id"; \
	done

gh-runs-status: ## Show pass/fail of the last completed run per workflow
	@out=$$(gh run list --limit $(GH_LIMIT) \
	  --json conclusion,workflowName,headBranch,url,status,updatedAt \
	  --jq '[.[] | select(.status == "completed")] | group_by(.workflowName) | map(sort_by(.updatedAt) | last) | sort_by(.updatedAt) | .[] | (now - (.updatedAt | fromdateiso8601)) as $$age | "\(.conclusion)\t\(.workflowName)\t\(.headBranch)\t\(.url)\t\($$age | floor)"' \
	  2>&1) \
	  || { printf '  \033[33m⚠\033[0m gh run list failed (auth? run `gh auth login`)\n'; exit 0; }; \
	if [ -z "$$out" ]; then printf '  \033[2mno completed runs\033[0m\n'; exit 0; fi; \
	esc=$$(printf '\033'); \
	printf '%s\n' "$$out" | while IFS=$$'\t' read -r conclusion name branch url age_secs; do \
	  if [ "$$conclusion" = "success" ]; then mark="ok"; \
	  elif [ "$$conclusion" = "skipped" ] || [ "$$conclusion" = "neutral" ]; then mark="skip"; \
	  else mark="fail"; fi; \
	  if [ "$$age_secs" -lt 60 ]; then age="$${age_secs}s"; \
	  elif [ "$$age_secs" -lt 3600 ]; then age="$$((age_secs / 60))m"; \
	  elif [ "$$age_secs" -lt 86400 ]; then age="$$((age_secs / 3600))h"; \
	  else age="$$((age_secs / 86400))d"; fi; \
	  printf '%s\t%s\t%s\t%s\t%s\n' "$$mark" "$$name" "$$branch" "$$age" "$$url"; \
	done | column -t -s "$$(printf '\t')" \
	| sed -e "s/^ok  /$${esc}[32m✓$${esc}[0m   /" \
	      -e "s/^skip/$${esc}[2m-$${esc}[0m   /" \
	      -e "s/^fail/$${esc}[31m✗$${esc}[0m   /" \
	      -e 's/^/  /'

##@ Release

bump: ## Bump version.txt (LEVEL=patch|minor|major); prints the new version
	@awk -F. -v level=$(LEVEL) '{ \
	  if (level == "major") { $$1++; $$2 = 0; $$3 = 0 } \
	  else if (level == "minor") { $$2++; $$3 = 0 } \
	  else if (level == "patch") { $$3++ } \
	  else { print "LEVEL must be patch, minor, or major" > "/dev/stderr"; exit 1 } \
	  printf "%d.%d.%d\n", $$1, $$2, $$3 }' version.txt > version.txt.tmp \
	  && mv version.txt.tmp version.txt && cat version.txt \
	  || { rm -f version.txt.tmp; exit 1; }

##@ Danger

publish: ## [danger] Push the image to REGISTRY tagged from version.txt
	$(require_macos)
	@[ -n "$(REGISTRY)" ] || { printf 'REGISTRY is not set (see .env.example)\n' >&2; exit 1; }
	$(call confirm,CONFIRM_PUBLISH,this pushes $(IMAGE_NAME) to $(REGISTRY))
	tart push $(IMAGE_NAME) $(REGISTRY)/$(IMAGE_NAME):v$(VERSION)
