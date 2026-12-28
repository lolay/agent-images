"""The Makefile exports its variables to every recipe, and make expands them to do
it. One that runs a cloud script must stay unexported, or every target runs it: on
a Mac, whose bash is 3.2, make init and make build then print the script's errors."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO, base_env, write_executable


class MakefileExportTests(unittest.TestCase):
    def test_a_local_target_runs_no_cloud_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            calls = home / "calls"
            # CLOUD_TARGETS pipes the script into jq, which nothing else in help uses.
            write_executable(home / "bin/jq", f'echo "$*" >>"{calls}"\ncat >/dev/null\n')
            env = base_env(home, home / "bin")
            result = subprocess.run(["make", "--no-print-directory", "help"], cwd=REPO, env=env,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertFalse(calls.exists(), "make help expanded CLOUD_TARGETS")


if __name__ == "__main__":
    unittest.main()
