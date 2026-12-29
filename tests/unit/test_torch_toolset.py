"""images/toolsets/torch: install.sh against fake downloads, and its lock beside
the 3d toolset's."""

import json
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from support import REPO, base_env, write_executable
from test_lock import FAKE_CURL, executable

TOOLSET = REPO / "images/toolsets/torch"
HUB = re.compile(r"^readonly sam\d+=(https://huggingface\.co/(\S+)/resolve/([0-9a-f]{40}))$", re.M)


def locked(toolset, package):
    lock = tomllib.loads((REPO / f"images/toolsets/{toolset}/uv.lock").read_text())
    return next((p["version"], p["source"]) for p in lock["package"] if p["name"] == package)


class LockTests(unittest.TestCase):
    def test_both_environments_have_the_same_pytorch(self):
        # linux-gpu's /opt/torch and 3d-gpu's /opt/3d: one CUDA, one driver.
        for package in ("torch", "torchvision"):
            with self.subTest(package):
                self.assertEqual(locked("torch", package), locked("3d", package))


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.root = self.tmp / "opt-torch"
        self.log = self.tmp / "curl.log"
        executable(self.bin / "curl", FAKE_CURL)
        write_executable(self.bin / "uv", 'case "$*" in\n"cache clean") ;;\n"sync --frozen --python-preference only-managed")\n'
                                          '\t[[ -f pyproject.toml && -f uv.lock ]] || exit 1 ;;\n*) exit 2 ;;\nesac\n')
        write_executable(self.bin / "sudo", '[[ "$1 $2" == "install -d" ]] || exit 2\nexec "$@"\n')
        # install.sh as it is, but for where it installs.
        self.toolset = self.tmp / "torch"
        shutil.copytree(TOOLSET, self.toolset)
        text = (self.toolset / "install.sh").read_text()
        self.assertIn("readonly root=/opt/torch\n", text)
        (self.toolset / "install.sh").write_text(text.replace("readonly root=/opt/torch\n", f"readonly root={self.root}\n"))
        self.models = [line.split() for line in (TOOLSET / "models.txt").read_text().splitlines()]
        base = {("sam2.1" if "sam2.1" in repo else "sam3.1"): url for url, repo, _ in HUB.findall(text)}
        self.urls = {f"{base[file.split('/')[0]]}/{file.split('/')[1]}": "weights" for _, file in self.models}

    def install(self):
        (self.tmp / "urls.json").write_text(json.dumps(self.urls))
        runner = self.tmp / "run.sh"
        runner.write_text(f'source "{REPO / "images/toolsets/install-toolset.sh"}"\nexport -f log die\n'
                          f'TOOLSET_LOG_NAME=torch bash "{self.toolset / "install.sh"}"\n')
        return subprocess.run(["bash", str(runner)], cwd=self.tmp, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=60, env=base_env(self.tmp, self.bin, FAKE_URLS=str(self.tmp / "urls.json"),
                                                                  FAKE_LOG=str(self.log)))

    def test_every_model_file_is_downloaded_and_checked(self):
        write_executable(self.bin / "sha256sum",
                         f'[[ "$*" == "-c --quiet -" ]] || exit 2\nread -r sum file\n[[ -f "$file" ]] || exit 1\n'
                         f'grep -qxF "$sum ${{file#{self.root}/models/}}" "{TOOLSET / "models.txt"}"\n')
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        installed = {str(p.relative_to(self.root / "models")) for p in (self.root / "models").rglob("*") if p.is_file()}
        self.assertEqual(installed, {file for _, file in self.models})
        self.assertIn("sam3.1/LICENSE", installed)  # redistributing the weights requires it

    def test_a_file_with_another_hash_stops_the_build(self):
        result = self.install()  # the real sha256sum, on the fake files
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(sum(line.startswith("get ") for line in self.log.read_text().splitlines()), 1)

    def test_every_file_names_models_install_sh_installs(self):
        # The smoke, the checks and the session's CLAUDE.md read the models by name.
        installed = {file.split("/")[0] for _, file in self.models}
        for name, pattern in (("check.txt", r"/opt/torch/models/([\w.]+)/"), ("CLAUDE.md", r"/opt/torch/models/([\w.]+)`"),
                              ("smoke.sh", r"\{MODELS\}/([\w.]+)\"")):
            with self.subTest(name):
                self.assertEqual(set(re.findall(pattern, (TOOLSET / name).read_text())), installed)


if __name__ == "__main__":
    unittest.main()
