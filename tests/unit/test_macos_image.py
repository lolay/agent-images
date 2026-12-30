"""The macOS image's Packer template (images/macos/build.pkr.hcl) and its Xcode
and simulator checks (scripts/ensure-xcode.sh, files/agent-ensure-simulator.sh).
Packer can't build the image off a Mac, so these read the template and run the
scripts against fake Xcode tools."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO, base_env, write_executable

TEMPLATE = REPO / "images/macos/build.pkr.hcl"
ENSURE_XCODE = REPO / "images/macos/scripts/ensure-xcode.sh"
ENSURE_SIMULATOR = REPO / "images/macos/files/agent-ensure-simulator.sh"

# macOS 27.3's automationmodetool: refuses root, can't change the setting outside
# the GUI session, and reports it with no argument. $REQUIRES is the setting.
AUTOMATIONMODETOOL = """
if [[ -n "${FAKE_ROOT:-}" ]]; then
	echo "automationmodetool must not be run as root or via sudo." >&2
	exit 1
fi
if (($#)); then
	echo "Authentication failed or was cancelled." >&2
	exit 1
fi
[[ -z "${TOOL_BROKEN:-}" ]] || { echo "tool broke" >&2; exit 1; }
echo "Automation Mode is disabled."
echo "This device $REQUIRES user authentication to enable Automation Mode."
"""

# xcodebuild as ensure-xcode.sh calls it, over a directory of runtimes: a
# download adds one, unless $DOWNLOAD says to fail or to add nothing.
XCODEBUILD = """
echo "$*" >>"$FAKE_CALLS"
case "$*" in
"-license accept" | -runFirstLaunch) ;;
"-downloadPlatform iOS" | "-downloadPlatform watchOS")
	[[ "${DOWNLOAD:-}" != fails ]] || { echo "Unable to connect to simulator." >&2; exit 70; }
	[[ "${DOWNLOAD:-}" == adds-nothing ]] || touch "$FAKE_RUNTIMES/$2"
	;;
*) echo "xcodebuild: unexpected: $*" >&2; exit 64 ;;
esac
"""

# xcrun over the same directory, for the SDK lookups and the runtime list. An SDK
# named in $NO_SDK is missing.
XCRUN = """
case "$*" in
"simctl list runtimes available")
	echo "== Runtimes =="
	for runtime in "$FAKE_RUNTIMES"/*; do
		[[ ! -e "$runtime" ]] || echo "${runtime##*/} 27.3 (27.3 - 24C64) - com.apple.CoreSimulator.SimRuntime.${runtime##*/}-27-3"
	done
	;;
"--sdk iphoneos --show-sdk-path" | "--sdk iphonesimulator --show-sdk-path" | \
	"--sdk watchos --show-sdk-path" | "--sdk watchsimulator --show-sdk-path")
	[[ "$2" != "${NO_SDK:-}" ]] || { echo "xcodebuild: error: SDK \\"$2\\" cannot be located." >&2; exit 1; }
	echo "/SDKs/$2.sdk"
	;;
*) echo "xcrun: unexpected: $*" >&2; exit 64 ;;
esac
"""


def fake(*allowed: str) -> str:
    """A command that accepts only these argument lists, and prints for `case`s
    given as "args => output"."""
    cases = []
    for entry in allowed:
        args, _, output = entry.partition(" => ")
        cases.append(f"'{args}') echo '{output}' ;;")
    return 'case "$*" in\n' + "\n".join(cases) + '\n*) echo "$0: unexpected: $*" >&2; exit 64 ;;\nesac\n'


def provisioners(template: str) -> list:
    """Each provisioner block's text, in order."""
    starts = [match.start() for match in re.finditer(r'^\s*provisioner\s+"', template, re.M)]
    return [template[start:end] for start, end in zip(starts, starts[1:] + [len(template)])]


class MacosTemplateTests(unittest.TestCase):
    def test_the_last_provisioner_turns_remote_login_off(self):
        # Runner VMs are reached with tart exec; SSH (admin/admin) is the build's
        # alone (r1.f23). It must be the last step, so nothing after it needs SSH
        # beyond the plugin's shutdown, which the running sshd still serves.
        last = provisioners(TEMPLATE.read_text())[-1]
        self.assertIn('"sudo launchctl disable system/com.openssh.sshd"', last)
        # The check has to be able to fail: print-disabled exits 0 either way, so
        # the build fails only through grep -q matching sshd's disabled state.
        self.assertRegex(
            last,
            r"print-disabled system \| grep -Eq '\\\"com\.openssh\.sshd\\\" => \(disabled\|true\)'\",",
            "the build fails if the disable didn't take",
        )
        self.assertNotRegex(last, r"\|\|\s*true", "nothing swallows the check's failure")
        # Turning sshd off now (systemsetup, bootout, unload) would cut the
        # plugin's SSH shutdown and leave the build waiting.
        self.assertNotRegex(last, r"setremotelogin|bootout|unload|kill")


