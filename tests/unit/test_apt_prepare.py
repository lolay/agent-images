"""images/cloud/base/apt-prepare.sh: the build's apt bootstrap and the lock's
simulation of it, one sequence (r5.f13). The script runs for real beside the
real apt-build.conf and install-toolset.sh, with fakes for apt-get, dpkg-deb
and apt-pins.sh; the base Dockerfile and lock.sh are read as text (a build or a
resolve needs Docker and the archive).

The fakes are safe from install-toolset.sh's Homebrew-first PATH (AGENTS.md,
"Test fakes"): apt-prepare.sh only sources its helpers, which change no PATH,
so the fake apt-get and dpkg-deb stay first, and apt-pins.sh is run by path,
from beside it."""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO, base_env, write_executable

SCRIPT = REPO / "images/cloud/base/apt-prepare.sh"
DOCKERFILE = REPO / "images/cloud/base/Dockerfile"
LOCK_SH = REPO / "scripts/cloud/lock.sh"
SNAPSHOT = "20261101T000000Z"
PINS = "openssl=3.0.13-0ubuntu3.6@20260101T000000Z cmake=3.28.3-1build7@20250601T120000Z"
PACKAGES = ["sudo", "ca-certificates", "curl"]

# apt-get as apt-prepare.sh calls it, refusing what the real one would: an
# unknown operation or option, an install that would prompt (no -y). An update
# without the build's apt settings fails too: without them, a part of the
# archive that fails to download would pass. An update that reads an HTTPS
# source (the build's snapshot, a pin's) fails without CA certificates, as
# apt's does on the stock image: the bootstrap's (Acquire::https::CAInfo) or
# installed ones. A download writes the package's file to the working
# directory. A real install records each package in dpkg's status, with where
# it came from as its version: `snapshot` once the snapshot is set, else
# `today`. A simulation prints apt's answer and records the packages dpkg's
# status lists. Each call goes to $CALLS, as `apt-get <args>`: an update is
# `apt-get -q update`, the way install-toolset.sh's apt_update runs it.
FAKE_APT_GET = r'''
printf 'apt-get %s\n' "$*" >>"$CALLS"
op="" simulate=false yes=false status="$FAKE_ROOT/var/lib/dpkg/status" packages=()
conf="$FAKE_ROOT/etc/apt/apt.conf.d"
while (($# > 0)); do
	case "$1" in
	-q) ;;
	-y) yes=true ;;
	--no-install-recommends | --allow-downgrades) ;;
	--simulate) simulate=true ;;
	-o)
		[[ "${2:-}" == APT::Sandbox::User=root ]] || { echo "E: fake: option not expected: -o ${2:-}" >&2; exit 100; }
		shift
		;;
	-*) echo "E: Command line option '$1' is not understood" >&2; exit 100 ;;
	*) if [[ -z "$op" ]]; then op="$1"; else packages+=("$1"); fi ;;
	esac
	shift
done
[[ -f "$conf/40agent-build" ]] || { echo "E: fake: apt ran without apt-build.conf" >&2; exit 100; }
has_certificates() {
	local bundle=""
	[[ ! -f "$conf/45agent-bootstrap-ca" ]] ||
		bundle="$(sed -n 's/^Acquire::https::CAInfo "\(.*\)";$/\1/p' "$conf/45agent-bootstrap-ca")"
	[[ -n "$bundle" && -s "$bundle" ]] || grep -qx "Package: ca-certificates" "$status"
}
case "$op" in
update)
	((${#packages[@]} == 0)) || { echo "E: The update command takes no arguments" >&2; exit 100; }
	if [[ -f "$conf/50agent-snapshot" || -f "$FAKE_ROOT/etc/apt/sources.list.d/agent-pins.sources" ]] && ! has_certificates; then
		echo "W: No system certificates available. Try installing ca-certificates." >&2
		echo "E: Failed to fetch https://snapshot.ubuntu.com/ubuntu/x/dists/noble/InRelease  Certificate verification failed" >&2
		exit 100
	fi
	echo "Hit:1 http://archive.ubuntu.com/ubuntu noble InRelease"
	[[ -z "${FAKE_UPDATE_FAIL:-}" ]] || { echo "E: Failed to fetch https://snapshot.ubuntu.com/x  404  Not Found" >&2; exit 100; }
	# An index out of sync, as NVIDIA's CUDA repo served it: the updates whose
	# number (counting every update of the run) is in FAKE_SYNC_FAILS fail.
	n=$(($(cat "$CALLS.updates" 2>/dev/null || echo 0) + 1))
	echo "$n" >"$CALLS.updates"
	if [[ " ${FAKE_SYNC_FAILS:-} " == *" $n "* ]]; then
		echo "E: Failed to fetch https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2404/x86_64/Packages.gz  File has unexpected size (2088182 != 2089045). Mirror sync in progress?" >&2
		exit 100
	fi
	;;
download)
	((${#packages[@]} == 1)) || { echo "E: fake: one package to download" >&2; exit 100; }
	echo "fake deb" >"${packages[0]}_1.0_all.deb"
	;;
install)
	((${#packages[@]} > 0)) || { echo "E: fake: nothing to install" >&2; exit 100; }
	[[ -f "$status" ]] || { echo "E: Could not open file $status - open (2: No such file or directory)" >&2; exit 100; }
	if $simulate; then
		printf 'status %s\n' "$(sed -n 's/^Package: //p' "$status" | tr '\n' ' ')" >>"$CALLS"
		echo "NOTE: This is only a simulation!"
		for package in "${packages[@]}"; do
			printf 'Inst %s (1.0 Ubuntu:24.04/noble [amd64])\nConf %s (1.0 Ubuntu:24.04/noble [amd64])\n' "$package" "$package"
		done
	else
		$yes || { echo "Do you want to continue? [Y/n] Abort." >&2; exit 1; }
		origin=today
		[[ ! -f "$conf/50agent-snapshot" ]] || origin=snapshot
		for package in "${packages[@]}"; do
			printf 'Package: %s\nVersion: %s\nStatus: install ok installed\n\n' "$package" "$origin" >>"$status"
		done
		echo "Setting up ${packages[*]}"
	fi
	;;
*) echo "E: Invalid operation $op" >&2; exit 100 ;;
esac
'''

