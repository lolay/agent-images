"""The macOS image's Packer template (images/macos/build.pkr.hcl) and its Xcode
check (scripts/ensure-xcode.sh). Packer can't build the image off a Mac, so these
read the template and run the script against fake Xcode tools."""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO, base_env, write_executable

TEMPLATE = REPO / "images/macos/build.pkr.hcl"
ENSURE_XCODE = REPO / "images/macos/scripts/ensure-xcode.sh"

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
        for name, body in {
            "sudo": 'FAKE_ROOT=1 exec "$@"\n',
            "xcode-select": fake("-p => /Applications/Xcode_27.3.app/Contents/Developer"),
            "xcodebuild": fake("-license accept", "-runFirstLaunch"),
            "xcrun": fake("simctl list runtimes available => iOS 27.3 (27.3 - 24C64)"),
            "DevToolsSecurity": fake("-enable"),
            "dseditgroup": fake("-o edit -a admin -t user _developer"),
            "automationmodetool": AUTOMATIONMODETOOL,
        }.items():
            write_executable(self.bin / name, body)
        (self.tmp / ".zshenv").write_text("exit 1\n")

    def ensure_xcode(self, **extra):
        env = base_env(self.tmp, self.bin, GUEST_USER="admin", ZDOTDIR=str(self.tmp), **extra)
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
