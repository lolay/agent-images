"""scripts/cloud/pr-check.sh: cloud-build's `changes` decision and `gate`
verdict, which main's ruleset and the lock bot's auto-merge rest on (r3.f15)."""

import ast
import itertools
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO, git_env
from test_bake import run_types

SCRIPT = REPO / "scripts/cloud/pr-check.sh"
WORKFLOW = REPO / ".github/workflows/cloud-build.yml"
RESULTS = ("success", "failure", "cancelled", "skipped")


def run(*args, stdin=""):
    return subprocess.run(["bash", str(SCRIPT), *args], input=stdin, capture_output=True, text=True, timeout=30)


class RelevantTests(unittest.TestCase):
    def relevant(self, *paths):
        result = run("relevant", stdin="".join(path + "\n" for path in paths))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_a_lock_only_diff_is_checked(self):
        # The lock bot's pull requests: if this were "false", gate would pass
        # without building the new lock, and auto-merge would land it. Every
        # Cloud Run type (BACKEND=run in infra/gcp), as the deploy plans them.
        types = run_types()
        self.assertIn("linux", types)
        for type_ in types:
            with self.subTest(type_):
                self.assertEqual(self.relevant(f"images/cloud/{type_}/versions.lock"), "true\n")

    def test_a_specs_only_diff_is_not(self):
        self.assertEqual(self.relevant("specs/gcp.md", "specs/reviews/r3/f15.md"), "false\n")
        self.assertEqual(self.relevant("README.md", "Makefile.md", "AGENTS.md", "tests/sessions/linux.md"), "false\n")
        self.assertEqual(self.relevant(), "false\n", "an empty diff")

    def test_what_builds_smokes_or_tests_an_image_is_checked(self):
        for path in ("images/cloud/base/Dockerfile", "images/android/gce/build.pkr.hcl", "images/shared/agent-runner.sh",
                     "images/toolsets/core/packages.txt", "hooks/gcp/lib.sh", "infra/gcp/linux.env",
                     "scripts/cloud/lock.sh", "tests/unit/support.py", ".dockerignore", "Makefile", "triage.yaml",
                     ".github/workflows/cloud-build.yml", ".github/workflows/cloud-deploy.yml",
                     ".github/workflows/lock-watch.yml", "scripts/ci/tools.env", "scripts/anthropic/setup.sh",
                     ".github/renovate.json", "images/macos/build.pkr.hcl", "images/macos/scripts/install-packages.sh",
                     "scripts/lib.sh", "scripts/linux/host-setup.sh", "hooks/spawn-runner", "hooks/linux/spawn-runner"):
            with self.subTest(path):
                self.assertEqual(self.relevant("specs/gcp.md", path), "true\n")

    def test_every_workflow_is_checked(self):
        # The unit tests read every workflow (test_workflows.py's pipefail guard
        # among them), so a change to any one of them runs the check.
        workflows = sorted((REPO / ".github/workflows").glob("*.yml"))
        self.assertGreater(len(workflows), 3)
        for workflow in workflows:
            with self.subTest(workflow.name):
                self.assertEqual(self.relevant(str(workflow.relative_to(REPO))), "true\n")

    def test_lookalikes_are_not(self):
        for path in ("docs/images/cloud/x.png", "Makefile.md", "tests/sessions/x.md", "imagesx/cloud/x",
                     ".github/workflows/cloud-build.yml.orig", ".github/workflows/old/ci.yml",
                     ".github/renovate.json5", "scriptsx/x.sh", "hooksx/x", "infra/aws/x"):
            with self.subTest(path):
                self.assertEqual(self.relevant(path), "false\n")


# Docs: a test may read one (a table row, a heading), but a docs-only pull
# request doesn't run the check.
DOCS = re.compile(r"^specs/|^(?!images/).*\.md$")
# String literals in tests/unit that name a tracked path but aren't one: "vms"
# is a key of changed-targets.sh's JSON.
NOT_PATHS = {"vms"}


def tracked():
    return subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True,
                          check=True).stdout.splitlines()