# dpkg-deb -x as apt-prepare.sh calls it: the package's files, its CA
# certificates, unpacked in the directory (none with FAKE_DEB_EMPTY). Anything
# else fails, as does a package that isn't there. Each call goes to $CALLS,
# the package by its file name.
FAKE_DPKG_DEB = r'''
printf 'dpkg-deb %s %s\n' "${1:-}" "${2##*/}" >>"$CALLS"
[[ "${1:-}" == -x ]] && (($# == 3)) || { echo "dpkg-deb: error: unknown option or arguments: $*" >&2; exit 2; }
[[ -f "$2" ]] || { echo "dpkg-deb: error: failed to read archive '$2': No such file or directory" >&2; exit 2; }
mkdir -p "$3/usr/share/ca-certificates/mozilla"
[[ -n "${FAKE_DEB_EMPTY:-}" ]] ||
	printf -- '-----BEGIN CERTIFICATE-----\nfake\n-----END CERTIFICATE-----\n' >"$3/usr/share/ca-certificates/mozilla/Fake_Root.crt"
'''

# apt-pins.sh's interface: install with well-formed pins, or remove; anything
# else fails, as the real one does. Pins add their snapshots as an HTTPS source,
# as the real one writes them. Each call goes to $CALLS, with the APT_SNAPSHOT
# it saw and whether the snapshot setting was there yet.
FAKE_APT_PINS = r'''
set -euo pipefail
conf="$FAKE_ROOT/etc/apt/apt.conf.d/50agent-snapshot"
snapshot="no snapshot"
[[ ! -f "$conf" ]] || snapshot="$(cat "$conf")"
printf 'apt-pins %s (APT_SNAPSHOT=%s; %s)\n' "$*" "${APT_SNAPSHOT:-}" "$snapshot" >>"$CALLS"
case "${1:-}" in
install)
	shift
	for pin in "$@"; do
		[[ "$pin" =~ ^[a-z0-9][a-z0-9.+-]*=[^=@[:space:]]+@[0-9]{8}T[0-9]{6}Z$ ]] ||
			{ echo "apt-pins: '$pin' isn't <name>=<version>@<snapshot>" >&2; exit 1; }
	done
	if (($# > 0)); then
		mkdir -p "$FAKE_ROOT/etc/apt/sources.list.d"
		echo "URIs: https://snapshot.ubuntu.com/ubuntu/x/" >"$FAKE_ROOT/etc/apt/sources.list.d/agent-pins.sources"
	fi
	;;
remove) (($# == 1)) || exit 1 ;;
*) echo "apt-pins: usage" >&2; exit 1 ;;
esac
'''


class AptPrepareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        # The script reads its helpers from beside itself, as in /tmp in the
        # build and the resolve's container.
        self.helpers = self.tmp / "helpers"
        self.helpers.mkdir()
        shutil.copy(SCRIPT, self.helpers / "apt-prepare.sh")
        shutil.copy(REPO / "images/cloud/base/apt-build.conf", self.helpers / "apt-build.conf")
        shutil.copy(REPO / "images/toolsets/install-toolset.sh", self.helpers / "install-toolset.sh")
        (self.helpers / "apt-pins.sh").write_text(FAKE_APT_PINS)
        self.root = self.tmp / "root"
        self.bin = self.tmp / "bin"
        write_executable(self.bin / "apt-get", FAKE_APT_GET)
        write_executable(self.bin / "dpkg-deb", FAKE_DPKG_DEB)
        # apt_update's own: the build runs as root on a stock image, which has no
        # sudo (the fake is the shell's "command not found"), and a sleep that
        # doesn't wait, refusing what the real one does.
        write_executable(self.bin / "id", '[[ "$*" == "-u" ]] || exit 1\necho 0\n')
        write_executable(self.bin / "sudo", 'echo "sudo: command not found" >&2\nexit 127\n')
        write_executable(self.bin / "sleep", '''(($# == 1)) && [[ "$1" =~ ^[0-9]+$ ]] || { echo "sleep: invalid time interval" >&2; exit 1; }
echo "sleep $1" >>"$CALLS"
''')
        self.calls = self.tmp / "calls"
        # The script's temporary files, kept apart to see that they go.
        self.tmpdir = self.tmp / "tmpdir"

    def run_prepare(self, *args, **env):
        # Each run in a fresh stock image: dpkg's status, and no apt settings.
        shutil.rmtree(self.root, ignore_errors=True)
        (self.root / "var/lib/dpkg").mkdir(parents=True)
        (self.root / "var/lib/dpkg/status").write_text("Package: bash\nStatus: install ok installed\n\n")
        self.calls.unlink(missing_ok=True)
        Path(f"{self.calls}.updates").unlink(missing_ok=True)
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        self.tmpdir.mkdir()
        return subprocess.run(
            ["bash", str(self.helpers / "apt-prepare.sh"), *args],
            env=base_env(self.tmp, self.bin, APT_PREPARE_ROOT=str(self.root), FAKE_ROOT=str(self.root),
                         CALLS=str(self.calls), TMPDIR=str(self.tmpdir), **env),
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
        )

    def call_log(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def build(self, **env):
        result = self.run_prepare(*PACKAGES, **{"APT_SNAPSHOT": SNAPSHOT, "APT_PINS": PINS, **env})
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def simulate(self, **env):
        result = self.run_prepare("--simulate", *PACKAGES, **{"APT_PINS": PINS, **env})
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    OPTIONS = "-y --no-install-recommends --allow-downgrades"
    BOOTSTRAP = ["apt-get download -o APT::Sandbox::User=root ca-certificates",
                 "dpkg-deb -x ca-certificates_1.0_all.deb"]

    def status(self):
        """Each install of a package and its version (the fake's: where it came
        from), in order: a package installed twice is listed twice."""
        text = (self.root / "var/lib/dpkg/status").read_text()
        return re.findall(r"^Package: (\S+)\nVersion: (\S+)$", text, re.M)

    def assert_bootstrap_gone(self):
        self.assertFalse((self.root / "etc/apt/apt.conf.d/45agent-bootstrap-ca").exists())
        self.assertEqual(list(self.tmpdir.iterdir()), [])

    def test_the_build_runs_the_sequence(self):
        self.build()
        self.assertEqual(self.call_log(), [
            "apt-get -q update",
            *self.BOOTSTRAP,
            f'apt-pins install {PINS} (APT_SNAPSHOT={SNAPSHOT}; APT::Snapshot "{SNAPSHOT}";)',
            "apt-get -q update",
            f"apt-get install {self.OPTIONS} sudo ca-certificates curl",
        ])
        conf = self.root / "etc/apt/apt.conf.d"
        self.assertEqual((conf / "40agent-build").read_text(), (REPO / "images/cloud/base/apt-build.conf").read_text())
        self.assertEqual((conf / "50agent-snapshot").read_text(), f'APT::Snapshot "{SNAPSHOT}";\n')
        self.assert_bootstrap_gone()

    def test_the_simulation_runs_the_builds_sequence_with_its_flags(self):
        # The lock is right only while it resolves what the build installs: the
        # same steps, and the same options on every install, the simulation's
        # included. What differs is only the snapshot (the resolve picks it) and
        # the simulation itself.
        self.build()
        build = self.call_log()
        result = self.simulate()
        simulated = [line for line in self.call_log() if not line.startswith("status ")]
        self.assertEqual(len(simulated), len(build), simulated)
        self.assertIn(" --simulate ", simulated[-1])
        normalized = [line.replace(" --simulate", "") for line in simulated]
        expected = [line.replace(f"APT_SNAPSHOT={SNAPSHOT}; APT::Snapshot \"{SNAPSHOT}\";",
                                 "APT_SNAPSHOT=; no snapshot") for line in build]
        self.assertEqual(normalized, expected)
        self.assertFalse((self.root / "etc/apt/apt.conf.d/50agent-snapshot").exists())
        self.assertTrue((self.root / "etc/apt/apt.conf.d/40agent-build").exists())
        # stdout is apt's answer alone, the earlier steps' output kept back.
        self.assertIn("Inst sudo (1.0 Ubuntu:24.04/noble [amd64])\n", result.stdout)
        self.assertNotIn("Hit:1", result.stdout)
        self.assertNotIn("Setting up", result.stdout)

    def test_nothing_comes_from_todays_archive(self):
        # The bootstrap installs nothing: ca-certificates from today's archive
        # pulled in openssl and libssl3t64 at today's version, and the
        # snapshot's libssl-dev, which needs its own libssl3t64 exactly, then
        # couldn't install. So the build's packages are all the snapshot's, and
        # the simulation's state is the stock image's, as the build's is.
        self.build()
        self.assertEqual(self.status(), [("sudo", "snapshot"), ("ca-certificates", "snapshot"), ("curl", "snapshot")])
        self.simulate()
        self.assertIn("status bash ", self.call_log())
        self.assertEqual(self.status(), [])

    def test_the_bootstrap_certificates_reach_the_snapshot_and_then_go(self):
        # The snapshot and the pins' snapshots are HTTPS: their update reads
        # the bootstrap's certificates (the fake's fails without them), and the
        # setting and the files go when the script ends, failed or not, so a
        # toolset layer reads the installed ca-certificates.
        for mode in ("build", "simulate"):
            with self.subTest(mode):
                getattr(self, mode)()
                self.assert_bootstrap_gone()
        result = self.run_prepare(*PACKAGES, APT_SNAPSHOT=SNAPSHOT, APT_PINS=PINS, FAKE_SYNC_FAILS="2 3 4 5")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Mirror sync in progress?", result.stderr)
        self.assert_bootstrap_gone()

    def test_a_package_with_no_certificates_fails_the_bootstrap(self):
        for mode in ("build", "simulate"):
            with self.subTest(mode):
                args = ("--simulate",) if mode == "simulate" else ()
                env = {} if mode == "simulate" else {"APT_SNAPSHOT": SNAPSHOT}
                result = self.run_prepare(*args, *PACKAGES, APT_PINS=PINS, FAKE_DEB_EMPTY="1", **env)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("no certificates in ca-certificates_1.0_all.deb", result.stderr)
                self.assertFalse([line for line in self.call_log() if line.startswith(("apt-get install", "apt-pins"))])
                self.assert_bootstrap_gone()

    def test_the_packages_must_include_ca_certificates(self):
        # The install is what keeps CA certificates once the bootstrap's go.
        # A pinned entry counts (apt_list gives name=version); a longer name doesn't.
        listing = self.tmp / "pinned.txt"
        listing.write_text("sudo\nca-certificates=20240203  # pinned: https://example.com/1\ncurl\n")
        self.assertEqual(self.run_prepare("--list", str(listing), APT_SNAPSHOT=SNAPSHOT).returncode, 0)
        for args in (["sudo", "curl"], ["--simulate", "sudo", "curl"], ["sudo", "ca-certificates-java"]):
            with self.subTest(args):
                env = {} if args[0] == "--simulate" else {"APT_SNAPSHOT": SNAPSHOT}
                result = self.run_prepare(*args, **env)
                self.assertEqual(result.returncode, 1)
                self.assertIn("no ca-certificates in the packages", result.stderr)
                self.assertEqual(self.call_log(), [])

    def test_no_pins_still_runs_every_step(self):
        # The bootstrap whether or not there are pins, in both modes.
        for mode in ("build", "simulate"):
            with self.subTest(mode):
                getattr(self, mode)(APT_PINS="")
                log = self.call_log()
                for line in self.BOOTSTRAP:
                    self.assertIn(line, log)
                self.assertTrue([line for line in log if line.startswith("apt-pins install (")], log)

    def test_the_build_needs_a_snapshot_and_the_simulation_refuses_one(self):
        result = self.run_prepare(*PACKAGES, APT_PINS=PINS)
        self.assertEqual(result.returncode, 1)
        self.assertIn("no APT_SNAPSHOT", result.stderr)
        self.assertEqual(self.call_log(), [])
        result = self.run_prepare("--simulate", *PACKAGES, APT_SNAPSHOT=SNAPSHOT)
        self.assertEqual(result.returncode, 1)
        self.assertIn("APT_SNAPSHOT is the build's", result.stderr)
        self.assertEqual(self.call_log(), [])

    def test_a_failed_step_fails_with_its_output(self):
        for mode in ("build", "simulate"):
            with self.subTest(mode):
                args = ("--simulate",) if mode == "simulate" else ()
                env = {} if mode == "simulate" else {"APT_SNAPSHOT": SNAPSHOT}
                result = self.run_prepare(*args, *PACKAGES, FAKE_UPDATE_FAIL="1", **env)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Inst ", result.stdout)
                self.assertIn("404  Not Found", result.stderr)
                self.assertEqual(self.call_log(), ["apt-get -q update"])

    def test_an_index_out_of_sync_is_ridden_out_in_both_modes(self):
        # Both updates go through apt_update (#142: the CUDA repo served two
        # versions of Packages.gz for an hour). Updates 1 and 2 fail, so the
        # first step waits twice; update 4 fails, so the second waits once. The
        # sequence goes on, and the simulation's stdout stays apt's answer alone.
        for mode in ("build", "simulate"):
            with self.subTest(mode):
                fails = {"FAKE_SYNC_FAILS": "1 2 4"}
                if mode == "build":
                    # Nothing on stderr after a recovery (the Android build fails on any).
                    self.assertEqual(self.build(**fails).stderr, "")
                else:
                    result = self.simulate(**fails)
                    self.assertNotIn("Mirror sync", result.stdout)
                    self.assertNotIn("apt_update", result.stdout)
                log = [line for line in self.call_log() if not line.startswith("status ")]
                update = "apt-get -q update"
                self.assertEqual(log[:5], [update, "sleep 15", update, "sleep 45", update])
                self.assertEqual(log[8:11], [update, "sleep 15", update])
                self.assertEqual(log.count(update), 5)
                self.assertEqual(log.count("sleep 15"), 2)
                self.assertEqual(log.count("sleep 45"), 1)
                self.assertTrue(log[-1].startswith(f"apt-get install {self.OPTIONS} "), log[-1])

    def test_an_index_that_never_syncs_fails_the_build_with_the_last_error(self):
        result = self.run_prepare(*PACKAGES, APT_SNAPSHOT=SNAPSHOT, FAKE_SYNC_FAILS="1 2 3 4 5 6")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Mirror sync in progress?", result.stderr)
        self.assertEqual(self.call_log().count("apt-get -q update"), 4)
        self.assertFalse([line for line in self.call_log() if line.startswith(("apt-get install", "apt-pins"))])

    def test_the_build_reads_a_list_as_every_toolset_does(self):
        listing = self.tmp / "packages.txt"
        listing.write_text("# the base's\nsudo   # for the user\n  ca-certificates\n\ncurl\n")
        result = self.run_prepare("--list", str(listing), APT_SNAPSHOT=SNAPSHOT, APT_PINS=PINS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.call_log()[-1], f"apt-get install {self.OPTIONS} sudo ca-certificates curl")
        listing.write_text("# nothing\n")
        result = self.run_prepare("--list", str(listing), APT_SNAPSHOT=SNAPSHOT)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"no packages in {listing}", result.stderr)
        self.assertEqual(self.call_log(), [])
        # A missing list is unreadable, not empty: apt_list returns awk's
        # failure out of the $(...) that runs it without errexit.
        result = self.run_prepare("--list", str(self.tmp / "nope"), APT_SNAPSHOT=SNAPSHOT)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"couldn't read {self.tmp / 'nope'}", result.stderr)
        self.assertEqual(self.call_log(), [])

    def test_usage(self):
        for args in ([], ["--simulate"], ["--nope", "sudo"], ["--list"], ["--list", "a", "b"]):
            with self.subTest(args):
                result = self.run_prepare(*args, APT_SNAPSHOT=SNAPSHOT)
                self.assertEqual(result.returncode, 1)
                self.assertIn("usage: apt-prepare.sh", result.stderr)
                self.assertEqual(self.call_log(), [])


