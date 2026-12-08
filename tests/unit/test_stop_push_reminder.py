"""images/shared/claude/hooks/stop-push-reminder.sh: when it blocks, and its opt-out."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO, base_env, git_env, write_executable

HOOK = REPO / "images/shared/claude/hooks/stop-push-reminder.sh"


class StopPushReminderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.remote = self.tmp / "remote.git"
        self.work = self.tmp / "work"
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.git(self.tmp, "init", "-q", "-b", "main", str(self.work))
        self.git(self.work, "config", "user.email", "agent@example.com")
        self.git(self.work, "config", "user.name", "Agent")
        self.git(self.work, "remote", "add", "origin", str(self.remote))
        (self.work / "a.txt").write_text("a\n")
        self.git(self.work, "add", "a.txt")
        self.git(self.work, "commit", "-q", "-m", "first")
        self.git(self.work, "push", "-q", "-u", "origin", "main")

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=True)

    def git(self, cwd, *args):
        subprocess.run(["git", "-C", str(cwd), *args], check=True, env=git_env(), capture_output=True)

    def run_hook(self, payload=None, **env):
        result = subprocess.run(
            ["bash", str(HOOK)],
            input=json.dumps(payload or {}),
            env=base_env(self.tmp, self.tmp / "no-bin", CLAUDE_PROJECT_DIR=str(self.work), **env),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def commit_locally(self):
        (self.work / "b.txt").write_text("b\n")
        self.git(self.work, "add", "b.txt")
        self.git(self.work, "commit", "-q", "-m", "second")

    def test_a_clean_pushed_tree_passes(self):
        self.assertIsNone(self.run_hook())

    def test_a_dirty_tree_blocks_with_a_fact_and_a_default(self):
        (self.work / "a.txt").write_text("changed\n")
        reason = self.run_hook()["reason"]
        self.assertIn("uncommitted changes", reason)
        self.assertIn("this disk is deleted when the session ends", reason)
        self.assertIn("unless the user asked you not to", reason)

    def test_an_untracked_file_blocks(self):
        (self.work / "new.txt").write_text("new\n")
        self.assertEqual(self.run_hook()["decision"], "block")

    def test_an_unpushed_commit_blocks_and_names_the_branch(self):
        self.commit_locally()
        reason = self.run_hook()["reason"]
        self.assertIn("1 unpushed commit(s) on main", reason)
        self.assertIn("this disk is deleted when the session ends", reason)

    def test_a_detached_head_blocks(self):
        self.commit_locally()
        self.git(self.work, "checkout", "-q", "--detach")
        reason = self.run_hook()["reason"]
        self.assertIn("on a detached HEAD", reason)
        self.assertIn("Create a branch and push it unless the user asked you not to", reason)

    def test_stop_hook_active_passes_on_a_dirty_tree(self):
        (self.work / "a.txt").write_text("changed\n")
        self.assertIsNone(self.run_hook({"stop_hook_active": True}))

    def test_changes_under_dot_claude_alone_pass(self):
        (self.work / ".claude").mkdir()
        (self.work / ".claude" / "settings.local.json").write_text("{}\n")
        self.assertIsNone(self.run_hook())

    def test_the_opt_out_passes_on_a_dirty_tree(self):
        (self.work / "a.txt").write_text("changed\n")
        self.assertIsNone(self.run_hook(AGENT_STOP_PUSH_REMINDER="off"))

    def test_the_opt_out_runs_before_any_git_call(self):
        calls = self.tmp / "git-calls"
        fake_bin = self.tmp / "fake-bin"
        write_executable(fake_bin / "git", f'echo "$@" >> "{calls}"\nexit 1\n')
        self.run_hook(AGENT_STOP_PUSH_REMINDER="off", PATH=f"{fake_bin}:{os.environ['PATH']}")
        self.assertFalse(calls.exists(), "the opt-out must exit before any git call")
        self.run_hook(PATH=f"{fake_bin}:{os.environ['PATH']}")
        self.assertTrue(calls.exists(), "without the opt-out the hook does call git")

    def test_any_other_opt_out_value_still_blocks(self):
        (self.work / "a.txt").write_text("changed\n")
        self.assertEqual(self.run_hook(AGENT_STOP_PUSH_REMINDER="on")["decision"], "block")


if __name__ == "__main__":
    unittest.main()
