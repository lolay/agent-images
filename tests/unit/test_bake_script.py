"""scripts/cloud/bake.sh: a runner type builds from its lock, with its versions
report; the orchestrator builds at CLAUDE_VERSION, or the bake file's newest.
docker is a fake that records
what bake was given and refuses anything but `buildx bake -f <file>`."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO, write_executable

SCRIPT = REPO / "scripts/cloud/bake.sh"
LOCK = (
    "# header\n"
    "apt cmake 3.28.3-1build7\n"
    "apt-snapshot - 20261101T000000Z\n"
    "base - mirror.gcr.io/library/ubuntu:24.04@sha256:aaa\n"
    "brew go 1.27.3\n"
    "claude - 2.1.319\n"
    "rust - 1.99.1\n"
)


class BakeScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.locks = self.tmp / "locks"
        (self.locks / "linux").mkdir(parents=True)
        (self.locks / "linux" / "versions.lock").write_text(LOCK)
        self.calls = self.tmp / "calls"
        write_executable(
            self.tmp / "bin" / "docker",
            'if [[ "$1 $2 $3 $4" != "buildx bake -f images/cloud/docker-bake.hcl" ]]; then\n'
            '  echo "docker: fake: unexpected call: $*" >&2; exit 125\n'
            "fi\n"
            "python3 -c 'import json, os, sys; print(json.dumps({\"argv\": sys.argv[1:], "
            "\"claude\": os.environ.get(\"CLAUDE_VERSION\"), \"commit\": os.environ.get(\"COMMIT\"), "
            "\"orchestrator_claude\": os.environ.get(\"ORCHESTRATOR_CLAUDE_VERSION\")}))' "
            '"${@:5}" >>"$FAKE_CALLS"\n',
        )

    def bake(self, *args, **env):
        settings = {
            **os.environ,
            "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}",
            "LOCK_DIR": str(self.locks),
            "FAKE_CALLS": str(self.calls),
            "COMMIT": "abc123",
        }
        settings.pop("CLAUDE_VERSION", None)
        settings.pop("ORCHESTRATOR_CLAUDE_VERSION", None)
        settings.update(env)
        return subprocess.run(
            ["bash", str(SCRIPT), *args], cwd=REPO, env=settings, capture_output=True, text=True, timeout=30
        )

    def call(self):
        lines = self.calls.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        return json.loads(lines[0])

    def test_a_runner_type_builds_from_its_lock_with_its_report(self):
        result = self.bake("linux", "--load")
        self.assertEqual(result.returncode, 0, result.stderr)
        call = self.call()
        self.assertEqual(call["argv"][-3:], ["--load", "linux", "versions-linux"])
        sets = [call["argv"][i + 1] for i, arg in enumerate(call["argv"]) if arg == "--set"]
        self.assertEqual(sorted(sets), [
            "*.args.APT_SNAPSHOT=20261101T000000Z",
            "*.args.BASE_IMAGE=mirror.gcr.io/library/ubuntu:24.04@sha256:aaa",
            "*.args.CLAUDE_VERSION=2.1.319",
            "*.args.RUST_TOOLCHAIN=1.99.1",
        ])
        self.assertEqual(call["commit"], "abc123")

    def test_the_lock_wins_over_a_claude_version_in_the_environment(self):
        self.bake("linux", CLAUDE_VERSION="latest")
        self.assertIn("*.args.CLAUDE_VERSION=2.1.319", self.call()["argv"])

    def test_a_type_without_a_lock_fails_before_building(self):
        result = self.bake("gis")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no lock for gis", result.stderr)
        self.assertFalse(self.calls.exists(), "built without a lock")

    def test_a_lock_that_fails_after_printing_builds_nothing(self):
        # The real trigger: bake-args prints the lines before an unknown kind, then dies.
        (self.locks / "linux" / "versions.lock").write_text(LOCK + "go - 1.27.0\n")
        lock = subprocess.run(
            ["bash", str(REPO / "scripts/cloud/lock.sh"), "bake-args", "linux"],
            cwd=REPO, env={**os.environ, "LOCK_DIR": str(self.locks)}, capture_output=True, text=True,
        )
        self.assertNotEqual(lock.returncode, 0)
        self.assertIn("*.args.CLAUDE_VERSION=2.1.319", lock.stdout, "the trigger printed nothing first")
        result = self.bake("linux")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown line kind 'go'", result.stderr)
        self.assertFalse(self.calls.exists(), "built with a partial set of lock arguments")

    def fake_lock_repo(self, lines, status):
        """A repo root with bake.sh and a lock.sh that prints `lines`, then exits `status`.
        Like the real one, it takes only `bake-args <type>`."""
        root = self.tmp / "fakerepo"
        (root / "scripts/cloud").mkdir(parents=True)
        shutil.copy(SCRIPT, root / "scripts/cloud/bake.sh")
        write_executable(
            root / "scripts/cloud/lock.sh",
            'if (($# != 2)) || [[ "$1" != bake-args ]]; then echo "lock: fake: usage: bake-args <type>" >&2; exit 2; fi\n'
            + "".join(f"printf '%s\\n' '{line}'\n" for line in lines)
            + f"exit {status}\n",
        )
        return root

    def bake_in(self, root, *args):
        env = {**os.environ, "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "FAKE_CALLS": str(self.calls),
               "COMMIT": "abc123"}
        return subprocess.run(["bash", "scripts/cloud/bake.sh", *args], cwd=root, env=env,
                              capture_output=True, text=True, timeout=30)

    def test_the_status_of_a_failing_lock_is_the_status_of_bake(self):
        root = self.fake_lock_repo(["*.args.BASE_IMAGE=x", "*.args.CLAUDE_VERSION=1"], 7)
        result = self.bake_in(root, "linux")
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertFalse(self.calls.exists(), "built after bake-args failed")

    def test_a_lock_that_prints_nothing_builds_nothing(self):
        root = self.fake_lock_repo([], 0)
        result = self.bake_in(root, "linux")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no build arguments", result.stderr)
        self.assertFalse(self.calls.exists(), "built with no lock arguments")

    def test_a_lock_that_succeeds_builds_with_every_line(self):
        root = self.fake_lock_repo(["*.args.BASE_IMAGE=x", "*.args.CLAUDE_VERSION=1"], 0)
        result = self.bake_in(root, "linux")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.call()["argv"]
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--set"],
                         ["*.args.BASE_IMAGE=x", "*.args.CLAUDE_VERSION=1"])

    def test_the_orchestrator_takes_claude_version(self):
        result = self.bake("orchestrator", "--load", CLAUDE_VERSION="2.1.300")
        self.assertEqual(result.returncode, 0, result.stderr)
        call = self.call()
        self.assertEqual(call["argv"], ["--load", "orchestrator"])
        self.assertEqual(call["orchestrator_claude"], "2.1.300")

    def test_the_orchestrator_otherwise_leaves_the_bake_files_default(self):
        # Unset or empty (make passes CLAUDE_VERSION= when it has none): bake.sh
        # sets nothing, so the bake file's ORCHESTRATOR_CLAUDE_VERSION, the
        # newest, is the one copy of it (r3.f22).
        for env in ({}, {"CLAUDE_VERSION": ""}):
            with self.subTest(env=env):
                self.calls.unlink(missing_ok=True)
                result = self.bake("orchestrator", **env)
                self.assertEqual(result.returncode, 0, result.stderr)
                call = self.call()
                self.assertIsNone(call["orchestrator_claude"])
                self.assertIn(call["claude"], (None, ""))

    def test_usage(self):
        self.assertEqual(self.bake().returncode, 2)



class CloudCacheTests(BakeScriptTests):
    """CLOUD_CACHE=read adds the deploy's cache lines as cache-from only; unset,
    a build has no cache. Inherits setUp and bake() (and so its tests, which
    run again with the cache off: the default must not change a build)."""

    def sets(self):
        argv = self.call()["argv"]
        return [argv[i + 1] for i, arg in enumerate(argv) if arg == "--set"]

    def expected(self, target):
        return subprocess.run(["bash", str(REPO / "scripts/cloud/cache-args.sh"), target, "read"], cwd=REPO,
                              capture_output=True, text=True, check=True).stdout.splitlines()

    def test_read_adds_the_helpers_cache_from_lines(self):
        result = self.bake("linux", "--load", CLOUD_CACHE="read")
        self.assertEqual(result.returncode, 0, result.stderr)
        sets = self.sets()
        self.assertTrue(set(self.expected("linux")) <= set(sets), sets)
        self.assertIn("*.args.CLAUDE_VERSION=2.1.319", sets, "the lock's arguments stay")
        self.assertEqual(self.call()["argv"][-3:], ["--load", "linux", "versions-linux"])
        self.assertFalse([s for s in sets if "cache-to" in s], "a pull request never writes the cache")

    def test_read_reaches_the_orchestrator_too(self):
        result = self.bake("orchestrator", CLOUD_CACHE="read")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.sets(), self.expected("orchestrator"))

    def test_unset_and_empty_add_no_cache(self):
        for env in ({}, {"CLOUD_CACHE": ""}):
            self.calls.unlink(missing_ok=True)
            with self.subTest(env):
                self.assertEqual(self.bake("linux", **env).returncode, 0)
                self.assertFalse([s for s in self.sets() if "cache" in s])
        self.calls.unlink(missing_ok=True)
        self.assertEqual(self.bake("orchestrator").returncode, 0)
        self.assertEqual(self.sets(), [])

    def test_any_other_mode_fails_before_building(self):
        for mode in ("readwrite", "write", "1"):
            with self.subTest(mode):
                result = self.bake("linux", CLOUD_CACHE=mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("CLOUD_CACHE", result.stderr)
                self.assertFalse(self.calls.exists(), "docker must not run")


class BuildsFromTheLockTests(unittest.TestCase):
    """Every build of a runner type reads its lock: the deploy (push and
    scheduled, one job) through lock.sh bake-args, the pull request check and
    make through bake.sh. A path back to `latest` would build what no lock
    records."""

    def section(self, text, start, end):
        return text[text.index(start):text.index(end)]

    def test_the_deploy_feeds_bake_from_the_lock(self):
        workflow = (REPO / ".github/workflows/cloud-deploy.yml").read_text()
        types = self.section(workflow, "\n  types:\n", "\n  vm-images:\n")
        self.assertIn('scripts/cloud/lock.sh bake-args "$TYPE"', types)
        self.assertIn("set: ${{ steps.cache.outputs.set }}", types)
        self.assertNotIn("CLAUDE_VERSION", types, "the lock sets a runner type's Claude Code")

    def test_the_deploy_takes_every_types_cache_from_the_helper(self):
        # One source (cache-args.sh), no -gpu exclusion, no second spelling of a scope.
        workflow = (REPO / ".github/workflows/cloud-deploy.yml").read_text()
        types = self.section(workflow, "\n  types:\n", "\n  vm-images:\n")
        orchestrator = workflow[workflow.index("\n  orchestrator:\n"):workflow.index("\n  prune:\n")]
        self.assertIn('scripts/cloud/cache-args.sh "$TYPE" readwrite', types)
        self.assertIn("scripts/cloud/cache-args.sh orchestrator readwrite", orchestrator)
        self.assertIn("set: ${{ steps.cache.outputs.set }}", orchestrator)
        self.assertNotIn("-gpu", types.split("name: Build settings", 1)[1].split("name: Build and push", 1)[0],
                         "GPU types cache like the others")
        for text in (types, orchestrator):
            self.assertNotIn("type=gha", text)
            self.assertNotIn("cache-to", text)
            self.assertNotIn("without the cache", text)
        self.assertIn("no-cache:", types, "a scheduled rebuild still skips the cache")
        self.assertIn("no-cache:", orchestrator)

    def test_the_pull_request_check_builds_through_make(self):
        workflow = (REPO / ".github/workflows/cloud-build.yml").read_text()
        self.assertIn('make cloud-build TYPE="$TARGET"', workflow)
        self.assertNotIn("docker buildx bake", workflow)
        self.assertNotIn("claude-code-releases", workflow)

    def test_claudes_release_url_is_only_in_lock_sh(self):
        # The deploy asks lock.sh for the orchestrator's version rather than
        # curl the channel itself (r3.f22). Any spelling of the host counts.
        holders = []
        for root in (".github", "scripts", "hooks", "images/cloud", "Makefile"):
            path = REPO / root
            for file in [path] if path.is_file() else path.rglob("*"):
                if file.is_file() and "downloads.claude.ai" in file.read_text(errors="replace"):
                    holders.append(str(file.relative_to(REPO)))
        self.assertEqual(holders, ["scripts/cloud/lock.sh"])
        workflow = (REPO / ".github/workflows/cloud-deploy.yml").read_text()
        self.assertIn('version="$(scripts/cloud/lock.sh orchestrator-claude)"', workflow)
        orchestrator = workflow[workflow.index("\n  orchestrator:\n"):workflow.index("\n  prune:\n")]
        self.assertIn("ORCHESTRATOR_CLAUDE_VERSION: ${{ needs.plan.outputs.claude-version }}", orchestrator)

    def test_plan_resolves_the_orchestrators_claude_only_when_it_builds_it(self):
        # A hiccup at Claude's release server must not fail plan, and every type's deploy
        # with it, when no orchestrator is planned.
        workflow = (REPO / ".github/workflows/cloud-deploy.yml").read_text()
        plan = workflow[workflow.index("\n  plan:\n"):workflow.index("\n  types:\n")]
        step = plan[plan.index("      - name: Claude Code version"):]
        self.assertIn("        if: steps.targets.outputs.orchestrator == 'true'\n", step)
        self.assertIn('echo "orchestrator=$(jq \'.orchestrator\' <<<"$plan")"', plan, "the output it reads")
        self.assertIn("id: targets", plan)

    def test_make_and_bake_sh_restate_no_claude_default(self):
        # The bake file's ORCHESTRATOR_CLAUDE_VERSION is the one default (r3.f22).
        self.assertNotIn("CLAUDE_VERSION ?=", (REPO / "Makefile").read_text())
        self.assertNotRegex(SCRIPT.read_text(), r"CLAUDE_VERSION:-\w")

    def test_make_builds_through_bake_sh(self):
        makefile = (REPO / "Makefile").read_text()
        for target in ("cloud-build:", "cloud-ci:"):
            recipe = makefile[makefile.index("\n" + target):].split("\n\n", 1)[0]
            self.assertIn("scripts/cloud/bake.sh", recipe, target)
        self.assertNotIn("docker buildx bake", makefile)


if __name__ == "__main__":
    unittest.main()