def named_paths(files):
    """Each string literal in tests/unit that names a tracked file or directory,
    with the tracked files it covers. This file's own are fixtures and the
    exceptions above, so they're left out."""
    literals = set()
    for test in sorted((REPO / "tests/unit").glob("*.py")):
        if test.name == Path(__file__).name:
            continue
        for node in ast.walk(ast.parse(test.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                literals.add(node.value.rstrip("/"))
    named = {}
    for literal in literals:
        if literal in ("", ".") or any(c.isspace() for c in literal):
            continue
        covered = [f for f in files if f == literal or f.startswith(literal + "/")]
        if covered:
            named[literal] = covered
    return named


class EveryPathTheTestsReadTests(unittest.TestCase):
    """Every path a unit test names is one the check covers (the review of
    #155): a pull request changing only it would otherwise pass gate without
    the tests that guard it, as images/macos did. Derived from the tests' own
    string literals, so the next test that reads a new directory is held to it."""

    def test_every_named_path_is_checked(self):
        named = named_paths(tracked())
        self.assertIn("images/macos/build.pkr.hcl", named, "the reader finds REPO / \"...\" paths")
        self.assertIn("images/cloud", named, "and plain path strings")
        files = sorted({f for literal, covered in named.items() if literal not in NOT_PATHS
                        for f in covered if not DOCS.search(f)})
        result = subprocess.run(["bash", "-c", 'while IFS= read -r f; do printf "%s %s" "$f" '
                                 '"$(printf "%s\\n" "$f" | bash "$0" relevant)"; echo; done', str(SCRIPT)],
                                input="".join(f + "\n" for f in files), capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stderr)
        verdicts = dict(line.rsplit(" ", 1) for line in result.stdout.splitlines())
        self.assertEqual(set(verdicts), set(files))
        self.assertEqual([f for f in files if verdicts[f] != "true"], [])

    def test_the_exceptions_are_still_needed(self):
        named = named_paths(tracked())
        for literal in NOT_PATHS:
            with self.subTest(literal):
                self.assertIn(literal, named, "a literal no test has any more: drop it from NOT_PATHS")
        docs = sorted({f for covered in named.values() for f in covered if DOCS.search(f)})
        self.assertTrue(docs, "the tests name docs (specs/gcp.md, README.md)")
        for doc in docs:
            with self.subTest(doc):
                result = run("relevant", stdin=doc + "\n")
                self.assertEqual(result.stdout, "false\n", "a docs-only change doesn't run the check")


class GateTests(unittest.TestCase):
    def gate(self, changes="success", relevant="true", check="success", build="success", targets='["linux"]'):
        return run("gate", changes, relevant, check, build, targets)

    def test_passes_when_check_and_build_pass(self):
        result = self.gate()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_passes_when_nothing_is_to_build_and_build_was_skipped(self):
        # plan found no targets: the empty matrix would be an error, so build
        # is skipped, and check alone decides.
        result = self.gate(build="skipped", targets="[]")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_skipped_build_with_targets_fails(self):
        # The wrongly skipped build: the one thing gate must not read as a pass.
        for targets in ('["linux"]', '["linux","orchestrator"]', '["orchestrator"]'):
            with self.subTest(targets=targets):
                result = self.gate(build="skipped", targets=targets)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("::error::check: success, build: skipped", result.stdout)

    def test_a_build_that_ran_with_no_targets_fails(self):
        for build in ("success", "failure", "cancelled"):
            with self.subTest(build=build):
                result = self.gate(build=build, targets="[]")
                self.assertEqual(result.returncode, 1, result.stdout)

    def test_no_targets_does_not_excuse_a_failed_check(self):
        for check in ("failure", "cancelled", "skipped"):
            with self.subTest(check=check):
                self.assertEqual(self.gate(check=check, build="skipped", targets="[]").returncode, 1)

    def test_a_failed_plan_fails(self):
        # plan failing leaves its output empty and build skipped.
        for targets in ("", "null", "linux"):
            with self.subTest(targets=targets):
                result = self.gate(build="skipped", targets=targets)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("::error::plan gave targets=", result.stdout)

    def test_passes_when_nothing_relevant_changed(self):
        # check and build were skipped: their `if` needs relevant.
        result = self.gate(relevant="false", check="skipped", build="skipped", targets="")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Nothing cloud-build checks changed.", result.stdout)

    def test_each_non_success_of_check_or_build_fails(self):
        for check, build in itertools.product(RESULTS, RESULTS):
            if (check, build) == ("success", "success"):
                continue
            with self.subTest(check=check, build=build):
                result = self.gate(check=check, build=build)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(f"::error::check: {check}, build: {build}", result.stdout)

    def test_a_failed_changes_job_fails_whatever_else(self):
        for changes in ("failure", "cancelled", "skipped"):
            for relevant in ("true", "false", ""):
                with self.subTest(changes=changes, relevant=relevant):
                    result = self.gate(changes=changes, relevant=relevant)
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn(f"::error::changes: {changes}", result.stdout)

    def test_an_unreadable_relevant_fails(self):
        # A `changes` that succeeded without saying true or false is broken; the
        # workflow used to read anything but "true" as nothing to check.
        for relevant in ("", "yes", "True"):
            for check in ("success", "skipped"):
                with self.subTest(relevant=relevant, check=check):
                    result = self.gate(relevant=relevant, check=check, build=check)
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn(f"::error::changes gave relevant={relevant}", result.stdout)

    def test_usage(self):
        for args in ((), ("gate", "success"), ("gate", "success", "true", "success", "success"),
                     ("relevant", "x"), ("targets", "a"), ("targets", "a", "b", "c"), ("nope",)):
            with self.subTest(args=args):
                self.assertEqual(run(*args).returncode, 2)


class TargetsTests(unittest.TestCase):
    """`targets`: what the pull request builds, over a scratch repo shaped like
    test_changed_targets.py's (linux and linux-gpu, the orchestrator)."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.repo)])
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "test")
        files = {
            "infra/gcp/project.env": "PROJECT_ID=p\n",
            "infra/gcp/linux.env": "CPU=4\n",
            "infra/gcp/linux-gpu.env": "CPU=20\n",
            "images/cloud/base/Dockerfile": "FROM ubuntu:24.04\nRUN bash /t/install-toolset.sh core\n",
            "images/cloud/linux/Dockerfile": "FROM agent-base\nRUN bash /t/install-toolset.sh go\n",
            "images/cloud/linux-gpu/Dockerfile": "FROM agent-linux\nRUN bash /t/install-toolset.sh gpu\n",
            "images/cloud/orchestrator/Dockerfile": "FROM ubuntu:24.04\n",
            "images/cloud/linux/versions.lock": "A=1\n",
            "images/cloud/linux-gpu/versions.lock": "A=1\n",
            "images/toolsets/go/Brewfile": 'brew "go"\n',
            "images/toolsets/gpu/packages.txt": "virtualgl\n",
            "images/toolsets/core/packages.txt": "git\n",
            "images/shared/agent-runner.sh": "#!/bin/bash\n",
            "scripts/cloud/job-spec.sh": "#!/bin/bash\n",
            "scripts/cloud/deploy.sh": "#!/bin/bash\n",
            "tests/unit/test_x.py": "pass\n",
            "specs/gcp.md": "# GCP\n",
        }
        for path in forcing_paths():
            files[path] = "x\n"
        for name, text in files.items():
            self.write(name, text)
        self.commit("first")
        self.base = self.head()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True,
                              env=git_env()).stdout.strip()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def head(self):
        return self.git("rev-parse", "HEAD")

    def targets(self, base=None, head=None):
        result = subprocess.run(["bash", str(SCRIPT), "targets", base or self.base, head or self.head()],
                                cwd=self.repo, env=git_env(), capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def change(self, *names):
        """Change each file in one commit; what that commit alone builds."""
        before = self.head()
        for name in names:
            path = self.repo / name
            self.write(name, path.read_text() + "# changed\n" if path.exists() else "new\n")
        self.commit("change")
        return self.targets(before, self.head())

    def every_target(self):
        """What changed-targets.sh --all lists, as make cloud-targets does."""
        plan = subprocess.run(["bash", str(REPO / "scripts/cloud/changed-targets.sh"), "--all"], cwd=self.repo,
                              env=git_env(), check=True, capture_output=True, text=True).stdout
        return [entry["type"] for entry in json.loads(plan)["types"]] + ["orchestrator"]

    def test_every_target_has_more_than_one_type(self):
        self.assertEqual(self.every_target(), ["linux", "linux-gpu", "orchestrator"])

    def test_a_lock_only_diff_builds_its_type_alone(self):
        self.assertEqual(self.change("images/cloud/linux/versions.lock"), ["linux"])

    def test_every_types_lock_builds_that_type_alone(self):
        for type_ in run_types():
            with self.subTest(type_):
                # in the scratch repo: the types it has
                if not (self.repo / f"images/cloud/{type_}/versions.lock").exists():
                    continue
                self.assertEqual(self.change(f"images/cloud/{type_}/versions.lock"), [type_])

    def test_tests_or_deploy_scripts_or_docs_alone_build_nothing(self):
        # The deploy.sh-only and tests-only diffs: nothing a push would rebuild.
        for name in ("tests/unit/test_x.py", "scripts/cloud/deploy.sh", "specs/gcp.md"):
            with self.subTest(name):
                self.assertEqual(self.change(name), [])

    def test_a_shared_input_builds_every_type_and_not_the_orchestrator(self):
        self.assertEqual(self.change("images/shared/agent-runner.sh"), ["linux", "linux-gpu"])

    def test_an_orchestrator_input_builds_the_orchestrator(self):
        self.assertEqual(self.change("images/cloud/orchestrator/Dockerfile"), ["orchestrator"])

    def test_a_vm_type_is_not_a_target(self):
        # android is BACKEND=compute (a Packer image, built on main only).
        self.write("infra/gcp/android.env", "BACKEND=compute\n")
        self.write("images/android/toolsets.txt", "core\n")
        self.commit("android")
        self.assertEqual(self.change("images/android/toolsets.txt"), [])

    def test_each_forcing_path_builds_every_target(self):
        # The paths the build runs that a deploy doesn't. Each one alone.
        every = self.every_target()
        self.assertGreater(len(every), 1)
        for path in forcing_paths():
            with self.subTest(path):
                self.assertEqual(self.change(path), every)

    def test_a_head_that_is_not_a_commit_fails_rather_than_building_nothing(self):
        result = subprocess.run(["bash", str(SCRIPT), "targets", "HEAD", "0" * 40], cwd=self.repo,
                                env=git_env(), capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("[]", result.stdout)

    def test_the_forcing_paths_name_the_machinery(self):
        self.assertTrue(MACHINERY <= set(forcing_paths()), MACHINERY - set(forcing_paths()))

    def test_the_forcing_paths_exist_in_the_repo(self):
        # A renamed machinery file would silently stop forcing.
        for path in forcing_paths():
            with self.subTest(path):
                self.assertTrue((REPO / path).is_file())

    def test_a_forcing_path_beside_other_changes_still_builds_every_target(self):
        self.write("images/cloud/linux/versions.lock", "A=2\n")
        self.write("scripts/cloud/bake.sh", "changed\n")
        self.commit("both")
        self.assertEqual(self.targets(), self.every_target())

    def test_a_new_env_file_builds_its_type(self):
        self.write("infra/gcp/gis.env", "CPU=8\n")
        self.write("images/cloud/gis/Dockerfile", "FROM agent-base\n")
        self.commit("gis")
        # the orchestrator reads every env file (changed-targets.sh), so it builds too
        self.assertEqual(self.targets(), ["gis", "orchestrator"])

    def test_an_env_file_alone_builds_no_runner_type_that_exists(self):
        # Only the orchestrator, which reads every env file, as in the deploy.
        self.assertEqual(self.change("infra/gcp/linux.env"), ["orchestrator"])

    def test_an_unknown_base_builds_everything(self):
        self.assertEqual(self.targets(base="0" * 40), self.every_target())

    def test_the_diff_is_from_the_merge_base(self):
        # main moved on (a runner change) after the branch left it: the pull
        # request's own diff is the lock alone, and the caller passes the merge
        # base, as cloud-build.yml's plan does.
        self.git("checkout", "-q", "-b", "pr")
        self.write("images/cloud/linux/versions.lock", "A=2\n")
        self.commit("lock")
        pr = self.head()
        self.git("checkout", "-q", "main")
        self.write("images/shared/agent-runner.sh", "moved\n")
        self.commit("main moved")
        tip = self.head()
        self.assertEqual(self.targets(self.git("merge-base", tip, pr), pr), ["linux"])
        self.assertEqual(self.targets(tip, pr), ["linux", "linux-gpu"], "the base's tip over-builds")


def forcing_paths():
    """The paths pr-check.sh forces every target on, read from its array."""
    text = SCRIPT.read_text().split("readonly forcing_paths=(\n", 1)[1].split("\n)\n", 1)[0]
    paths = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
    return paths


# The PR build's machinery (specs/handoffs/plan-build-cost-quartz.md, m2.s2):
# dropping one from the script's array must fail a test, not just shrink the loop.
MACHINERY = {".github/workflows/cloud-build.yml", "Makefile", "scripts/cloud/bake.sh", "scripts/cloud/cache-args.sh", "scripts/cloud/new-lock.sh",
             "scripts/cloud/record-check.sh", "scripts/cloud/check-orchestrator-flags.sh",
             "scripts/cloud/changed-targets.sh", "scripts/cloud/pr-check.sh", "hooks/gcp/lib.sh"}


class WorkflowTests(unittest.TestCase):
    """cloud-build.yml hands both decisions to the script, with the results
    gate needs (test_lock_watch checks gate's trigger, needs and `if`)."""

    def test_a_newer_push_cancels_the_older_run_of_the_same_pull_request(self):
        text = WORKFLOW.read_text()
        block = text.split("\nconcurrency:\n", 1)[1].split("\n\njobs:", 1)[0]
        self.assertIn("group: cloud-build-${{ github.event.pull_request.number }}", block,
                      "one group per pull request, so another pull request's push cancels nothing")
        self.assertIn("cancel-in-progress: true", block)

    def build_step(self):
        text = WORKFLOW.read_text()
        step = text.split("      - name: Build ${{ matrix.target }}\n", 1)[1]
        return step.split("\n      - ", 1)[0], text

    def test_the_build_reads_the_deploys_cache_and_never_writes_it(self):
        step, text = self.build_step()
        self.assertIn("CLOUD_CACHE: read\n", step)
        self.assertIn('make cloud-build TYPE="$TARGET"', step)
        self.assertNotIn("cache-to", text, "a pull request's write would evict main's entries")
        self.assertNotIn("mode=max", text)
        self.assertNotIn("readwrite", text)
        self.assertNotIn("type=gha", text, "the settings are cache-args.sh's")

    def test_the_actions_runtime_reaches_the_build_step(self):
        # type=gha reads ACTIONS_RUNTIME_TOKEN and ACTIONS_RESULTS_URL from the
        # environment of the step that runs buildx; a run: step doesn't get them.
        _, text = self.build_step()
        before = text.split("      - name: Build ${{ matrix.target }}\n", 1)[0]
        self.assertRegex(before.rsplit("\n  build:\n", 1)[1],
                         r"uses: crazy-max/ghaction-github-runtime@[0-9a-f]{40} # v\d+\.\d+\.\d+")

    def test_changes_asks_the_script(self):
        changes = WORKFLOW.read_text().split("\n  changes:\n", 1)[1].split("\n  check:\n", 1)[0]
        self.assertIn('changed="$(git diff --name-only "$BASE...$HEAD")"', changes)
        self.assertIn('relevant="$(scripts/cloud/pr-check.sh relevant <<<"$changed")"', changes)
        self.assertIn('echo "relevant=$relevant" | tee -a "$GITHUB_OUTPUT"', changes)
        self.assertNotIn("grep", changes, "the paths are pr-check.sh's")

    def test_gate_asks_the_script_with_each_jobs_result(self):
        gate = WORKFLOW.read_text().split("\n  gate:\n", 1)[1]
        self.assertIn("uses: actions/checkout@", gate)
        for name, value in (("CHANGES", "needs.changes.result"), ("RELEVANT", "needs.changes.outputs.relevant"),
                            ("CHECK", "needs.check.result"), ("BUILD", "needs.build.result")):
            self.assertIn(f"{name}: ${{{{ {value} }}}}", gate)
        self.assertIn("TARGETS: ${{ needs.plan.outputs.targets }}", gate)
        self.assertIn('run: scripts/cloud/pr-check.sh gate "$CHANGES" "$RELEVANT" "$CHECK" "$BUILD" "$TARGETS"', gate)

    def test_plan_asks_the_script_from_the_merge_base(self):
        plan = WORKFLOW.read_text().split("\n  plan:\n", 1)[1].split("\n  build:\n", 1)[0]
        self.assertIn("fetch-depth: 0", plan, "the merge base needs the history")
        self.assertIn('merge_base="$(git merge-base "$BASE" "$HEAD")"', plan)
        self.assertIn('scripts/cloud/pr-check.sh targets "$merge_base" "$HEAD"', plan)
        self.assertNotIn("cloud-targets", plan.split("      - uses:", 1)[1], "the list is pr-check.sh's")

    def test_build_is_skipped_for_an_empty_matrix(self):
        build = WORKFLOW.read_text().split("\n  build:\n", 1)[1].split("\n    runs-on:", 1)[0]
        self.assertIn("if: needs.plan.outputs.targets != '[]'", build)


if __name__ == "__main__":
    unittest.main()