class EnsureXcodeTests(unittest.TestCase):
    """ensure-xcode.sh up to "verifying as", where it moves to login shells: an
    empty ZDOTDIR whose .zshenv exits stops it there, off a Mac or on one."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.runtimes = self.tmp / "runtimes"
        self.runtimes.mkdir()
        self.calls = self.tmp / "calls"
        for platform in ("iOS", "watchOS"):
            (self.runtimes / platform).touch()
        # The real one, where setup-user.sh installs it: it has the platform list.
        shutil.copy(ENSURE_SIMULATOR, self.bin / "agent-ensure-simulator")
        for name, body in {
            "sudo": 'FAKE_ROOT=1 exec "$@"\n',
            "xcode-select": fake("-p => /Applications/Xcode_27.3.app/Contents/Developer"),
            "xcodebuild": XCODEBUILD,
            "xcrun": XCRUN,
            "DevToolsSecurity": fake("-enable"),
            "dseditgroup": fake("-o edit -a admin -t user _developer"),
            "automationmodetool": AUTOMATIONMODETOOL,
        }.items():
            write_executable(self.bin / name, body)
        (self.tmp / ".zshenv").write_text("exit 1\n")

    def ensure_xcode(self, REQUIRES="DOES NOT REQUIRE", **extra):
        env = base_env(self.tmp, self.bin, GUEST_USER="admin", ZDOTDIR=str(self.tmp),
                       FAKE_RUNTIMES=str(self.runtimes), FAKE_CALLS=str(self.calls),
                       REQUIRES=REQUIRES, **extra)
        return subprocess.run(["bash", str(ENSURE_XCODE)], env=env, capture_output=True, text=True, timeout=30)

    def test_automation_mode_set_by_the_base_image_passes(self):
        result = self.ensure_xcode(REQUIRES="DOES NOT REQUIRE")
        self.assertIn("==> ensure-xcode: verifying as admin", result.stdout, result.stderr)

    def test_a_base_image_that_needs_authentication_fails_and_says_so(self):
        result = self.ensure_xcode(REQUIRES="requires")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("verifying as", result.stdout)
        self.assertIn("This device requires user authentication", result.stderr)

    def test_a_failing_automationmodetool_shows_its_output(self):
        # A captured command that fails under set -e hides why the build stopped.
        result = self.ensure_xcode(REQUIRES="DOES NOT REQUIRE", TOOL_BROKEN="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("verifying as", result.stdout)
        self.assertIn("tool broke", result.stderr)

    def test_a_command_that_fails_without_a_word_is_named(self):
        write_executable(self.bin / "DevToolsSecurity", "exit 3\n")
        result = self.ensure_xcode()
        self.assertEqual(result.returncode, 3)
        self.assertRegex(result.stderr, r"ensure-xcode: exit 3: sudo DevToolsSecurity -enable")

    def test_a_failure_inside_a_function_is_named(self):
        # The login shell this class stops at is a command inside login_shell.
        result = self.ensure_xcode()
        self.assertRegex(
            result.stderr,
            r'ensure-xcode: exit \d+: /bin/zsh -lc "\$1" \(in login_shell xcodebuild -version\)',
        )

    def downloads(self):
        return [call for call in self.calls.read_text().splitlines() if call.startswith("-downloadPlatform")]

    def assert_fails_saying(self, result, reason):
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("verifying as", result.stdout)
        self.assertIn(reason, result.stderr)

    def test_runtimes_the_base_image_has_are_not_downloaded(self):
        result = self.ensure_xcode()
        self.assertIn("verifying as admin", result.stdout, result.stderr)
        self.assertEqual(self.downloads(), [])

    def test_only_a_missing_runtime_is_downloaded(self):
        for platform in ("iOS", "watchOS"):
            with self.subTest(platform):
                self.calls.unlink(missing_ok=True)
                (self.runtimes / platform).unlink()
                result = self.ensure_xcode()
                self.assertIn("verifying as admin", result.stdout, result.stderr)
                self.assertEqual(self.downloads(), [f"-downloadPlatform {platform}"])

    def test_a_failed_download_fails_the_build_and_says_so(self):
        (self.runtimes / "watchOS").unlink()
        result = self.ensure_xcode(DOWNLOAD="fails")
        self.assert_fails_saying(result, "couldn't download the watchOS simulator runtime")

    def test_a_download_that_adds_no_runtime_fails_the_build_and_says_so(self):
        (self.runtimes / "watchOS").unlink()
        result = self.ensure_xcode(DOWNLOAD="adds-nothing")
        self.assert_fails_saying(result, "no available watchOS simulator runtime, even after downloading it")

    def test_a_missing_sdk_fails_the_build_and_says_so(self):
        for sdk in ("iphoneos", "iphonesimulator", "watchos", "watchsimulator"):
            with self.subTest(sdk):
                self.assert_fails_saying(self.ensure_xcode(NO_SDK=sdk), f"this Xcode has no {sdk} SDK")


# simctl as agent-ensure-simulator calls it. $FAKE_DEVICES holds the device list,
# which a create adds to; $FAKE_JSON is `simctl list -j`. Like the real one,
# create refuses a device type or runtime it doesn't have.
SIMCTL = r"""
echo "$*" >>"$FAKE_CALLS"
case "$*" in
"simctl list devices available") cat "$FAKE_DEVICES" ;;
"simctl list -j") cat "$FAKE_JSON" ;;
"simctl create "*)
	(($# == 5)) || exit 64
	jq -e --arg type "$4" --arg runtime "$5" '
		.runtimes[] | select(.identifier == $runtime and .isAvailable)
		| .supportedDeviceTypes[] | select(.identifier == $type)' "$FAKE_JSON" >/dev/null ||
		{ echo "Invalid device type or runtime: $4 $5" >&2; exit 1; }
	echo "    $3 (UDID) (Shutdown)" >>"$FAKE_DEVICES"
	;;
*) echo "xcrun: unexpected: $*" >&2; exit 64 ;;
esac
"""


class EnsureSimulatorTests(unittest.TestCase):
    """agent-ensure-simulator: an iPhone and an Apple Watch, creating only what's
    missing, on the newest runtime and the newest model that runs on it."""

    IPHONE = "    iPhone 18 Pro (UDID) (Shutdown)\n"
    WATCH = "    Apple Watch Series 12 (46mm) (UDID) (Shutdown)\n"
    CREATE_IPHONE = "simctl create iPhone type.iPhone-18 runtime.iOS-27-10"
    CREATE_WATCH = "simctl create Apple Watch type.Watch-12 runtime.watchOS-27-10"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.devices = self.tmp / "devices"
        self.calls = self.tmp / "calls"
        write_executable(self.tmp / "bin/xcrun", SIMCTL)

    def simctl_json(self, *platforms):
        models = {
            "iOS": [("iPad-9", "iPad", 9), ("iPhone-18", "iPhone", 5), ("iPhone-11", "iPhone", 1)],
            "watchOS": [("Watch-12", "Apple Watch", 5), ("Watch-6", "Apple Watch", 1)],
        }
        return json.dumps({
            "devicetypes": [{"identifier": f"type.{name}", "minRuntimeVersion": first}
                            for family in models.values() for name, _, first in family],
            # 27.10 is newer than 27.9, and 28.0 isn't available.
            "runtimes": [{"identifier": f"runtime.{platform}-{version.replace('.', '-')}",
                          "platform": platform, "version": version, "isAvailable": version != "28.0",
                          "supportedDeviceTypes": [{"identifier": f"type.{name}", "productFamily": family}
                                                   for name, family, _ in models[platform]]}
                         for platform in platforms for version in ("27.10", "27.9", "28.0")],
        })

    def ensure_simulator(self, devices, *args, platforms=("iOS", "watchOS")):
        self.devices.write_text("== Devices ==\n" + devices)
        self.calls.write_text("")
        (self.tmp / "json").write_text(self.simctl_json(*platforms))
        env = base_env(self.tmp, self.tmp / "bin", FAKE_DEVICES=str(self.devices),
                       FAKE_JSON=str(self.tmp / "json"), FAKE_CALLS=str(self.calls))
        return subprocess.run(["bash", str(ENSURE_SIMULATOR), *args], env=env,
                              capture_output=True, text=True, timeout=30)

    def creates(self):
        return [call for call in self.calls.read_text().splitlines() if call.startswith("simctl create")]

    def test_nothing_missing_is_one_simctl_call(self):
        # It runs at every runner start, so the usual case stays quick.
        result = self.ensure_simulator(self.IPHONE + self.WATCH)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text(), "simctl list devices available\n")

    def test_only_what_is_missing_is_created(self):
        for devices, expected in (
            (self.IPHONE, [self.CREATE_WATCH]),
            (self.WATCH, [self.CREATE_IPHONE]),
            ("", [self.CREATE_IPHONE, self.CREATE_WATCH]),
        ):
            with self.subTest(expected):
                result = self.ensure_simulator(devices)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.creates(), expected)

    def test_a_second_run_creates_nothing(self):
        self.ensure_simulator("")
        result = self.ensure_simulator(self.devices.read_text())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.creates(), [])

    def test_a_missing_runtime_fails_but_the_other_simulator_is_created(self):
        for platforms, missing, expected in (
            (("watchOS",), "iOS", [self.CREATE_WATCH]),
            (("iOS",), "watchOS", [self.CREATE_IPHONE]),
        ):
            with self.subTest(missing):
                result = self.ensure_simulator("", platforms=platforms)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"no available {missing} runtime", result.stderr)
                self.assertEqual(self.creates(), expected)

    def test_an_unknown_argument_is_refused(self):
        result = self.ensure_simulator("", "--platform")
        self.assertEqual(result.returncode, 64)
        self.assertEqual(self.calls.read_text(), "")


# tart as make build calls it, over a directory of VMs (each file holds its
# state). Like the real one, clone refuses a name that's taken, and get, delete
# and rename refuse one that isn't there.
TART = r"""
echo "$*" >>"$FAKE_CALLS"
vm() { [[ -f "$FAKE_VMS/$1" ]] || { echo "the specified VM \"$1\" does not exist" >&2; exit 2; }; }
case "$1 $#" in
"pull 2") ;;
"clone 3")
	[[ ! -e "$FAKE_VMS/$3" ]] || { echo "VM \"$3\" already exists, use --overwrite to replace it" >&2; exit 64; }
	echo stopped >"$FAKE_VMS/$3"
	;;
