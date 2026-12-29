"""images/toolsets/spirula: install.sh against fake downloads, and smoke.sh against
a fake spirula (the real one's log lines, from 2026.12.15)."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO, base_env, write_executable
from test_lock import FAKE_CURL, executable

TOOLSET = REPO / "images/toolsets/spirula"
RELEASES = "https://github.com/harry7557558/spirula-studio/releases"
WEIGHTS = re.compile(r"[\w.-]+\.ggml")

# spirula as smoke.sh calls it. It refuses a flag, a value or a file the real one
# would, and `train` without the viewer flags, which would never exit.
FAKE_SPIRULA = r'''#!/usr/bin/env python3
import os, pathlib, sys
gpu = os.environ.get("FAKE_GPU", "NVIDIA RTX PRO 6000 Blackwell Server Edition")
args = sys.argv[1:]
def options(rest, known):
    values = dict(zip(rest[::2], rest[1::2]))
    if len(rest) % 2 or set(values) - set(known):
        sys.exit("error: unexpected arguments: " + " ".join(rest))
    return values
if args[:1] == ["--version"]:
    print(os.environ.get("FAKE_VERSION", "2026.12.15 (vulkan)"))
elif args[:1] == ["train"]:
    o = options(args[1:], ["--data", "--num-iterations", "--cap-max", "--output-dir-prefix",
                           "--disable-viewer", "--keep-viewer-alive"])
    if (o.get("--disable-viewer"), o.get("--keep-viewer-alive")) != ("1", "0"):
        sys.exit("fake: the viewer would stay up")
    scene = pathlib.Path(o["--data"])
    views = (scene / "sparse/0/images.txt").read_text().split("\n\n")[:-1]
    if not (scene / "sparse/0/cameras.txt").read_text() or not all(
            (scene / "images" / v.split()[-1]).read_bytes().startswith(b"\x89PNG") for v in views):
        sys.exit("error: no dataset in " + o["--data"])
    n = o["--num-iterations"]
    print(f"Devices:\n  * [0] {gpu} (discrete, 97887 MB)\n      UUID: uuid:0")
    print(f"step     {n}/{n} (100%)  splats 500  [elapsed 00:00:01.000 | ETA 00:00:00.000]  "
          f"rgb_loss=0.1  ssim=0.7  psnr={os.environ.get('FAKE_PSNR', '18.2')}  num_added=0")
    out = pathlib.Path(o["--output-dir-prefix"]) / "scene_1"
    out.mkdir(parents=True)
    if "FAKE_NO_SPLATS" not in os.environ:
        (out / "scene_1.ply").write_text("ply")
elif args[:2] == ["sam", "segment"]:
    o = options(args[2:], ["--model", "--image", "--out", "--point", "--text"])
    if "--text" in o and "sam3" not in o["--model"]:
        sys.exit("error: text prompts need a SAM 3 model")
    if not pathlib.Path(o["--image"]).read_bytes().startswith(b"\x89PNG"):
        sys.exit("error: can't read " + o["--image"])
    print(f"[vk] device: {gpu} [uuid:0] (discrete, 95.6 GiB)")
    print("#\tid\tscore\tiou\tx0\ty0\tx1\ty1\tarea")
    if "FAKE_AREA" not in os.environ or os.environ["FAKE_AREA"]:
        print("0\t0\t0.99\t0.99\t156.0\t93.0\t356.0\t292.0\t" + os.environ.get("FAKE_AREA", "31446"))
else:
    sys.exit("error: unknown command " + " ".join(args))
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        executable(self.bin / "spirula", FAKE_SPIRULA)

    def bash(self, *args, **env):
        return subprocess.run(["bash", *map(str, args)], cwd=self.tmp, env=base_env(self.tmp, self.bin, **env),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)


class InstallTests(Base):
    def setUp(self):
        super().setUp()
        executable(self.bin / "curl", FAKE_CURL)
        write_executable(self.bin / "unzip", '[[ "$1 $3 $4" == "-q spirula -d" && -f "$2" && -d "$5" ]] || exit 2\n'
                                             'echo binary >"$5/spirula"\n')
        # Only what install.sh runs as root; an install's source has to exist.
        write_executable(self.bin / "sudo", 'case "$1 $2" in\n"install -d" | "ln -sf") ;;\n'
                                            '"install -m") [[ -f "$4" ]] || exit 1 ;;\n*) exit 2 ;;\nesac\n'
                                            'echo "$*" >>"$SUDO_LOG"\n')
        self.sudo_log = self.tmp / "sudo.log"
        text = (TOOLSET / "install.sh").read_text()
        self.weights_url = re.search(r"^readonly weights=(\S+)$", text, re.M).group(1)
        self.sums = dict(reversed(line.split()) for line in re.findall(r"^[0-9a-f]{64} \S+\.ggml$", text, re.M))
        self.asset = f"{RELEASES}/download/v2026.12.15/spirula-2026.12.15-ubuntu-vulkan-x86_64.zip"
        self.urls = {f"redirect {RELEASES}/latest": f"{RELEASES}/tag/v2026.12.15", self.asset: "zip",
                     **{f"{self.weights_url}/{name}": "weights" for name in self.sums}}

    def install(self, **env):
        (self.tmp / "urls.json").write_text(json.dumps(self.urls))
        runner = self.tmp / "run.sh"
        runner.write_text(f'source "{REPO / "images/toolsets/install-toolset.sh"}"\nexport -f log die github_latest\n'
                          f'TOOLSET_LOG_NAME=spirula bash "{TOOLSET / "install.sh"}"\n')
        return self.bash(runner, FAKE_URLS=str(self.tmp / "urls.json"), FAKE_LOG=str(self.tmp / "curl.log"),
                         SUDO_LOG=str(self.sudo_log), **env)

    def accept_the_weights(self):
        """sha256sum that passes the sums install.sh names, and nothing else."""
        write_executable(self.bin / "sha256sum",
                         '[[ "$*" == "-c --quiet -" ]] || exit 2\nread -r sum file\n[[ -f "$file" ]] || exit 1\n'
                         'case "$sum ${file##*/}" in\n'
                         + "".join(f'"{sum_} {name}") ;;\n' for name, sum_ in self.sums.items()) + "*) exit 1 ;;\nesac\n")

    def test_the_newest_release_and_both_models_are_installed_with_the_license(self):
        self.accept_the_weights()
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.sums), 2)
        installed = self.sudo_log.read_text()
        for path in ("spirula", *(f"models/{name}" for name in self.sums), "models/SAM-LICENSE.txt"):
            self.assertRegex(installed, rf"install -m \d+ \S+ /opt/spirula/{re.escape(path)}\n")

    def test_the_locked_version_is_downloaded_without_asking_for_the_newest(self):
        self.accept_the_weights()
        self.urls.pop(f"redirect {RELEASES}/latest")
        result = self.install(SPIRULA_VERSION="v2026.12.15")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"get {self.asset}\n", (self.tmp / "curl.log").read_text())

    def test_weights_with_another_hash_stop_the_build(self):
        result = self.install()  # the real sha256sum, on the fake weights
        self.assertNotEqual(result.returncode, 0)
        self.assertNotRegex(self.sudo_log.read_text(), r"\.ggml")

    def test_a_binary_of_another_version_stops_the_build(self):
        self.accept_the_weights()
        result = self.install(FAKE_VERSION="2026.12.1 (vulkan)")
        self.assertEqual(result.returncode, 1)
        self.assertIn("spirula v2026.12.15 reports '2026.12.1 (vulkan)'", result.stderr)

    def test_every_file_names_the_models_install_sh_installs(self):
        # The smoke, the checks and the session's CLAUDE.md read the models by name.
        for name in ("check.txt", "smoke.sh", "CLAUDE.md"):
            with self.subTest(name):
                self.assertEqual(set(WEIGHTS.findall((TOOLSET / name).read_text())), set(self.sums))


class SmokeTests(Base):
    def smoke(self, **env):
        return self.bash(TOOLSET / "smoke.sh", **env)

    def assert_fails(self, why, **env):
        result = self.smoke(**env)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], f"spirula: {why}")

    def test_it_trains_and_segments_with_both_models(self):
        result = self.smoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "spirula: trained splats on NVIDIA RTX PRO 6000 Blackwell Server Edition "
                                        "(discrete, 97887 MB) (PSNR 18.2); SAM 2.1 and SAM 3 segmented on it\n")

    def test_software_vulkan_fails(self):
        self.assert_fails("trained on llvmpipe (LLVM 20.1.2, 256 bits) (discrete, 97887 MB), not the NVIDIA GPU",
                          FAKE_GPU="llvmpipe (LLVM 20.1.2, 256 bits)")

    def test_training_that_learns_nothing_fails(self):
        self.assert_fails("PSNR 9.1 after 200 steps, expected over 15", FAKE_PSNR="9.1")

    def test_training_that_writes_no_splats_fails(self):
        self.assert_fails("training wrote no splats", FAKE_NO_SPLATS="1")

    def test_a_missing_or_wrong_mask_fails(self):
        self.assert_fails("sam2.1's mask is 0 pixels, expected about 31416", FAKE_AREA="")
        shutil.rmtree(self.tmp / "scene")
        shutil.rmtree(self.tmp / "out")
        self.assert_fails("sam2.1's mask is 196608 pixels, expected about 31416", FAKE_AREA="196608")


if __name__ == "__main__":
    unittest.main()