def code_lines(path: Path):
    """A file's lines, comments left out (a Dockerfile's and a script's)."""
    return [line for line in path.read_text().splitlines() if not line.lstrip().startswith("#")]


class OneSequenceTests(unittest.TestCase):
    """The base Dockerfile and lock.sh's resolve both run apt-prepare.sh, with
    every file it reads beside it, and neither, nor any other type's Dockerfile
    or cloud script, restates its steps (r5.f13)."""

    def helpers(self):
        """What apt-prepare.sh reads from beside itself."""
        names = set(re.findall(r'"\$here/([^"]+)"', SCRIPT.read_text()))
        self.assertEqual(names, {"apt-build.conf", "apt-pins.sh", "install-toolset.sh"})
        return names | {"apt-prepare.sh"}

    def source_of(self, name):
        return f"images/toolsets/{name}" if name == "install-toolset.sh" else f"images/cloud/base/{name}"

    def test_the_base_runs_it_with_its_helpers(self):
        text = DOCKERFILE.read_text()
        for name in self.helpers():
            self.assertIn(f"--mount=type=bind,source={self.source_of(name)},target=/tmp/{name} ", text)
        # The list is read with install-toolset.sh's apt_list, as every toolset
        # layer's is (r3.f20), not a sed of its own.
        self.assertIn("\n\tbash /tmp/apt-prepare.sh --list /tmp/base-packages.txt \\\n", text)

    def test_the_resolve_runs_it_with_its_helpers(self):
        text = LOCK_SH.read_text()
        for name in self.helpers():
            self.assertIn(f'--mount "type=bind,source=$PWD/{self.source_of(name)},target=/tmp/{name},readonly"', text)
        self.assertIn('"$base" /tmp/apt-prepare.sh --simulate "${packages[@]}"', text)

    # A step of the sequence, written anywhere but apt-prepare.sh.
    STEPS = re.compile(r"\bapt-get\b.*\b(update|install|download)\b|apt-pins\.sh install|APT::Snapshot|APT_CONFIG=|"
                       r"CAInfo|apt\.conf\.d/4[05]agent-|apt\.conf\.d/50agent-snapshot")

    def test_nothing_else_restates_it(self):
        # Every runner type's Dockerfile and every cloud script. The
        # orchestrator isn't built from the base: no snapshot, no pins, its own
        # apt-get. The runner stage removes the settings the sequence leaves
        # (rm -f), which isn't restating them.
        files = [p for p in sorted((REPO / "images/cloud").glob("*/Dockerfile")) if p.parent.name != "orchestrator"]
        files += sorted((REPO / "scripts/cloud").glob("*.sh"))
        self.assertIn(DOCKERFILE, files)
        self.assertIn(LOCK_SH, files)
        restated = [
            f"{path.relative_to(REPO)}: {line.strip()}"
            for path in files
            for line in code_lines(path)
            if self.STEPS.search(line) and not line.strip().startswith("sudo rm -f /etc/apt/apt.conf.d/")
        ]
        self.assertEqual(restated, [])

    # The steps only the bootstrap takes: a toolset's own apt-get update and
    # install are its layer's, not a copy of the sequence.
    BOOTSTRAP_ONLY = re.compile(r"apt-pins\.sh install|APT::Snapshot|APT_CONFIG=|CAInfo|"
                                r"apt\.conf\.d/4[05]agent-|apt\.conf\.d/50agent-snapshot")

    def test_no_script_a_dockerfile_runs_restates_it(self):
        # Every script the images run (AGENTS.md "Tests that can fail"): the
        # toolsets, the shared files and each type's own, apt-prepare.sh and
        # the apt-pins.sh it calls aside.
        files = sorted(
            path
            for pattern in ("images/toolsets/**/*.sh", "images/shared/**/*.sh", "images/cloud/*/*.sh")
            for path in REPO.glob(pattern)
            if path not in (SCRIPT, SCRIPT.parent / "apt-pins.sh")
        )
        self.assertIn(REPO / "images/toolsets/install-toolset.sh", files)
        restated = [
            f"{path.relative_to(REPO)}: {line.strip()}"
            for path in files
            for line in code_lines(path)
            if self.BOOTSTRAP_ONLY.search(line)
        ]
        self.assertEqual(restated, [])


if __name__ == "__main__":
    unittest.main()