"get 2") vm "$2" ;;
"get 4")
	[[ "$3 $4" == "--format json" ]] || exit 64
	vm "$2"
	printf '{\n  "State" : "%s"\n}\n' "$(<"$FAKE_VMS/$2")"
	;;
"delete 2")
	vm "$2"
	mv "$FAKE_VMS/$2" "$FAKE_DELETED/$2"
	;;
"rename 3")
	vm "$2"
	mv "$FAKE_VMS/$2" "$FAKE_VMS/$3"
	;;
*)
	echo "unexpected: $*" >&2
	exit 64
	;;
esac
"""


class BuildTests(unittest.TestCase):
    """make build on a Mac, with fake tart and packer. The fake packer only
    clones: the Tart plugin does no more about a taken name, -force or not."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.vms = self.tmp / "vms"
        self.vms.mkdir()
        (self.tmp / "deleted").mkdir()
        self.calls = self.tmp / "calls"
        write_executable(self.tmp / "bin/tart", TART)
        write_executable(self.tmp / "bin/packer",
                         '[[ "$*" == "build -force images/macos" ]] || exit 64\n'
                         'tart clone "$PKR_VAR_base_image" "$PKR_VAR_vm_name"\n')

    def build(self):
        env = base_env(self.tmp, self.tmp / "bin", FAKE_VMS=str(self.vms),
                       FAKE_DELETED=str(self.tmp / "deleted"), FAKE_CALLS=str(self.calls))
        return subprocess.run(
            ["make", "--no-print-directory", "-f", str(REPO / "Makefile"), "build",
             "HOST_OS=Darwin", "MACOS_CODENAME=golden-gate"],
            cwd=self.tmp, env=env, capture_output=True, text=True, timeout=60)

    def test_a_first_build_deletes_nothing(self):
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([vm.name for vm in self.vms.iterdir()], ["agent-macos"])
        self.assertNotIn("delete", self.calls.read_text())

    def test_a_vm_an_unfinished_build_left_is_replaced(self):
        (self.vms / "agent-macos-next").write_text("stopped\n")
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([vm.name for vm in self.vms.iterdir()], ["agent-macos"])

    def test_a_running_staging_vm_is_left_alone(self):
        (self.vms / "agent-macos-next").write_text("running\n")
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("make vm-delete VM=agent-macos-next", result.stderr)
        self.assertEqual((self.vms / "agent-macos-next").read_text(), "running\n")
        self.assertNotIn("pull", self.calls.read_text(), "refused before anything started")


if __name__ == "__main__":
    unittest.main()
