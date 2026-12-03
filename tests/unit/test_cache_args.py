"""scripts/cloud/cache-args.sh: the one source of the BuildKit layer cache
settings, read by the deploy (readwrite) and the pull request check (read).

The scopes are the ones the deploy wrote before the helper existed, so main's
existing cache entries stay hit (CPU types: base-<type>, <type>-tools, <type>)."""

import subprocess
import unittest

from support import REPO
from test_bake import HAVE_BAKE, bake_print, run_types

SCRIPT = REPO / "scripts/cloud/cache-args.sh"


def lines(target, mode):
    result = subprocess.run(["bash", str(SCRIPT), target, mode], cwd=REPO, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise AssertionError(f"cache-args {target} {mode}: {result.stderr.strip()}")
    return result.stdout.splitlines()


def split(line):
    key, value = line.split("=", 1)
    target, option = key.rsplit(".", 1)
    return target, option, value


def targets_of(target, mode="read"):
    return [split(line)[0] for line in lines(target, mode) if split(line)[1] == "cache-from"]


def legacy(type_):
    """What cloud-deploy.yml wrote for a CPU type before the helper."""
    out = []
    for target in ("base", f"{type_}-tools", type_):
        scope = f"base-{type_}" if target == "base" else target
        out += [f"{target}.cache-from=type=gha,scope={scope}", f"{target}.cache-to=type=gha,mode=max,scope={scope}"]
    return sorted(out)


class CacheArgsTests(unittest.TestCase):
    def test_read_has_cache_from_only(self):
        for type_ in [*run_types(), "orchestrator"]:
            with self.subTest(type_):
                out = lines(type_, "read")
                self.assertTrue(out)
                for line in out:
                    self.assertEqual(split(line)[1], "cache-from", line)
                self.assertNotIn("cache-to", "\n".join(out))

    def test_readwrite_adds_cache_to_mode_max_with_the_same_scope(self):
        for type_ in [*run_types(), "orchestrator"]:
            with self.subTest(type_):
                out = lines(type_, "readwrite")
                reads = [split(line) for line in out if split(line)[1] == "cache-from"]
                writes = [split(line) for line in out if split(line)[1] == "cache-to"]
                self.assertEqual(len(out), 2 * len(reads))
                self.assertEqual([w[0] for w in writes], [r[0] for r in reads])
                for (_, _, read), (_, _, write) in zip(reads, writes):
                    scope = read.removeprefix("type=gha,")
                    self.assertEqual(write, f"type=gha,mode=max,{scope}")

    def test_cpu_types_keep_the_scopes_the_deploy_wrote(self):
        cpu = [t for t in run_types() if not t.endswith("-gpu")]
        self.assertTrue(cpu)
        for type_ in cpu:
            with self.subTest(type_):
                self.assertEqual(sorted(lines(type_, "readwrite")), legacy(type_))

    def test_the_orchestrator_keeps_its_scope(self):
        self.assertEqual(
            lines("orchestrator", "readwrite"),
            ["orchestrator.cache-from=type=gha,scope=orchestrator",
             "orchestrator.cache-to=type=gha,mode=max,scope=orchestrator"],
        )

    def test_every_type_caches_its_whole_chain_with_its_own_base_scope(self):
        for type_ in run_types():
            with self.subTest(type_):
                targets = targets_of(type_)
                self.assertEqual(len(targets), len(set(targets)))
                self.assertIn(type_, targets)
                self.assertTrue(any(t.endswith("-tools") or t.endswith("-tools-gpu") for t in targets))
                root = "base-gpu" if type_.endswith("-gpu") else "base"
                self.assertIn(root, targets)
                self.assertNotIn("base" if root == "base-gpu" else "base-gpu", targets)
                scopes = [split(line)[2] for line in lines(type_, "read")]
                self.assertIn(f"type=gha,scope={root}-{type_}", scopes, "the root's scope names the type")
                self.assertEqual(len(scopes), len(set(scopes)))

    def test_no_two_types_share_a_scope(self):
        seen = {}
        for type_ in [*run_types(), "orchestrator"]:
            for line in lines(type_, "read"):
                _, _, scope = split(line)
                self.assertNotIn(scope, seen, f"{type_} and {seen.get(scope)} share {scope}")
                seen[scope] = type_

    @unittest.skipUnless(HAVE_BAKE, "needs docker buildx")
    def test_the_chain_is_the_bake_files_graph(self):
        for type_ in run_types():
            with self.subTest(type_):
                self.assertEqual(sorted(targets_of(type_)), sorted(bake_print(type_)))

    def test_bad_input_fails(self):
        for args in (["linux"], ["linux", "write"], ["nosuch", "read"], ["../x", "read"], []):
            with self.subTest(args):
                result = subprocess.run(["bash", str(SCRIPT), *args], cwd=REPO, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
