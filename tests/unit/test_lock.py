"""scripts/cloud/lock.sh: resolving a type's lock from upstream, and reading one.

resolve runs against a copy of the repo with fakes for docker (bake --print is
the real one), curl and brew. Each fake accepts only the calls lock.sh makes and
fails the way the real tool does on anything else (AGENTS.md, "Test fakes")."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import REPO
from test_bake import run_types

SCRIPT = REPO / "scripts/cloud/lock.sh"
REAL_DOCKER = shutil.which("docker")
# ResolveTests give lock.sh a scratch HOME, where the real docker (for bake
# --print) would look for its CLI plugins and miss a buildx installed in the
# user's docker config, as Homebrew's docker-buildx is (r3.f18). So the real
# config dir, DOCKER_CONFIG or ~/.docker as docker reads it, goes through too.
# CI's runners have buildx system-wide, where any config finds it.
DOCKER_CONFIG = os.environ.get("DOCKER_CONFIG") or str(Path.home() / ".docker")


def docker_env(home) -> dict:
    """The environment ResolveTests run lock.sh, and so the real docker, in."""
    return {"HOME": str(home), "DOCKER_CONFIG": DOCKER_CONFIG}


def have_buildx() -> bool:
    """Whether the real docker's buildx works in docker_env: docker on PATH
    isn't enough, as a docker without the plugin fails every resolve."""
    if not REAL_DOCKER:
        return False
    with tempfile.TemporaryDirectory() as home:
        result = subprocess.run([REAL_DOCKER, "buildx", "version"], capture_output=True, timeout=60,
                                env={"PATH": os.environ["PATH"], **docker_env(home)})
    return result.returncode == 0


HAVE_BUILDX = have_buildx()

FAKE_DOCKER = r'''#!/usr/bin/env python3
import hashlib, json, os, re, subprocess, sys
args = sys.argv[1:]
def log(line):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(line + "\n")
if args[:3] == ["buildx", "bake", "-f"] and args[4:5] == ["--print"]:
    os.execv(os.environ["REAL_DOCKER"], ["docker"] + args)
if args[:3] == ["buildx", "imagetools", "inspect"] and args[4:] == ["--format", "{{json .Manifest}}"]:
    ref = args[3]
    if ref in json.loads(os.environ.get("FAKE_MISSING_IMAGES", "[]")):
        log("missing " + ref)
        sys.exit("ERROR: " + ref + ": not found")
    # The first FAKE_RATE_LIMITED reads fail as mirror.gcr.io's did in lock-watch
    # run 43141207783.
    limited = sum(line.startswith("rate-limited ") for line in open(os.environ["FAKE_LOG"]).read().splitlines()) \
        if os.path.exists(os.environ["FAKE_LOG"]) else 0
    if limited < int(os.environ.get("FAKE_RATE_LIMITED", "0")):
        log("rate-limited " + ref)
        sys.exit("ERROR: failed to copy: httpReadSeeker: failed open: unexpected status from GET request to "
                 "https://mirror.gcr.io/v2/library/ubuntu/manifests/sha256:d6a959d9: 429 Too Many Requests\n"
                 "toomanyrequests: Quota exceeded for quota metric 'Read requests to external upstream hosts "
                 "per organization per host in the US multi-region'")
    log("digest " + ref)
    digest = hashlib.sha256((ref + os.environ.get("FAKE_DIGEST_SALT", "")).encode()).hexdigest()
    print(json.dumps({"mediaType": "application/vnd.oci.image.index.v1+json", "digest": "sha256:" + digest}))
    sys.exit(0)
if args[:4] == ["run", "--rm", "--entrypoint", "/bin/bash"]:
    rest, mounts, env = args[4:], [], []
    while rest and rest[0] in ("--mount", "-e"):
        (mounts if rest[0] == "--mount" else env).append(rest[1]); rest = rest[2:]
    # The resolve's one container command: images/cloud/base/apt-prepare.sh
    # --simulate and the packages.
    if len(rest) < 4 or rest[1:3] != ["/tmp/apt-prepare.sh", "--simulate"]:
        sys.exit("docker: fake: unexpected run: " + " ".join(args))
    targets = set()
    for mount in mounts:
        fields = dict(f.partition("=")[::2] for f in mount.split(","))
        if fields.get("type") != "bind" or not fields.get("target"):
            sys.exit("docker: invalid mount config: " + mount)
        # Like docker's --mount (not -v): a missing source is an error.
        if not os.path.isabs(fields.get("source", "")) or not os.path.exists(fields["source"]):
            sys.exit("docker: Error response from daemon: invalid mount config for type \"bind\": bind source path does not exist: " + fields.get("source", ""))
        targets.add(fields["target"])
    # apt-prepare.sh, and what it reads beside it: in the stock image, a file
    # not mounted isn't there.
    for helper in ("apt-prepare.sh", "apt-build.conf", "apt-pins.sh", "install-toolset.sh"):
        if "/tmp/" + helper not in targets:
            sys.exit("/tmp/apt-prepare.sh: line 1: /tmp/" + helper + ": No such file or directory")
    packages = rest[3:]
    log("apt " + rest[0] + " " + " ".join(packages))
    for mount in mounts:
        log("mount " + mount)
    for e in env:
        log("env " + e)
    if any(e.startswith("APT_SNAPSHOT=") for e in env):
        sys.exit("apt-prepare: --simulate reads today's archive; APT_SNAPSHOT is the build's")
    if os.environ.get("FAKE_APT_FAIL"):
        sys.exit("E: Unable to locate package nosuchthing")
    # The archive apt reads: today's index (what FAKE_APT's simulation installs),
    # plus each snapshot apt-pins.sh adds as a source from the pins. A snapshot's
    # index lists each pocket's current version only, so a name=version in
    # neither is refused, as apt refuses it.
    today = open(os.environ["FAKE_APT"]).read().splitlines()
    sources = [today]
    pins = next((e[len("APT_PINS="):] for e in env if e.startswith("APT_PINS=")), "")
    if pins:
        snapshots = json.loads(os.environ.get("FAKE_APT_SNAPSHOTS", "{}"))
        for pin in pins.split():
            name, _, snapshot = pin.rpartition("@")
            if "=" not in name or len(snapshot) != 16:
                sys.exit("apt-pins: '" + pin + "' isn't <name>=<version>@<snapshot>")
            if snapshot not in snapshots:
                sys.exit("E: Failed to fetch https://snapshot.ubuntu.com/ubuntu/" + snapshot + "/dists/noble/InRelease  404  Not Found")
            sources.append(snapshots[snapshot])
    def version(line):
        return line.split("(", 1)[1].split(" ", 1)[0]
    # What the base image already has: apt installs nothing for it, so no Inst.
    installed = json.loads(os.environ.get("FAKE_APT_INSTALLED", "{}"))
    out = list(today)
    for wanted in packages:
        name, _, want = wanted.partition("=")
        if not want:
            continue
        if installed.get(name) == want:
            out = [line for line in out if line.split(" ", 1)[0] != name]
            continue
        found = next((line for lines in sources for line in lines
                      if line.split(" ", 1)[0] == name and version(line) == want), None)
        if found is None:
            sys.stderr.write("E: Version '" + want + "' for '" + name + "' was not found\n")
            sys.exit(100)
        out = [line for line in out if line.split(" ", 1)[0] != name] + [found]
    # apt-get install --simulate's output: a note, then an Inst and a Conf line
    # per package.
    sys.stdout.write("NOTE: This is only a simulation!\n      apt-get needs root privileges for real execution.\n"
                     "Reading package lists...\nBuilding dependency tree...\n")
    sys.stdout.write("".join("Inst " + line + "\n" for line in out))
    sys.stdout.write("".join("Conf " + re.sub(r"^(\S+) \[[^]]*\] ", r"\1 ", line) + "\n" for line in out))
    sys.exit(0)
sys.exit("docker: fake: unexpected call: " + " ".join(args) + "\nSee 'docker --help'.")
'''

FAKE_CURL = r'''#!/usr/bin/env python3
# curl for the URLs in FAKE_URLS: "<url>" is a body, "redirect <url>" where a
# HEAD with -w %{url_effective} lands, and "status <url>" the HTTP errors its
# first attempts get, one each. A status of "partial" sends "partial <url>" and
# then breaks off (curl exits 56), as a dropped connection does: written to
# stdout, those bytes stay; with -o, curl starts the file afresh each attempt.
# Retries follow curl's rules: --retry N retries a transient error (408, 429,
# 5xx) up to N times, and anything else only with --retry-all-errors, so a 403
# without it fails at once (curl exits 22).
import json, os, sys
args = sys.argv[1:]
urls = json.load(open(os.environ["FAKE_URLS"]))
def log(line):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(line + "\n")
def attempts(url):
    if not os.path.exists(os.environ["FAKE_LOG"]):
        return 0
    return sum(line == "attempt " + url for line in open(os.environ["FAKE_LOG"]).read().splitlines())
flags, retry, out, write, url, i = set(), 0, None, None, None, 0
while i < len(args):
    a = args[i]
    if a in ("-fsSL", "-fsSLI", "--retry-all-errors"):
        flags.add(a); i += 1
    elif a == "--retry":
        retry = int(args[i + 1]); i += 2
    elif a == "-o":
        out = args[i + 1]; i += 2
    elif a == "-w" and args[i + 1] == "%{url_effective}":
        write = args[i + 1]; i += 2
    elif a.startswith("-"):
        sys.exit("curl: option " + a + ": is unknown\ncurl: try 'curl --help' for more information")
    elif url is None:
        url = a; i += 1
    else:
        sys.exit("curl: fake: a second URL: " + a)
if url is None or not flags & {"-fsSL", "-fsSLI"}:
    sys.exit("curl: fake: option not expected: " + " ".join(args))
head = "-fsSLI" in flags
if head and (out != "/dev/null" or write is None):
    sys.exit("curl: fake: option not expected: " + " ".join(args))
key = ("redirect " + url) if head else url
for tries in range(retry + 1):
    n = attempts(url)
    log("attempt " + url)
    statuses = urls.get("status " + url, [])
    status = statuses[n] if n < len(statuses) else (200 if key in urls else 404)
    if status == 200:
        break
    if status == "partial":
        if out is not None:
            open(out, "w").write(urls["partial " + url])
        else:
            sys.stdout.write(urls["partial " + url]); sys.stdout.flush()
        if tries == retry or "--retry-all-errors" not in flags:
            sys.exit("curl: (56) Recv failure: Connection reset by peer")
        continue
    transient = status in (408, 429, 500, 502, 503, 504)
    if tries == retry or not (transient or "--retry-all-errors" in flags):
        sys.exit("curl: (22) The requested URL returned error: " + str(status))
if head:
    log("head " + url)
    sys.stdout.write(urls[key])
    sys.exit(0)
log("get " + url)
if out is not None:
    open(out, "w").write(urls[url])
    sys.exit(0)
# Like curl: a reader that closes the pipe early fails the transfer (23).
try:
    sys.stdout.write(urls[url])
    sys.stdout.flush()
except BrokenPipeError:
    sys.stderr.write("curl: (23) Failure writing output to destination\n")
    os._exit(23)
sys.exit(0)
'''

FAKE_BREW = r'''#!/usr/bin/env python3
import json, os, re, sys
args = sys.argv[1:]
data = json.load(open(os.environ["FAKE_BREW_DATA"]))
def log(line):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(line + "\n")
if args == ["shellenv"]:
    # What Homebrew prints, with this fake's own directory for its prefix.
    log("brew shellenv")
    print('export PATH="' + os.path.dirname(os.path.abspath(sys.argv[0])) + ':$PATH"'); sys.exit(0)
if args == ["update", "--quiet"]:
    log("brew update"); sys.exit(0)
if len(args) == 2 and args[0] == "tap":
    log("tap " + args[1]); sys.exit(0)
if len(args) == 3 and args[:2] == ["trust", "--tap"]:
    log("trust " + args[2]); sys.exit(0)
if args[:3] == ["bundle", "list", "--formula"] and len(args) == 4 and args[3].startswith("--file="):
    for line in open(args[3][len("--file="):]):
        m = re.match(r'brew "([^"]+)"(.*)', line)
        if m and "OS.mac?" not in m.group(2):
            print(m.group(1))
    sys.exit(0)
if args[:3] == ["deps", "--union", "--full-name"] and len(args) > 3:
    deps = set()
    for name in args[3:]:
        if name not in data:
            sys.exit("Error: No available formula with the name \"" + name + "\".")
        deps.update(data[name]["deps"])
    print("\n".join(sorted(deps)))
    sys.exit(0)
if args[:3] == ["info", "--json=v2", "--formula"] and len(args) > 3:
    out = []
    for name in args[3:]:
        if name not in data:
            sys.exit("Error: No available formula with the name \"" + name + "\".")
        out.append({"full_name": name, "versions": {"stable": data[name]["version"]}, "revision": data[name].get("revision", 0)})
    print(json.dumps({"formulae": out, "casks": []}))
    sys.exit(0)
sys.exit("Error: Unknown command: brew " + " ".join(args))
'''

# Real channel manifests run to megabytes past the version line, which is what
# exposed a reader that stops early (the fake curl then fails, as curl does).
RUST_MANIFEST = ('[pkg.cargo]\nversion = "0.100.0 (abc 2026-10-01)"\n\n[pkg.rust]\nversion = "1.99.1 (58cf8f9c3 2026-10-13)"\n'
                 + '[pkg.rust.target.x86_64-unknown-linux-gnu]\nurl = "https://static.rust-lang.org/x"\n' * 20000)
RUST_191_MANIFEST = '[pkg.rust]\nversion = "1.91.1 (aaaaaaaaa 2025-11-10)"\n'
TERRAFORM_INDEX = json.dumps({"name": "terraform", "versions": {
    v: {} for v in ("1.14.2", "1.14.9", "1.17.0", "1.17.1", "1.18.0-beta1", "1.9.8")
}})

APT_TODAY = (
    "sudo (1.9.15p5-3ubuntu5.24.04.1 Ubuntu:24.04/noble-updates [amd64])\n"
    "libsqlite3-0 [3.45.1-1ubuntu2.5] (3.45.1-1ubuntu2.9 Ubuntu:24.04/noble-updates [amd64])\n"
    "cmake (3.28.3-1build7 Ubuntu:24.04/noble [amd64])\n"
    "ca-certificates [20240203] (20260816ubuntu0.24.04.2 Ubuntu:24.04/noble-updates, Ubuntu:24.04/noble-security [all])\n"
)
APT_LINES = [
    "apt ca-certificates 20260816ubuntu0.24.04.2",
    "apt cmake 3.28.3-1build7",
    "apt libsqlite3-0 3.45.1-1ubuntu2.9",
    "apt sudo 1.9.15p5-3ubuntu5.24.04.1",
]


def executable(path: Path, text: str):
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def digest_of(ref: str, salt: str = "") -> str:
    return "sha256:" + hashlib.sha256((ref + salt).encode()).hexdigest()


class ResolveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # bake --print is the real one. A session has no docker (Makefile.md,
        # cloud-test); the pull request check runs these, and there a missing
        # buildx fails, as in test_bake.
        if not HAVE_BUILDX:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                raise AssertionError("needs docker buildx for bake --print, and this CI runner has none")
            raise unittest.SkipTest("needs docker buildx for bake --print")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        for name in ("images/cloud", "images/toolsets", "infra/gcp", "scripts/cloud", "hooks/gcp"):
            shutil.copytree(REPO / name, self.repo / name)
        self.locks = self.tmp / "locks"
        self.locks.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        executable(self.bin / "docker", FAKE_DOCKER)
        executable(self.bin / "curl", FAKE_CURL)
        executable(self.bin / "brew", FAKE_BREW)
        self.log = self.tmp / "log"
        self.apt = self.tmp / "apt.txt"
        self.apt.write_text(APT_TODAY)
        self.apt_snapshots = {}
        self.apt_installed = {}
        self.urls = {
            "https://downloads.claude.ai/claude-code-releases/latest": "2.1.319",
            "https://downloads.claude.ai/claude-code-releases/stable": "2.1.311",
            "https://static.rust-lang.org/dist/channel-rust-stable.toml": RUST_MANIFEST,
            "https://static.rust-lang.org/dist/channel-rust-1.91.toml": RUST_191_MANIFEST,
            "https://releases.hashicorp.com/terraform/index.json": TERRAFORM_INDEX,
            "redirect https://github.com/terraform-linters/tflint/releases/latest":
                "https://github.com/terraform-linters/tflint/releases/tag/v0.65.0",
            "redirect https://github.com/VirtualGL/virtualgl/releases/latest":
                "https://github.com/VirtualGL/virtualgl/releases/tag/3.1.5",
            "redirect https://github.com/colmap/colmap/releases/latest":
                "https://github.com/colmap/colmap/releases/tag/4.2.1",
            "redirect https://github.com/harry7557558/spirula-studio/releases/latest":
                "https://github.com/harry7557558/spirula-studio/releases/tag/v2026.12.15",
            # blender.org's index pages: the newest series, then its newest Linux build.
            "https://download.blender.org/release/":
                '<a href="Blender5.2/">Blender5.2/</a>\n<a href="Blender5.3/">Blender5.3/</a>\n'
                '<a href="Blender5.10/">Blender5.10/</a>\n',
            "https://download.blender.org/release/Blender5.10/":
                '<a href="blender-5.10.0-linux-x64.tar.xz">x</a>\n<a href="blender-5.10.1-linux-x64.tar.xz">x</a>\n'
                '<a href="blender-5.10.1-windows-x64.zip">x</a>\n<a href="blender-5.10.1.sha256">x</a>\n',
        }
        # Every formula the real Brewfiles name for linux, gis and linux-gpu, plus
        # dependencies; a formula missing here fails the way brew does.
        brew = {}
        for brewfile in (self.repo / "images/toolsets").glob("*/Brewfile"):
            for line in brewfile.read_text().splitlines():
                if line.startswith('brew "') and "OS.mac?" not in line:
                    brew[line.split('"')[1]] = {"version": "1.0", "deps": []}
        brew["go"] = {"version": "1.27.3", "deps": []}
        brew["node"] = {"version": "26.1.0", "deps": ["openssl@3", "icu4c@77"]}
        brew["python"] = {"version": "3.14.0", "revision": 1, "deps": ["openssl@3"]}
        brew["openssl@3"] = {"version": "3.6.0", "deps": []}
        brew["icu4c@77"] = {"version": "77.1", "deps": []}
        self.brew = brew

    def run_lock(self, *args, **env):
        (self.tmp / "urls.json").write_text(json.dumps(self.urls))
        (self.tmp / "brew.json").write_text(json.dumps(self.brew))
        settings = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            **docker_env(self.tmp),
            "REAL_DOCKER": REAL_DOCKER,
            "FAKE_LOG": str(self.log),
            "FAKE_APT": str(self.apt),
            "FAKE_APT_SNAPSHOTS": json.dumps(self.apt_snapshots),
            "FAKE_APT_INSTALLED": json.dumps(self.apt_installed),
            "FAKE_URLS": str(self.tmp / "urls.json"),
            "FAKE_BREW_DATA": str(self.tmp / "brew.json"),
            "LOCK_DIR": str(self.locks),
            "LOCK_NOW": "20261106T220000Z",
            "LOCK_REGISTRY_WAITS": "0 0 0",
        }
        settings.update(env)
        return subprocess.run(
            ["bash", str(self.repo / "scripts/cloud/lock.sh"), *args],
            cwd=self.repo, env=settings, capture_output=True, text=True, timeout=60,
        )

    def resolve(self, type_="linux", **env):
        result = self.run_lock("resolve", type_, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_a_brew_on_path_is_used_where_it_is(self):
        self.resolve()
        self.assertNotIn("brew shellenv", self.log.read_text().splitlines())

    def test_a_brew_off_path_is_found_where_homebrew_installs(self):
        # A hosted runner has Homebrew installed but not on PATH, and no workflow
        # puts it there (r5.f16): prepare_brew does. PATH is the fakes and the
        # system's, which have no brew.
        system = "/usr/bin:/bin"
        if shutil.which("brew", path=system):
            self.skipTest("this system has a brew of its own in " + system)
        installed = self.tmp / "linuxbrew/bin"
        installed.mkdir(parents=True)
        shutil.move(self.bin / "brew", installed / "brew")
        lock = self.resolve(PATH=f"{self.bin}:{system}", AGENT_BREW=str(installed / "brew"))
        self.assertIn("brew go 1.27.3", lock)
        self.assertIn("brew shellenv", self.log.read_text().splitlines())

    def test_no_brew_anywhere_fails_before_anything_resolves(self):
        system = "/usr/bin:/bin"
        if shutil.which("brew", path=system):
            self.skipTest("this system has a brew of its own in " + system)
        (self.bin / "brew").unlink()
        missing = self.tmp / "nowhere/brew"
        result = self.run_lock("resolve", "linux", PATH=f"{self.bin}:{system}", AGENT_BREW=str(missing))
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"lock: no brew on PATH or at {missing}", result.stderr)

    def entries(self, lock):
        return [line for line in lock.splitlines() if not line.startswith("#")]

    def write_lock(self, type_, text):
        (self.locks / type_).mkdir(exist_ok=True)
        (self.locks / type_ / "versions.lock").write_text(text)

    def edit(self, name, old, new):
        path = self.repo / name
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def test_linux_resolves_every_dependency(self):
        lock = self.resolve()
        self.assertTrue(lock.startswith(f"# {self.locks}/linux/versions.lock: what agent-linux is built from"))
        entries = self.entries(lock)
        self.assertEqual(entries, sorted(entries, key=lambda line: line.encode()))
        ubuntu = "mirror.gcr.io/library/ubuntu:24.04"
        for line in [
            f"base - {ubuntu}@{digest_of(ubuntu)}",
            "apt-snapshot - 20261106T220000Z",
            "claude - 2.1.319",
            "rust - 1.99.1",
            "terraform - 1.17.1",
            "release tflint v0.65.0",
            "brew go 1.27.3",
            "brew python 3.14.0_1",
            "brew openssl@3 3.6.0",
            "brew lolay/tap/nowline 1.0",
            *APT_LINES,
        ]:
            self.assertIn(line, entries)
        self.assertFalse([line for line in entries if line.startswith(("pinned", "apt-floating"))])
        self.assertNotIn("release virtualgl", lock)
        self.assertNotIn("brew git", lock, "a Brewfile's `if OS.mac?` line is left out on Linux")

    def test_apt_resolves_the_base_list_and_every_toolsets_in_the_locked_base(self):
        self.resolve()
        apt = next(line for line in self.log.read_text().splitlines() if line.startswith("apt "))
        ubuntu = "mirror.gcr.io/library/ubuntu:24.04"
        self.assertTrue(apt.startswith(f"apt {ubuntu}@{digest_of(ubuntu)} sudo ca-certificates curl "), apt)
        self.assertIn(" openjdk-21-jdk-headless ", apt)
        self.assertIn(" xvfb ", apt)

    def test_apt_resolves_with_the_build_apt_bootstrap(self):
        # The container runs the build's own sequence (apt-prepare.sh, which
        # installs apt-build.conf: a part of the archive that fails to download
        # fails the resolve, not lock older versions resolved without it), with
        # what it reads beside it, and no snapshot: the resolve picks that.
        self.resolve()
        log = self.log.read_text().splitlines()
        for source, target in (("images/cloud/base/apt-prepare.sh", "/tmp/apt-prepare.sh"),
                               ("images/cloud/base/apt-build.conf", "/tmp/apt-build.conf"),
                               ("images/cloud/base/apt-pins.sh", "/tmp/apt-pins.sh"),
                               ("images/toolsets/install-toolset.sh", "/tmp/install-toolset.sh")):
            self.assertIn(f"mount type=bind,source={self.repo / source},target={target},readonly", log)
        self.assertFalse([line for line in log if line.startswith(("env APT_CONFIG=", "env APT_SNAPSHOT="))], log)
        conf = self.repo / "images/cloud/base/apt-build.conf"
        self.assertIn('\nAPT::Update::Error-Mode "any";\n', conf.read_text())

    def test_taps_are_trusted_before_resolving(self):
        self.resolve()
        log = self.log.read_text().splitlines()
        self.assertLess(log.index("tap lolay/tap"), log.index("trust lolay/tap"))

    def test_gpu_type_takes_the_cuda_base_and_virtualgl(self):
        entries = self.entries(self.resolve("linux-gpu"))
        cuda = "mirror.gcr.io/nvidia/cuda:13.0.3-devel-ubuntu24.04"
        self.assertIn(f"base - {cuda}@{digest_of(cuda)}", entries)
        self.assertIn("release virtualgl 3.1.5", entries)
        self.assertIn("release spirula v2026.12.15", entries)

    def test_3d_gpu_takes_colmap_and_the_newest_blender(self):
        # Blender's series sort as versions (5.10 after 5.3), not as text.
        entries = self.entries(self.resolve("3d-gpu"))
        for line in ("release colmap 4.2.1", "release blender 5.10.1", "release virtualgl 3.1.5",
                     "release spirula v2026.12.15"):
            self.assertIn(line, entries)
        self.assertFalse([line for line in entries if line.startswith(("rust ", "terraform "))])

    def test_3d_gpu_resolves_its_builder_packages(self):
        # COLMAP's build list is locked with the rest, so the libraries the image
        # keeps at those versions move the snapshot and take pins (r4.f10).
        self.edit("images/toolsets/3d/build-packages.txt", "libceres-dev\n", "libceres-dev=2.2.0+dfsg-4.1ubuntu1\n")
        self.apt.write_text(APT_TODAY + "libceres-dev (2.2.0+dfsg-4.1ubuntu1 Ubuntu:24.04/noble [amd64])\n")
        entries = self.entries(self.resolve("3d-gpu"))
        apt = next(line for line in self.log.read_text().splitlines() if line.startswith("apt "))
        self.assertIn(" libopenimageio-dev ", apt)
        self.assertIn(" libceres-dev=2.2.0+dfsg-4.1ubuntu1", apt)
        self.assertIn("pinned apt/libceres-dev -", entries)

    def test_gis_has_no_rust_or_terraform(self):
        lock = self.resolve("gis")
        self.assertNotIn("\nrust ", lock)
        self.assertNotIn("\nterraform ", lock)
        self.assertNotIn("tflint", lock)

    def test_snapshot_stays_when_apt_resolves_what_the_lock_has(self):
        first = self.resolve()
        self.write_lock("linux", first.replace("20261106T220000Z", "20261101T000000Z"))
        again = self.resolve(LOCK_NOW="20261107T000000Z")
        self.assertIn("apt-snapshot - 20261101T000000Z", again)

    def test_snapshot_moves_when_apt_moved(self):
        self.write_lock("linux", self.resolve().replace("20261106T220000Z", "20261101T000000Z"))
        self.apt.write_text(APT_TODAY.replace("3.45.1-1ubuntu2.9", "3.45.1-1ubuntu2.10"))
        again = self.resolve(LOCK_NOW="20261107T000000Z")
        self.assertIn("apt-snapshot - 20261107T000000Z", again)
        self.assertIn("apt libsqlite3-0 3.45.1-1ubuntu2.10", again)

    def test_snapshot_moves_when_the_base_moved(self):
        self.write_lock("linux", self.resolve().replace("20261106T220000Z", "20261101T000000Z"))
        again = self.resolve(LOCK_NOW="20261107T000000Z", FAKE_DIGEST_SALT="new")
        self.assertIn("apt-snapshot - 20261107T000000Z", again)

    def test_a_source_with_no_snapshot_is_floating(self):
        self.apt.write_text(APT_TODAY + "libnvjitlink-13-0 (13.0.88-1 cuda-ubuntu2404-x86_64 [amd64])\n")
        entries = self.entries(self.resolve())
        self.assertIn("apt-floating libnvjitlink-13-0 13.0.88-1", entries)

    def test_a_pinned_rust_skips_the_channel(self):
        self.edit("images/toolsets/rust/install.sh", 'toolchain="${RUST_TOOLCHAIN:-stable}"',
                  'toolchain="${RUST_TOOLCHAIN:-1.91.0}" # pinned: https://github.com/rust-lang/rust/issues/1')
        entries = self.entries(self.resolve())
        self.assertIn("rust - 1.91.0", entries)
        self.assertIn("pinned rust https://github.com/rust-lang/rust/issues/1", entries)
        self.assertNotIn("channel-rust", self.log.read_text())

    def test_a_minor_line_takes_its_newest_patch(self):
        self.edit("images/toolsets/rust/install.sh", "${RUST_TOOLCHAIN:-stable}", "${RUST_TOOLCHAIN:-1.91}")
        entries = self.entries(self.resolve())
        self.assertIn("rust - 1.91.1", entries)
        self.assertIn("pinned rust -", entries)

    def test_terraform_constraint_takes_the_newest_stable_on_its_line(self):
        # ~> x.y.z holds the x.y line; TerraformTests covers each form of ~>.
        self.edit("images/toolsets/terraform/install.sh", "${TERRAFORM_VERSION:-latest}", "${TERRAFORM_VERSION:-~> 1.14.0}")
        entries = self.entries(self.resolve())
        self.assertIn("terraform - 1.14.9", entries)
        self.assertIn("pinned terraform -", entries)

    def test_a_pinned_terraform_names_its_issue(self):
        self.edit("images/toolsets/terraform/install.sh", 'terraform="${TERRAFORM_VERSION:-latest}"',
                  'terraform="${TERRAFORM_VERSION:-1.14.2}" # pinned: https://github.com/hashicorp/terraform/issues/3')
        entries = self.entries(self.resolve())
        self.assertIn("terraform - 1.14.2", entries)
        self.assertIn("pinned terraform https://github.com/hashicorp/terraform/issues/3", entries)
        self.assertNotIn("releases.hashicorp.com", self.log.read_text())

    def test_a_pinned_release_tool_skips_its_source_and_names_its_issue(self):
        # The pin's note on the line above the constraint, which pin_note reads too.
        self.edit("images/toolsets/3d/build-colmap.sh", 'version="${COLMAP_VERSION:-latest}"',
                  '# pinned: https://github.com/colmap/colmap/issues/7\nversion="${COLMAP_VERSION:-3.12.0}"')
        entries = self.entries(self.resolve("3d-gpu"))
        self.assertIn("release colmap 3.12.0", entries)
        self.assertIn("pinned colmap https://github.com/colmap/colmap/issues/7", entries)
        self.assertNotIn("github.com/colmap/colmap/releases/latest", self.log.read_text())
        self.assertIn("release blender 5.10.1", entries)

    def test_a_pinned_claude_skips_the_channel(self):
        self.edit("images/cloud/docker-bake.hcl", 'default = "latest"', 'default = "2.1.300"')
        entries = self.entries(self.resolve())
        self.assertIn("claude - 2.1.300", entries)
        self.assertIn("pinned claude -", entries)
        self.assertNotIn("claude-code-releases", self.log.read_text())

    def test_a_claude_pin_names_its_issue_anywhere_in_its_variable_block(self):
        # gcp.md: the note goes where the dependency is declared, which for Claude
        # is the `default` inside `variable "CLAUDE_VERSION"` (r3.f16).
        issue = "https://github.com/anthropics/claude-code/issues/9"
        for old, new in (('default = "latest"', f'default = "2.1.300" # pinned: {issue}'),
                         ('variable "CLAUDE_VERSION" {', f'# pinned: {issue}\nvariable "CLAUDE_VERSION" {{'),
                         ('variable "CLAUDE_VERSION" {', f'variable "CLAUDE_VERSION" {{ # pinned: {issue}')):
            with self.subTest(new):
                bake = self.repo / "images/cloud/docker-bake.hcl"
                saved = bake.read_text()
                try:
                    self.edit("images/cloud/docker-bake.hcl", old, new)
                    if "2.1.300" not in new:
                        self.edit("images/cloud/docker-bake.hcl", 'default = "latest"', 'default = "2.1.300"')
                    entries = self.entries(self.resolve())
                finally:
                    bake.write_text(saved)
                self.assertIn("claude - 2.1.300", entries)
                self.assertIn(f"pinned claude {issue}", entries)

    def test_a_claude_pin_past_a_nested_block_names_its_issue(self):
        # Braces in a string or a comment aren't the block's (Copilot, #132).
        issue = "https://github.com/anthropics/claude-code/issues/9"
        validation = ('\n  validation {\n    condition = CLAUDE_VERSION != "}"\n'
                      '    error_message = "no } here {"\n  }')
        for opener in ("{ # the installer's version", "{ // the installer's version",
                       "{ /* the installer's version */"):
            with self.subTest(opener):
                bake = self.repo / "images/cloud/docker-bake.hcl"
                saved = bake.read_text()
                try:
                    self.edit("images/cloud/docker-bake.hcl", 'variable "CLAUDE_VERSION" {',
                              f'variable "CLAUDE_VERSION" {opener}{validation}')
                    self.edit("images/cloud/docker-bake.hcl", 'default = "latest"',
                              f'default = "2.1.300" # pinned: {issue}')
                    entries = self.entries(self.resolve())
                finally:
                    bake.write_text(saved)
                self.assertIn("claude - 2.1.300", entries)
                self.assertIn(f"pinned claude {issue}", entries)

    def test_a_note_past_the_variable_block_is_not_its_pin(self):
        self.edit("images/cloud/docker-bake.hcl", 'default = "latest"', 'default = "2.1.300"')
        self.edit("images/cloud/docker-bake.hcl", 'variable "COMMIT" {',
                  '# pinned: https://github.com/anthropics/claude-code/issues/9\nvariable "COMMIT" {')
        self.assertIn("pinned claude -", self.entries(self.resolve()))

    def test_claude_version_in_the_environment_doesnt_reach_the_lock(self):
        # bake.sh and the Makefile export CLAUDE_VERSION; the lock reads the
        # bake file's own default, as the watch on main does.
        entries = self.entries(self.resolve(CLAUDE_VERSION="2.1.999"))
        self.assertIn("claude - 2.1.319", entries)
        self.assertNotIn("pinned claude -", entries)

    def set_default(self, variable, value):
        path = self.repo / "images/cloud/docker-bake.hcl"
        text, count = re.subn(rf'(variable "{variable}" {{.*?\n  default = )"[^"]*"', rf'\g<1>"{value}"',
                              path.read_text(), count=1, flags=re.DOTALL)
        self.assertEqual(count, 1, variable)
        path.write_text(text)

    def test_the_orchestrator_takes_the_newest_claude_whatever_the_runner_pin(self):
        # A pin holds the runner types only (r3.f22): not the bake file's
        # CLAUDE_VERSION default, nor one in the environment, reaches it.
        self.set_default("CLAUDE_VERSION", "2.1.317")
        result = self.run_lock("orchestrator-claude", CLAUDE_VERSION="2.1.999")
        self.assertEqual((result.returncode, result.stdout), (0, "2.1.319\n"), result.stderr)
        self.assertIn("claude - 2.1.317", self.entries(self.resolve()))

    def test_the_orchestrator_claude_reads_its_own_variable(self):
        self.set_default("ORCHESTRATOR_CLAUDE_VERSION", "stable")
        result = self.run_lock("orchestrator-claude", ORCHESTRATOR_CLAUDE_VERSION="2.1.999")
        self.assertEqual((result.returncode, result.stdout), (0, "2.1.311\n"), result.stderr)
        self.set_default("ORCHESTRATOR_CLAUDE_VERSION", "2.1.300")
        self.log.unlink(missing_ok=True)
        result = self.run_lock("orchestrator-claude")
        self.assertEqual((result.returncode, result.stdout), (0, "2.1.300\n"), result.stderr)
        self.assertNotIn("claude-code-releases", self.log.read_text() if self.log.exists() else "")

    def test_the_orchestrator_claude_fails_when_the_channel_does(self):
        self.urls["https://downloads.claude.ai/claude-code-releases/latest"] = "<html>"
        result = self.run_lock("orchestrator-claude")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("Claude Code's latest channel gave '<html>'", result.stderr)

    def test_a_pinned_base_keeps_its_digest(self):
        pinned = "mirror.gcr.io/library/ubuntu:24.04@sha256:" + "a" * 64
        self.edit("images/cloud/docker-bake.hcl", 'BASE_IMAGE = "mirror.gcr.io/library/ubuntu:24.04"',
                  f'BASE_IMAGE = "{pinned}"')
        entries = self.entries(self.resolve())
        self.assertIn(f"base - {pinned}", entries)
        self.assertIn("pinned base -", entries)

    def test_an_apt_pin_is_listed(self):
        self.edit("images/toolsets/native/packages.txt", "cmake\n", "cmake=3.28.3-1build7\n")
        entries = self.entries(self.resolve())
        self.assertIn("pinned apt/cmake -", entries)
        # With no snapshot on the pin, it resolves against today's archive alone.
        self.assertFalse([line for line in entries if line.startswith("apt-pin-snapshot ")])
        self.assertIn("env APT_PINS=", self.log.read_text().splitlines())

    ISSUE = "https://github.com/lolay/agent-images/issues/117"

    def test_an_apt_pin_names_its_issue(self):
        self.edit("images/toolsets/native/packages.txt", "cmake\n", f"cmake=3.28.3-1build7  # pinned: {self.ISSUE}\n")
        entries = self.entries(self.resolve())
        self.assertIn(f"pinned apt/cmake {self.ISSUE}", entries)
        self.assertNotIn("pinned apt/cmake -", entries)

    def test_an_apt_pin_with_a_snapshot_names_its_issue_not_the_snapshot(self):
        self.pin_openssl(f"  # pinned: {self.ISSUE} snapshot={self.JANUARY}")
        entries = self.entries(self.resolve())
        self.assertIn(f"pinned apt/openssl {self.ISSUE}", entries)
        self.assertIn(f"apt-pin-snapshot openssl 3.0.13-0ubuntu3.6@{self.JANUARY}", entries)

    def test_an_apt_pin_with_a_snapshot_and_no_issue_stays_unnamed(self):
        self.pin_openssl(f"  # pinned: snapshot={self.JANUARY}")
        self.assertIn("pinned apt/openssl -", self.entries(self.resolve()))

    def pin_curl_from_january(self):
        self.apt_snapshots = {self.JANUARY: ["curl (8.5.0-2ubuntu10.1 Ubuntu:24.04/noble-updates [amd64])"]}

    def test_the_same_apt_pin_in_two_lists_names_its_issue_once(self):
        self.pin_curl_from_january()
        pin = f"curl=8.5.0-2ubuntu10.1 # pinned: {self.ISSUE} snapshot={self.JANUARY}\n"
        self.edit("images/cloud/base/packages.txt", "curl\n", pin)
        self.edit("images/toolsets/core/packages.txt", "curl\n", pin)
        entries = self.entries(self.resolve())
        self.assertEqual([line for line in entries if line.startswith("pinned apt/curl")],
                         [f"pinned apt/curl {self.ISSUE}"])

    def test_an_apt_pin_with_an_issue_in_one_list_and_none_in_the_other_names_the_issue(self):
        self.pin_curl_from_january()
        self.edit("images/cloud/base/packages.txt", "curl\n", f"curl=8.5.0-2ubuntu10.1 # pinned: snapshot={self.JANUARY}\n")
        self.edit("images/toolsets/core/packages.txt", "curl\n",
                  f"curl=8.5.0-2ubuntu10.1 # pinned: {self.ISSUE} snapshot={self.JANUARY}\n")
        entries = self.entries(self.resolve())
        self.assertEqual([line for line in entries if line.startswith("pinned apt/curl")],
                         [f"pinned apt/curl {self.ISSUE}"])

    def test_an_apt_pin_naming_two_issues_fails(self):
        self.pin_curl_from_january()
        self.edit("images/cloud/base/packages.txt", "curl\n",
                  f"curl=8.5.0-2ubuntu10.1 # pinned: https://x/1 snapshot={self.JANUARY}\n")
        self.edit("images/toolsets/core/packages.txt", "curl\n",
                  f"curl=8.5.0-2ubuntu10.1 # pinned: https://x/2 snapshot={self.JANUARY}\n")
        result = self.run_lock("resolve", "linux")
        self.assertEqual(result.returncode, 1)
        self.assertIn("apt/curl's pin names two issues", result.stderr)

    # Ubuntu replaced openssl 3.0.13-0ubuntu3.6 in noble-updates: today's index
    # (and a newer snapshot's) lists only 3.0.13-0ubuntu3.16, the January
    # snapshot still 3.0.13-0ubuntu3.6 (snapshot.ubuntu.com, checked 2026-11-15).
    OPENSSL_TODAY = "openssl (3.0.13-0ubuntu3.16 Ubuntu:24.04/noble-updates [amd64])\n"
    OPENSSL_PINNED = "openssl (3.0.13-0ubuntu3.6 Ubuntu:24.04/noble-updates [amd64])"
    JANUARY = "20260101T000000Z"

    def pin_openssl(self, comment):
        self.apt.write_text(APT_TODAY + self.OPENSSL_TODAY)
        self.apt_snapshots = {self.JANUARY: [self.OPENSSL_PINNED]}
        self.edit("images/toolsets/core/packages.txt", "git\n", f"git\nopenssl=3.0.13-0ubuntu3.6{comment}\n")

    def test_a_pin_to_a_replaced_version_resolves_from_its_snapshot(self):
        self.pin_openssl(f"  # pinned: https://github.com/lolay/agent-images/issues/1 snapshot={self.JANUARY}")
        entries = self.entries(self.resolve())
        self.assertIn("apt openssl 3.0.13-0ubuntu3.6", entries)
        self.assertIn(f"apt-pin-snapshot openssl 3.0.13-0ubuntu3.6@{self.JANUARY}", entries)
        self.assertIn("pinned apt/openssl https://github.com/lolay/agent-images/issues/1", entries)
        self.assertIn("apt-snapshot - 20261106T220000Z", entries, "the type's own snapshot still moves")
        log = self.log.read_text().splitlines()
        self.assertIn(f"env APT_PINS=openssl=3.0.13-0ubuntu3.6@{self.JANUARY}", log)
        helper = self.repo / "images/cloud/base/apt-pins.sh"
        self.assertIn(f"mount type=bind,source={helper},target=/tmp/apt-pins.sh,readonly", log)

    def test_two_pins_from_one_snapshot_are_one_list(self):
        self.pin_openssl(f" # pinned: - snapshot={self.JANUARY}")
        self.apt_snapshots[self.JANUARY].append("libssl3t64 (3.0.13-0ubuntu3.6 Ubuntu:24.04/noble-updates [amd64])")
        self.edit("images/toolsets/core/packages.txt", "git\n",
                  f"git\nlibssl3t64=3.0.13-0ubuntu3.6 # pinned: - snapshot={self.JANUARY}\n")
        entries = self.entries(self.resolve())
        self.assertIn("apt libssl3t64 3.0.13-0ubuntu3.6", entries)
        self.assertIn(f"apt-pin-snapshot libssl3t64 3.0.13-0ubuntu3.6@{self.JANUARY}", entries)
        self.assertIn(f"env APT_PINS=libssl3t64=3.0.13-0ubuntu3.6@{self.JANUARY} "
                      f"openssl=3.0.13-0ubuntu3.6@{self.JANUARY}", self.log.read_text().splitlines())

    def test_a_pin_the_base_already_has_still_reaches_the_build(self):
        # apt installs nothing for a version the base image has, so the lock has
        # no apt line for it; the pin line alone carries it to bake-args.
        self.pin_openssl(f" # pinned: - snapshot={self.JANUARY}")
        self.apt_installed = {"libssl3t64": "3.0.13-0ubuntu3.6"}
        self.edit("images/toolsets/core/packages.txt", "git\n",
                  f"git\nlibssl3t64=3.0.13-0ubuntu3.6 # pinned: - snapshot={self.JANUARY}\n")
        lock = self.resolve()
        entries = self.entries(lock)
        self.assertFalse([line for line in entries if line.startswith("apt libssl3t64 ")])
        self.assertIn(f"apt-pin-snapshot libssl3t64 3.0.13-0ubuntu3.6@{self.JANUARY}", entries)
        self.write_lock("linux", lock)
        result = self.run_lock("bake-args", "linux")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"*.args.APT_PINS=libssl3t64=3.0.13-0ubuntu3.6@{self.JANUARY} "
                      f"openssl=3.0.13-0ubuntu3.6@{self.JANUARY}", result.stdout.splitlines())

    def test_the_same_pin_in_two_lists_counts_once(self):
        # curl is in the base's list and core's; apt-pins.sh refuses a package
        # pinned twice, so identical pins reach it once.
        pin = f"curl=8.5.0-2ubuntu10.1 # pinned: - snapshot={self.JANUARY}\n"
        self.apt_snapshots = {self.JANUARY: ["curl (8.5.0-2ubuntu10.1 Ubuntu:24.04/noble-updates [amd64])"]}
        self.edit("images/cloud/base/packages.txt", "curl\n", pin)
        self.edit("images/toolsets/core/packages.txt", "curl\n", pin)
        entries = self.entries(self.resolve())
        self.assertEqual([line for line in entries if line.startswith("apt-pin-snapshot ")],
                         [f"apt-pin-snapshot curl 8.5.0-2ubuntu10.1@{self.JANUARY}"])
        self.assertIn(f"env APT_PINS=curl=8.5.0-2ubuntu10.1@{self.JANUARY}", self.log.read_text().splitlines())

    def test_a_pin_snapshot_newer_than_the_locked_one_moves_it(self):
        # The build refuses a pin snapshot newer than the type's: its whole index
        # is a source. So the old snapshot stays only if it's at least as new.
        self.pin_openssl(f" # pinned: - snapshot={self.JANUARY}")
        first = self.resolve()
        for locked, expected in (("20251201T000000Z", "20261107T000000Z"),
                                 (self.JANUARY, self.JANUARY),
                                 ("20260201T000000Z", "20260201T000000Z")):
            with self.subTest(locked):
                self.write_lock("linux", first.replace("apt-snapshot - 20261106T220000Z", f"apt-snapshot - {locked}"))
                again = self.resolve(LOCK_NOW="20261107T000000Z")
                self.assertIn(f"apt-snapshot - {expected}", self.entries(again))

    def test_a_pin_to_a_replaced_version_without_its_snapshot_fails(self):
        # The gap the snapshot closes: today's archive no longer has the version.
        self.pin_openssl("  # pinned: https://github.com/lolay/agent-images/issues/1")
        result = self.run_lock("resolve", "linux")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("E: Version '3.0.13-0ubuntu3.6' for 'openssl' was not found", result.stderr)

    def test_a_pin_from_a_snapshot_that_lacks_it_fails(self):
        self.pin_openssl(" # pinned: - snapshot=20261101T000000Z")
        self.apt_snapshots["20261101T000000Z"] = [self.OPENSSL_TODAY.strip()]
        result = self.run_lock("resolve", "linux")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("for 'openssl' was not found", result.stderr)

    def test_a_malformed_snapshot_pin_fails_before_apt(self):
        cases = {
            "no version": "git\nopenssl # pinned: - snapshot=20260101T000000Z\n",
            "not an id": "git\nopenssl=3.0.13-0ubuntu3.6 # pinned: - snapshot=january\n",
            "glued to the URL": "git\nopenssl=3.0.13-0ubuntu3.6 # pinned: https://x/1,snapshot=20260101T000000Z\n",
        }
        for name, line in cases.items():
            with self.subTest(name):
                path = self.repo / "images/toolsets/core/packages.txt"
                saved = path.read_text()
                self.log.unlink(missing_ok=True)
                self.edit("images/toolsets/core/packages.txt", "git\n", line)
                result = self.run_lock("resolve", "linux")
                path.write_text(saved)
                self.assertNotEqual(result.returncode, 0, name)
                self.assertEqual(result.stdout, "", name)
                self.assertIn("openssl", result.stderr, name)
                self.assertFalse(self.log.exists() and self.log_lines("apt "), f"{name}: apt ran")

    def test_failures_fail_the_resolve(self):
        cases = {
            "bad claude channel": ({"https://downloads.claude.ai/claude-code-releases/latest": "<html>"}, {}),
            "no claude channel": ({"https://downloads.claude.ai/claude-code-releases/latest": None}, {}),
            "no tflint release": ({"redirect https://github.com/terraform-linters/tflint/releases/latest": None}, {}),
            # A repo with no releases redirects /releases/latest to /releases.
            "tflint redirect to no tag": ({"redirect https://github.com/terraform-linters/tflint/releases/latest":
                                           "https://github.com/terraform-linters/tflint/releases"}, {}),
            "apt fails": ({}, {"FAKE_APT_FAIL": "1"}),
            "no base image": ({}, {"FAKE_MISSING_IMAGES": json.dumps(["mirror.gcr.io/library/ubuntu:24.04"])}),
        }
        for name, (urls, env) in cases.items():
            with self.subTest(name):
                saved = dict(self.urls)
                for url, body in urls.items():
                    if body is None:
                        self.urls.pop(url)
                    else:
                        self.urls[url] = body
                result = self.run_lock("resolve", "linux", **env)
                self.urls = saved
                self.assertNotEqual(result.returncode, 0, name)
                self.assertEqual(result.stdout, "", f"{name}: printed a partial lock")

    def log_lines(self, prefix):
        return [line for line in self.log.read_text().splitlines() if line.startswith(prefix)]

    def test_a_rate_limited_registry_is_retried(self):
        lock = self.resolve(FAKE_RATE_LIMITED="2")
        ubuntu = "mirror.gcr.io/library/ubuntu:24.04"
        self.assertIn(f"base - {ubuntu}@{digest_of(ubuntu)}", self.entries(lock))
        self.assertEqual(len(self.log_lines("rate-limited ")), 2)

    def test_a_registry_still_rate_limited_after_every_wait_fails(self):
        result = self.run_lock("resolve", "linux", FAKE_RATE_LIMITED="99", LOCK_REGISTRY_WAITS="0 0")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(len(self.log_lines("rate-limited ")), 3, "one read, then one after each wait")
        self.assertIn("429 Too Many Requests", result.stderr)
        self.assertIn("lock: couldn't read mirror.gcr.io/library/ubuntu:24.04's digest", result.stderr)

    def test_other_registry_failures_are_not_retried(self):
        result = self.run_lock("resolve", "linux",
                               FAKE_MISSING_IMAGES=json.dumps(["mirror.gcr.io/library/ubuntu:24.04"]))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(self.log_lines("missing ")), 1)
        self.assertIn("lock: couldn't read mirror.gcr.io/library/ubuntu:24.04's digest", result.stderr)

    def test_an_unknown_formula_fails(self):
        del self.brew["go"]
        result = self.run_lock("resolve", "linux")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_only_cloud_run_types(self):
        for type_ in ("android", "nope"):
            with self.subTest(type_):
                result = self.run_lock("resolve", type_)
                self.assertEqual(result.returncode, 1)
                self.assertIn("isn't a Cloud Run type", result.stderr)


# docker as it finds a CLI plugin: in <config>/cli-plugins or a directory
# config.json's cliPluginsExtraDirs names (where Homebrew's docker-buildx asks to
# be added), <config> being DOCKER_CONFIG or ~/.docker. Without the plugin,
# `docker buildx` fails as docker does. FAKE_DOCKER_LOG records the environment
# each call had.
FAKE_DOCKER_CLI = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if os.environ.get("FAKE_DOCKER_LOG"):
    with open(os.environ["FAKE_DOCKER_LOG"], "a") as f:
        f.write(json.dumps({"args": args, "HOME": os.environ.get("HOME"),
                            "DOCKER_CONFIG": os.environ.get("DOCKER_CONFIG")}) + "\n")
config = os.environ.get("DOCKER_CONFIG") or os.path.join(os.environ["HOME"], ".docker")
dirs = [os.path.join(config, "cli-plugins")]
if os.path.exists(os.path.join(config, "config.json")):
    dirs += json.load(open(os.path.join(config, "config.json"))).get("cliPluginsExtraDirs", [])
if args[:1] == ["buildx"]:
    if not any(os.access(os.path.join(d, "docker-buildx"), os.X_OK) for d in dirs):
        sys.exit("docker: unknown command: docker buildx\n\nRun 'docker --help' for more information")
    if args == ["buildx", "version"]:
        print("github.com/docker/buildx v0.29.1 fake"); sys.exit(0)
sys.exit("docker: fake: unexpected call: " + " ".join(args))
'''


class ResolveSkipTests(unittest.TestCase):
    """ResolveTests skip when the real docker's buildx doesn't work in the
    environment they give it, not merely when docker is missing, and give it
    the user's docker config so an installed buildx is found (r3.f18). Run
    against a fake docker, so no Docker is needed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        executable(self.bin / "docker", FAKE_DOCKER_CLI)
        self.home = self.tmp / "home"
        self.home.mkdir()

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("DOCKER_CONFIG", "GITHUB_ACTIONS")}
        return {**env, "PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.home), **extra}

    def plugin(self, directory: Path):
        executable(directory / "docker-buildx", "#!/bin/sh\nexit 0\n")

    def have_buildx(self, **extra):
        result = subprocess.run([sys.executable, "-c", "import test_lock; print(test_lock.HAVE_BUILDX)"],
                                cwd=Path(__file__).parent, env=self.env(**extra), capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_a_docker_without_buildx_skips_the_resolve_tests(self):
        result = subprocess.run([sys.executable, "-m", "unittest", "test_lock.ResolveTests"],
                                cwd=Path(__file__).parent, env=self.env(), capture_output=True, text=True,
                                timeout=300)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assertRegex(result.stderr, r"\nOK \(skipped=\d+\)\n")

    def test_buildx_in_the_docker_config_is_found(self):
        (self.home / ".docker/cli-plugins").mkdir(parents=True)
        self.plugin(self.home / ".docker/cli-plugins")
        self.assertEqual(self.have_buildx(), "True")

    def test_buildx_in_a_directory_the_config_names_is_found(self):
        # Homebrew's docker-buildx: the plugin stays in Homebrew's prefix, and
        # ~/.docker/config.json names that directory.
        (self.tmp / "brew/lib/docker/cli-plugins").mkdir(parents=True)
        self.plugin(self.tmp / "brew/lib/docker/cli-plugins")
        (self.home / ".docker").mkdir()
        (self.home / ".docker/config.json").write_text(
            json.dumps({"cliPluginsExtraDirs": [str(self.tmp / "brew/lib/docker/cli-plugins")]}))
        self.assertEqual(self.have_buildx(), "True")

    def test_buildx_in_docker_config_is_found(self):
        (self.tmp / "config/cli-plugins").mkdir(parents=True)
        self.plugin(self.tmp / "config/cli-plugins")
        self.assertEqual(self.have_buildx(DOCKER_CONFIG=str(self.tmp / "config")), "True")
        self.assertEqual(self.have_buildx(), "False")

    def test_resolve_runs_the_real_docker_with_the_docker_config(self):
        # lock.sh's bake --print reaches the real docker (REAL_DOCKER, here the
        # fake), which must see the config, not one in ResolveTests' scratch HOME.
        test = ResolveTests("test_linux_resolves_every_dependency")
        test.setUp()
        self.addCleanup(test.doCleanups)
        log = self.tmp / "docker.log"
        test.run_lock("resolve", "linux", REAL_DOCKER=str(self.bin / "docker"), FAKE_DOCKER_LOG=str(log))
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual(calls[0]["args"][:3], ["buildx", "bake", "-f"])
        self.assertEqual({call["DOCKER_CONFIG"] for call in calls}, {DOCKER_CONFIG})
        self.assertEqual({call["HOME"] for call in calls}, {str(test.tmp)})


class TerraformTests(unittest.TestCase):
    """resolve_terraform reads `~>` as HashiCorp and tenv do (r3.f8), since tenv
    installs the raw constraint where the lock doesn't reach: `~> x.y` is
    >= x.y.0 and < (x+1).0, `~> x.y.z` is >= x.y.z and < x.(y+1).0. lock.sh is
    sourced for the function, against the fake curl (no Docker needed)."""

    INDEX = json.dumps({"name": "terraform", "versions": {
        v: {} for v in ("1.9.8", "1.14.2", "1.14.9", "1.15.0-rc1", "1.17.1", "1.18.0-beta1", "2.0.0", "11.14.0")
    }})

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        for name in ("images/cloud", "images/toolsets", "infra/gcp", "scripts/cloud", "hooks/gcp"):
            shutil.copytree(REPO / name, self.repo / name)
        (self.tmp / "bin").mkdir()
        executable(self.tmp / "bin/curl", FAKE_CURL)
        (self.tmp / "urls.json").write_text(json.dumps({"https://releases.hashicorp.com/terraform/index.json": self.INDEX}))
        self.log = self.tmp / "log"
        self.install = self.repo / "images/toolsets/terraform/install.sh"
        self.saved = self.install.read_text()

    def resolve(self, constraint):
        old = 'terraform="${TERRAFORM_VERSION:-latest}"'
        self.assertIn(old, self.saved)
        self.install.write_text(self.saved.replace(old, f'terraform="${{TERRAFORM_VERSION:-{constraint}}}"', 1))
        self.log.unlink(missing_ok=True)
        result = subprocess.run(
            ["bash", "-c", "source scripts/cloud/lock.sh\nresolve_terraform"], cwd=self.repo,
            capture_output=True, text=True, timeout=30,
            env={**os.environ, "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}",
                 "FAKE_URLS": str(self.tmp / "urls.json"), "FAKE_LOG": str(self.log)})
        return result

    def resolved(self, constraint):
        result = self.resolve(constraint)
        self.assertEqual(result.returncode, 0, result.stderr)
        # The fake curl answered, not a real one further down PATH.
        self.assertIn("get https://releases.hashicorp.com/terraform/index.json", self.log.read_text())
        return result.stdout

    def test_a_minor_constraint_takes_the_newest_below_the_next_major(self):
        # Not 2.0.0 (the next major), 11.14.0 (which contains "1.14.") or a
        # pre-release.
        for constraint in ("~> 1.14", "~>1.14", "~>  1.9"):
            with self.subTest(constraint):
                self.assertEqual(self.resolved(constraint), "pinned terraform -\nterraform - 1.17.1\n")

    def test_a_patch_constraint_holds_its_minor_line(self):
        for constraint, version in (("~> 1.14.0", "1.14.9"), ("~> 1.14.2", "1.14.9"), ("~>1.14.9", "1.14.9"),
                                    ("~> 1.9.0", "1.9.8"), ("~> 11.14.0", "11.14.0")):
            with self.subTest(constraint):
                self.assertEqual(self.resolved(constraint), f"pinned terraform -\nterraform - {version}\n")

    def test_a_constraint_nothing_meets_fails(self):
        for constraint in ("~> 1.14.10", "~> 3.0", "~> 1.16.0"):
            with self.subTest(constraint):
                result = self.resolve(constraint)
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"lock: terraform: no release matches '{constraint}'", result.stderr)

    def test_latest_takes_the_newest_stable_and_is_no_pin(self):
        self.assertEqual(self.resolved("latest"), "terraform - 11.14.0\n")

    def test_an_exact_version_is_a_pin_read_without_the_index(self):
        result = self.resolve("1.14.2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "terraform - 1.14.2\npinned terraform -\n")
        self.assertFalse(self.log.exists())

    def test_any_other_constraint_fails(self):
        for constraint in (">= 1.14", "~> 1", "1.14", "~> 1.14.x"):
            with self.subTest(constraint):
                result = self.resolve(constraint)
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"lock: terraform: can't resolve '{constraint}'", result.stderr)


BLENDER = "https://download.blender.org/release"
BLENDER_MIRROR = "https://mirrors.ocf.berkeley.edu/blender/release"
BLENDER_SH = REPO / "images/toolsets/3d/blender.sh"


class BlenderTests(unittest.TestCase):
    """images/toolsets/3d/blender.sh, which lock.sh and the 3d toolset both read
    Blender through, against a fake curl that refuses the way blender.org did
    (lock-watch run 43715897836: a 403 that curl's --retry leaves alone)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "bin").mkdir()
        executable(self.tmp / "bin/curl", FAKE_CURL)
        self.log = self.tmp / "log"
        self.urls = {}
        for source in (BLENDER, BLENDER_MIRROR):
            self.urls.update({
                f"{source}/": '<a href="Blender5.3/">Blender5.3/</a>\n<a href="Blender5.10/">Blender5.10/</a>\n',
                f"{source}/Blender5.10/": '<a href="blender-5.10.0-linux-x64.tar.xz">x</a>\n'
                                          '<a href="blender-5.10.1-linux-x64.tar.xz">x</a>\n'
                                          '<a href="blender-5.10.1-windows-x64.zip">x</a>\n',
                f"{source}/Blender5.10/blender-5.10.1.sha256": "abc  blender-5.10.1-linux-x64.tar.xz\n",
            })

    def env(self):
        (self.tmp / "urls.json").write_text(json.dumps(self.urls))
        return {**os.environ, "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}",
                "FAKE_URLS": str(self.tmp / "urls.json"), "FAKE_LOG": str(self.log)}

    def blender(self, *args):
        return subprocess.run(["bash", str(BLENDER_SH), *args], cwd=REPO, env=self.env(),
                              capture_output=True, text=True, timeout=60)

    def refuse(self, url, times):
        self.urls[f"status {url}"] = [403] * times

    def attempts(self, url):
        return self.log.read_text().splitlines().count(f"attempt {url}")

    def test_latest_is_the_newest_build_in_the_newest_series(self):
        # The series sort as versions (5.10 after 5.3), not as text.
        result = self.blender("latest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "5.10.1\n")
        self.assertIn(f"blender: the release index from {BLENDER}\n", result.stderr)
        self.assertNotIn(BLENDER_MIRROR, self.log.read_text())

    def test_a_403_then_success_is_served_by_blender_org(self):
        self.refuse(f"{BLENDER}/", 1)
        self.refuse(f"{BLENDER}/Blender5.10/blender-5.10.1.sha256", 2)
        result = self.blender("latest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "5.10.1\n")
        self.assertEqual(self.attempts(f"{BLENDER}/"), 2, "the 403, then the retry that served it")
        out = self.tmp / "blender.sha256"
        result = self.blender("get", "Blender5.10/blender-5.10.1.sha256", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"blender: Blender5.10/blender-5.10.1.sha256 from {BLENDER}\n", result.stderr)
        self.assertEqual(out.read_text(), "abc  blender-5.10.1-linux-x64.tar.xz\n")
        self.assertNotIn(BLENDER_MIRROR, self.log.read_text(), "the retry served it; no mirror was asked")

    def test_a_refusing_blender_org_falls_back_to_a_mirror_for_a_file_and_says_so(self):
        self.refuse(f"{BLENDER}/Blender5.10/blender-5.10.1.sha256", 99)
        out = self.tmp / "blender.sha256"
        result = self.blender("get", "Blender5.10/blender-5.10.1.sha256", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(out.read_text(), "abc  blender-5.10.1-linux-x64.tar.xz\n")
        self.assertEqual(self.attempts(f"{BLENDER}/Blender5.10/blender-5.10.1.sha256"), 4,
                         "one try and three retries before the mirror")
        self.assertIn(f"blender: {BLENDER}/Blender5.10/blender-5.10.1.sha256 failed\n", result.stderr)
        self.assertIn(f"blender: Blender5.10/blender-5.10.1.sha256 from {BLENDER_MIRROR}\n", result.stderr)

    def test_latest_never_reads_a_mirror(self):
        # r5.f2: a mirror that hasn't synced lists only Blender5.2/, and latest
        # would print 5.2.9, which lock.sh writes as the newest and auto-merges.
        # So a refusing blender.org fails latest, at either page, and no mirror
        # is asked for either.
        self.urls[f"{BLENDER_MIRROR}/"] = '<a href="Blender5.2/">Blender5.2/</a>\n'
        self.urls[f"{BLENDER_MIRROR}/Blender5.2/"] = '<a href="blender-5.2.9-linux-x64.tar.xz">x</a>\n'
        for refused in (f"{BLENDER}/", f"{BLENDER}/Blender5.10/"):
            with self.subTest(refused):
                self.log.unlink(missing_ok=True)
                self.refuse(refused, 99)
                result = self.blender("latest")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertEqual(result.stdout, "")
                self.assertIn("blender: no source served ", result.stderr)
                self.assertEqual(self.attempts(refused), 4, "one try and three retries, then it gives up")
                self.assertNotIn("mirrors.ocf", self.log.read_text())
                self.assertNotIn("ftp.nluug", self.log.read_text())
                self.urls.pop(f"status {refused}")

    def test_a_transfer_that_breaks_off_leaves_nothing_behind(self):
        # blender.org sends part of a file, then drops the connection on every
        # attempt. Only the mirror's copy may reach out, or the half-sent bytes
        # would stand in front of it.
        out = self.tmp / "blender.sha256"
        self.urls[f"partial {BLENDER}/Blender5.10/blender-5.10.1.sha256"] = "000  blender-5.10.1-linux"
        self.urls[f"status {BLENDER}/Blender5.10/blender-5.10.1.sha256"] = ["partial"] * 99
        result = self.blender("get", "Blender5.10/blender-5.10.1.sha256", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(out.read_text(), "abc  blender-5.10.1-linux-x64.tar.xz\n")
        # And a latest that blender.org half-sent fails, rather than reading it.
        self.urls[f"partial {BLENDER}/"] = '<a href="Blender9.9/">Blender9.9/</a>\n<a href="Blend'
        self.urls[f"status {BLENDER}/"] = ["partial"] * 99
        result = self.blender("latest")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")

    def test_every_source_refusing_fails(self):
        self.urls = {}
        result = self.blender("get", "Blender5.10/blender-5.10.1.sha256", str(self.tmp / "out"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("blender: no source served Blender5.10/blender-5.10.1.sha256", result.stderr)
        self.assertIn(f"blender: {BLENDER}/Blender5.10/blender-5.10.1.sha256 failed", result.stderr)
        result = self.blender("latest")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")

    def test_an_index_with_no_linux_build_fails(self):
        self.urls[f"{BLENDER}/Blender5.10/"] = '<a href="blender-5.10.1-windows-x64.zip">x</a>\n'
        result = self.blender("latest")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no Linux build in Blender5.10/", result.stderr)

    def test_usage(self):
        for args in ([], ["latest", "x"], ["get"], ["nope"]):
            with self.subTest(args):
                self.assertEqual(self.blender(*args).returncode, 1)

    def lock_pins(self):
        locks = self.tmp / "locks/3d-gpu"
        locks.mkdir(parents=True)
        (locks / "versions.lock").write_text("release blender 5.3.0\npinned blender -\n")
        return subprocess.run(["bash", str(SCRIPT), "pins", "3d-gpu"], cwd=REPO,
                              env={**self.env(), "LOCK_DIR": str(self.tmp / "locks")},
                              capture_output=True, text=True, timeout=60)

    def test_lock_reads_blender_through_the_helper(self):
        # lock.sh's resolve and pins share release_latest, which asks the source
        # the 3d toolset declares (BLENDER_RELEASES); pins needs no Docker.
        self.refuse(f"{BLENDER}/", 1)
        result = self.lock_pins()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "blender\t5.3.0\t5.10.1\t-\n")
        self.assertEqual(self.attempts(f"{BLENDER}/"), 2)

    def test_lock_fails_when_blender_cant_be_read(self):
        self.urls = {}
        result = self.lock_pins()
        self.assertEqual(result.returncode, 1)
        self.assertIn("lock: couldn't read the newest release from images/toolsets/3d/blender.sh", result.stderr)


class ReleaseToolTests(unittest.TestCase):
    """lock.sh's release tools come from the toolset scripts that read them: a
    `NAME_RELEASES=<source>` line beside `${NAME_VERSION:-...}` (r4.f12). Run in
    a tree of one type and one toolset, so a tool lock.sh has never heard of
    shows that adding one is that declaration and nothing in lock.sh."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        (self.repo / "images/cloud/demo").mkdir(parents=True)
        (self.repo / "images/cloud/base").mkdir()
        (self.repo / "images/cloud/base/Dockerfile").write_text("FROM mirror.gcr.io/library/ubuntu:24.04\n")
        (self.repo / "images/cloud/demo/Dockerfile").write_text(
            "FROM agent-base\nRUN bash /tmp/toolsets/install-toolset.sh widgets\n")
        self.toolset = self.repo / "images/toolsets/widgets"
        self.toolset.mkdir(parents=True)
        (self.toolset / "latest.sh").write_text('#!/bin/bash\n[[ "$1" == latest ]] && echo 7.1.0\n')
        (self.tmp / "bin").mkdir()
        executable(self.tmp / "bin/curl", FAKE_CURL)
        (self.tmp / "urls.json").write_text(json.dumps({
            "redirect https://github.com/acme/gizmo/releases/latest": "https://github.com/acme/gizmo/releases/tag/v2.0.0",
        }))
        self.locks = self.tmp / "locks"
        (self.locks / "demo").mkdir(parents=True)

    def declare(self, text):
        (self.toolset / "install.sh").write_text("#!/bin/bash\n" + text)

    def pins(self, lock):
        (self.locks / "demo/versions.lock").write_text(lock)
        return subprocess.run(
            ["bash", str(SCRIPT), "pins", "demo"], cwd=self.repo, capture_output=True, text=True, timeout=30,
            env={**os.environ, "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "LOCK_DIR": str(self.locks),
                 "FAKE_URLS": str(self.tmp / "urls.json"), "FAKE_LOG": str(self.tmp / "log")})

    def test_a_new_tool_is_one_declaration_in_its_toolset(self):
        self.declare('gizmo="${GIZMO_VERSION:-latest}"\n'
                     "readonly GIZMO_RELEASES=https://github.com/acme/gizmo/releases\n"
                     'thing="${WIDGET_THING_VERSION:-latest}"\n'
                     "WIDGET_THING_RELEASES=latest.sh\n")
        result = self.pins("release gizmo v1.0.0\npinned gizmo -\nrelease widget-thing 7.0.0\npinned widget-thing -\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "gizmo\tv1.0.0\tv2.0.0\t-\nwidget-thing\t7.0.0\t7.1.0\t-\n")

    def test_a_pinned_tool_no_toolset_declares_fails(self):
        self.declare("set -euo pipefail\n")
        result = self.pins("release gizmo v1.0.0\npinned gizmo -\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("lock: pinned 'gizmo': no upstream known", result.stderr)

    def test_a_constraint_without_its_source_fails(self):
        # A deleted or unreadable declaration (export, declare -r) would drop the
        # tool from the lock, and the build would take its newest release.
        for line in ("", "export GIZMO_RELEASES=https://github.com/acme/gizmo/releases\n"):
            with self.subTest(line):
                self.declare('gizmo="${GIZMO_VERSION:-latest}"\n' + line)
                result = self.pins("release gizmo v1.0.0\npinned gizmo -\n")
                self.assertEqual(result.returncode, 1)
                self.assertIn("lock: images/toolsets/widgets/install.sh: ${GIZMO_VERSION:-...} has no "
                              "GIZMO_RELEASES=<source> beside it", result.stderr)

    def test_terraform_is_resolved_on_its_own(self):
        self.declare('terraform="${TERRAFORM_VERSION:-latest}"\n')
        result = self.pins("terraform - 1.14.2\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_a_broken_build_chain_fails(self):
        # A parent with no Dockerfile: cloud_toolsets fails partway, which would
        # otherwise read as a type with no release tools and an empty table.
        self.declare('gizmo="${GIZMO_VERSION:-latest}"\nreadonly GIZMO_RELEASES=https://github.com/acme/gizmo/releases\n')
        (self.repo / "images/cloud/demo/Dockerfile").write_text(
            "FROM agent-gone\nRUN bash /tmp/toolsets/install-toolset.sh widgets\n")
        result = subprocess.run(["bash", str(SCRIPT), "releases", "demo"], cwd=self.repo,
                                capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout, "")

    def test_an_unknown_type_fails(self):
        result = subprocess.run(["bash", str(SCRIPT), "releases", "nope"], cwd=self.repo,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertIn("lock: no type nope (images/cloud/nope/Dockerfile)", result.stderr)

    def test_a_type_name_that_isnt_one_is_refused(self):
        result = subprocess.run(["bash", str(SCRIPT), "releases", "../demo"], cwd=self.repo,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertIn("lock: usage:", result.stderr)


    def test_a_source_without_its_constraint_fails(self):
        self.declare("readonly GIZMO_RELEASES=https://github.com/acme/gizmo/releases\n")
        result = self.pins("release gizmo v1.0.0\npinned gizmo -\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("lock: no ${GIZMO_VERSION:-...} in images/toolsets/widgets/install.sh", result.stderr)

    def test_an_unknown_source_fails(self):
        for source, error in (("https://gitlab.com/acme/gizmo/-/releases", "unknown release source"),
                              ("missing.sh", "release source 'missing.sh' isn't a script beside it")):
            with self.subTest(source):
                self.declare(f'gizmo="${{GIZMO_VERSION:-latest}}"\nreadonly GIZMO_RELEASES={source}\n')
                result = self.pins("release gizmo v1.0.0\npinned gizmo -\n")
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"lock: images/toolsets/widgets/install.sh: {error}", result.stderr)

    def test_a_script_source_must_be_a_plain_name_beside_the_declaring_file(self):
        # r5.f5: the name check, not only the existence check. Each of these is a
        # script that exists and would print a release, so only the name check
        # refuses it.
        (self.toolset / "sub").mkdir()
        (self.toolset / "sub/latest.sh").write_text('#!/bin/bash\necho 7.1.0\n')
        (self.repo / "images/toolsets/outside.sh").write_text('#!/bin/bash\necho 7.1.0\n')
        for source in ("../outside.sh", "./latest.sh", "sub/latest.sh", "../widgets/latest.sh",
                       str(self.repo / "images/toolsets/outside.sh")):
            with self.subTest(source):
                self.assertTrue((self.toolset / source).is_file(), "the fixture exists")
                self.declare(f'gizmo="${{GIZMO_VERSION:-latest}}"\nreadonly GIZMO_RELEASES={source}\n')
                result = self.pins("release gizmo v1.0.0\npinned gizmo -\n")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertEqual(result.stdout, "")
                self.assertIn(f"lock: images/toolsets/widgets/install.sh: release source '{source}' "
                              "isn't a script beside it", result.stderr)

    def test_a_newest_release_that_isnt_one_token_fails(self):
        # r5.f5: a source that prints junk (an HTML error page, two words) is
        # refused, not written to the lock as `release gizmo 7.1.0 <html>`.
        self.declare('gizmo="${GIZMO_VERSION:-latest}"\nreadonly GIZMO_RELEASES=latest.sh\n')
        for printed in ("7.1.0 extra", "<html>503</html>", "7.1.0\n7.1.1", "", "-7.1.0", "7.1.0;rm"):
            with self.subTest(printed):
                (self.toolset / "latest.sh").write_text(f"#!/bin/bash\nprintf '%s' '{printed}'\n")
                result = self.pins("release gizmo v1.0.0\npinned gizmo -\n")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertEqual(result.stdout, "")
                self.assertIn("lock: latest.sh gave '", result.stderr)
                self.assertIn("' as its newest release", result.stderr)


class LockedReleaseToolTests(unittest.TestCase):
    """Every Cloud Run type, against the repo's toolsets: its release tools are
    all declared (a type with no lock yet included, whose first resolve is
    cloud-build's), and each `release <name>` line in its lock is still one of
    them. Without this a pull request that deletes a declaration stays green,
    and the lock watch drops the tool from the lock after it merges (r4.f12's
    review)."""

    def test_every_locked_release_tool_is_declared(self):
        types = run_types()
        self.assertTrue(types)
        for type_ in types:
            with self.subTest(type_):
                result = subprocess.run(["bash", str(SCRIPT), "releases", type_], cwd=REPO,
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)
                declared = {line.split()[0] for line in result.stdout.splitlines()}
                lock = REPO / "images/cloud" / type_ / "versions.lock"
                text = lock.read_text() if lock.exists() else ""  # a new type: no lock yet
                locked = {line.split()[1] for line in text.splitlines() if line.startswith("release ")}
                self.assertLessEqual(locked, declared, f"{type_}: locked but not declared")


class PinBakeArgsTests(unittest.TestCase):
    """bake-args takes APT_PINS from the type's package lists, as install_apt takes
    a pin's version: a pull request that adds a snapshot pin builds with it while
    its lock is still main's (no Docker needed)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        for name in ("images/cloud", "images/toolsets", "infra/gcp", "scripts/cloud", "hooks/gcp"):
            shutil.copytree(REPO / name, self.repo / name)
        self.locks = self.tmp / "locks"
        (self.locks / "linux").mkdir(parents=True)
        # main's lock: no pin lines at all.
        (self.locks / "linux/versions.lock").write_text(ReadTests.LOCK)

    def add(self, list_name, old, new):
        path = self.repo / list_name
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def bake_args(self):
        return subprocess.run(["bash", str(self.repo / "scripts/cloud/lock.sh"), "bake-args", "linux"],
                              cwd=self.repo, capture_output=True, text=True, timeout=30,
                              env={**os.environ, "LOCK_DIR": str(self.locks)})

    def test_a_pin_added_before_the_lock_has_it_reaches_the_build(self):
        self.add("images/toolsets/core/packages.txt", "git\n",
                 "git\nopenssl=3.0.13-0ubuntu3.6 # pinned: https://x/1 snapshot=20260101T000000Z\n")
        self.add("images/toolsets/native/packages.txt", "cmake\n",
                 "cmake=3.28.3-1build7  # pinned: - snapshot=20250601T120000Z\n")
        result = self.bake_args()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("*.args.APT_PINS=cmake=3.28.3-1build7@20250601T120000Z "
                      "openssl=3.0.13-0ubuntu3.6@20260101T000000Z", result.stdout.splitlines())
        self.assertEqual(result.stdout.count("APT_PINS"), 1)

    def test_the_same_pin_in_two_lists_is_passed_once(self):
        pin = "curl=8.5.0-2ubuntu10.1 # pinned: - snapshot=20260101T000000Z\n"
        self.add("images/cloud/base/packages.txt", "curl\n", pin)
        self.add("images/toolsets/core/packages.txt", "curl\n", pin)
        result = self.bake_args()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("*.args.APT_PINS=curl=8.5.0-2ubuntu10.1@20260101T000000Z", result.stdout.splitlines())

    def test_a_snapshot_straight_after_pinned_reaches_the_build(self):
        # pin_issue reads `#pinned:snapshot=<id>` as a note naming no issue
        # (gcp.md, "Pinning a dependency"), so the pin itself must parse too.
        self.add("images/toolsets/core/packages.txt", "git\n",
                 "git\nopenssl=3.0.13-0ubuntu3.6 #pinned:snapshot=20260101T000000Z\n")
        self.add("images/toolsets/native/packages.txt", "cmake\n",
                 "cmake=3.28.3-1build7 # pinned:\tsnapshot=20250601T120000Z\n")
        result = self.bake_args()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("*.args.APT_PINS=cmake=3.28.3-1build7@20250601T120000Z "
                      "openssl=3.0.13-0ubuntu3.6@20260101T000000Z", result.stdout.splitlines())

    def test_a_snapshot_glued_to_a_word_still_fails(self):
        self.add("images/toolsets/core/packages.txt", "git\n",
                 "git\nopenssl=3.0.13-0ubuntu3.6 # pinned: https://x/1,snapshot=20260101T000000Z\n")
        result = self.bake_args()
        self.assertEqual(result.returncode, 1)
        self.assertIn("snapshot= is a word of its own", result.stderr)

    def test_a_pin_without_a_snapshot_adds_nothing(self):
        self.add("images/toolsets/native/packages.txt", "cmake\n", "cmake=3.28.3-1build7\n")
        result = self.bake_args()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("APT_PINS", result.stdout)

    def test_a_bad_pin_fails_before_printing_anything(self):
        # bake.sh accepts any non-empty output (r3.f3), so nothing may come first.
        self.add("images/toolsets/core/packages.txt", "git\n", "git\nopenssl # pinned: - snapshot=20260101T000000Z\n")
        result = self.bake_args()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("a snapshot needs a name=version pin", result.stderr)

    def test_an_apt_pin_naming_two_issues_fails_before_printing_anything(self):
        # The build never reads the issue, but the pull request that names two
        # fails in cloud-build's bake-args, not in the next resolve on main.
        self.add("images/cloud/base/packages.txt", "curl\n", "curl=8.5.0-2ubuntu10.1 # pinned: https://x/1\n")
        self.add("images/toolsets/core/packages.txt", "curl\n", "curl=8.5.0-2ubuntu10.1 # pinned: https://x/2\n")
        result = self.bake_args()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("apt/curl's pin names two issues: https://x/1 and https://x/2", result.stderr)

    def test_an_apt_pin_naming_the_same_issue_in_two_lists_is_fine(self):
        pin = "curl=8.5.0-2ubuntu10.1 # pinned: https://x/1\n"
        self.add("images/cloud/base/packages.txt", "curl\n", pin)
        self.add("images/toolsets/core/packages.txt", "curl\n", pin)
        self.assertEqual(self.bake_args().returncode, 0)


class PinIssueTests(unittest.TestCase):
    """One reader of a `# pinned:` note (r5.f12): pin_issue, which pin_note (a
    toolset script's or the bake file's pin) and apt_pin_notes (a package
    list's) both call, so a spelling that names an issue for one names it for
    both. lock.sh is sourced for its functions (no Docker needed)."""

    ISSUE = "https://github.com/lolay/agent-images/issues/117"
    # gcp.md, "Pinning a dependency": any spaces or tabs, or none, after the #
    # and after the colon.
    SPELLINGS = ("# pinned: {}", "#pinned: {}", "# pinned:\t{}", "#  pinned: {}", "#\tpinned:  {}", "# pinned:{}")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        for name in ("images/cloud", "images/toolsets", "infra/gcp", "scripts/cloud", "hooks/gcp"):
            shutil.copytree(REPO / name, self.repo / name)
        self.base_list = self.repo / "images/cloud/base/packages.txt"
        self.saved_list = self.base_list.read_text()

    def lock_fn(self, script, *args):
        result = subprocess.run(["bash", "-c", f'source scripts/cloud/lock.sh\n{script}', "lock-test", *args],
                                cwd=self.repo, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def pin_issue(self, line):
        return self.lock_fn('pin_issue "$1"', line)

    def pin_note(self, text):
        path = self.tmp / "install.sh"
        path.write_text(text)
        return self.lock_fn('pin_note "$1" "FOO_VERSION:-"', str(path)).strip()

    def apt_note(self, comment):
        self.base_list.write_text(self.saved_list.replace("curl\n", f"curl=8.5.0-2ubuntu10.1 {comment}\n", 1))
        lines = [line for line in self.lock_fn("apt_pin_notes linux").splitlines() if line.startswith("pinned apt/curl ")]
        self.assertEqual(len(lines), 1, lines)
        return lines[0].split(" ", 2)[2]

    def test_each_spelling_names_the_issue(self):
        for spelling in self.SPELLINGS:
            with self.subTest(spelling):
                self.assertEqual(self.pin_issue("x=1 " + spelling.format(self.ISSUE)), self.ISSUE)
                self.assertEqual(self.pin_issue(spelling.format(self.ISSUE) + " snapshot=20260101T000000Z"),
                                 self.ISSUE)

    def test_a_note_without_an_issue_and_a_line_without_a_note(self):
        for line, issue in (("curl=1 # pinned: -", "-"), ("curl=1 # pinned: snapshot=20260101T000000Z", "-"),
                            ("curl=1 #pinned:\tsnapshot=20260101T000000Z", "-"), ("curl=1", ""),
                            ("curl=1 # pinned", ""), ("curl=1 # pinned:", ""), ("curl=1 # a comment", "")):
            with self.subTest(line):
                self.assertEqual(self.pin_issue(line), issue)

    def test_both_readers_give_the_same_answer(self):
        for spelling in self.SPELLINGS + ("# pinned: -", "# pinned: snapshot=20260101T000000Z", "# a comment"):
            note = spelling.format(self.ISSUE)
            expected = self.ISSUE if "{}" in spelling else "-"
            with self.subTest(note):
                self.assertEqual(self.pin_note(f'v="${{FOO_VERSION:-1.0}}" {note}\n'), expected)
                self.assertEqual(self.pin_note(f'{note}\nv="${{FOO_VERSION:-1.0}}"\n'), expected)
                self.assertEqual(self.apt_note(note), expected)


class ReadTests(unittest.TestCase):
    LOCK = (
        "# a header\n"
        "apt cmake 3.28.3-1build7\n"
        "apt sqlite3 3.45.1-1ubuntu2.8\n"
        "apt-snapshot - 20261101T000000Z\n"
        "base - mirror.gcr.io/library/ubuntu:24.04@sha256:aaa\n"
        "brew go 1.27.3\n"
        "brew lolay/tap/nowline 0.4.0\n"
        "claude - 2.1.318\n"
        "release tflint v0.64.0\n"
        "rust - 1.99.1\n"
        "terraform - 1.17.1\n"
    )

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "linux").mkdir()

    def run_lock(self, *args):
        return subprocess.run(
            ["bash", str(SCRIPT), *args], cwd=REPO, capture_output=True, text=True, timeout=30,
            env={**os.environ, "LOCK_DIR": str(self.tmp)},
        )

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text)
        return str(path)

    def test_bake_args_sets_each_pinned_input(self):
        self.write("linux/versions.lock", self.LOCK + "release virtualgl 3.1.5\n")
        result = self.run_lock("bake-args", "linux")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(result.stdout.splitlines()), [
            "*.args.APT_SNAPSHOT=20261101T000000Z",
            "*.args.BASE_IMAGE=mirror.gcr.io/library/ubuntu:24.04@sha256:aaa",
            "*.args.CLAUDE_VERSION=2.1.318",
            "*.args.RUST_TOOLCHAIN=1.99.1",
            "*.args.TERRAFORM_VERSION=1.17.1",
            "*.args.TFLINT_VERSION=v0.64.0",
            "*.args.VIRTUALGL_VERSION=3.1.5",
        ])

    def test_bake_args_ignores_the_locks_pin_lines(self):
        # A record only: APT_PINS comes from the package lists (PinBakeArgsTests),
        # and the repo's lists name no snapshot.
        self.write("linux/versions.lock", self.LOCK
                   + "apt-pin-snapshot openssl 3.0.13-0ubuntu3.6@20260101T000000Z\n"
                   + "pinned apt/cmake -\n")
        result = self.run_lock("bake-args", "linux")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("APT_PINS", result.stdout)

    def test_a_pin_snapshot_change_counts_as_its_package(self):
        old = self.write("old", self.LOCK + "apt-pin-snapshot sqlite3 3.45.1-1ubuntu2.8@20260101T000000Z\n")
        new = self.write("new", self.LOCK.replace("1ubuntu2.8", "1ubuntu2.5")
                         + "apt-pin-snapshot sqlite3 3.45.1-1ubuntu2.5@20251001T000000Z\n")
        self.assertIn("apt-pin-snapshot/sqlite3: 3.45.1-1ubuntu2.8@20260101T000000Z -> 3.45.1-1ubuntu2.5@20251001T000000Z",
                      self.run_lock("diff", old, new).stdout.splitlines())
        self.assertEqual(self.run_lock("summary", old, new).stdout.strip(), "apt 1 package")

    def test_a_pin_snapshot_change_alone_counts_its_package(self):
        # Only the pin line moves for a version the base image already has.
        old = self.write("old", self.LOCK + "apt-pin-snapshot zlib1g 1:1.3.dfsg-3.1ubuntu2@20260101T000000Z\n")
        new = self.write("new", self.LOCK + "apt-pin-snapshot zlib1g 1:1.3.dfsg-3.1ubuntu2@20260201T000000Z\n")
        self.assertEqual(self.run_lock("summary", old, new).stdout.strip(), "apt 1 package")

    def test_pins_reads_a_snapshot_pins_version_from_its_own_line(self):
        # libssl3t64's version is the base image's own, so apt installed nothing
        # and the lock has no apt line for it; openssl has one.
        self.write("linux/versions.lock", self.LOCK
                   + "apt openssl 3.0.13-0ubuntu3.6\n"
                   + "apt-pin-snapshot libssl3t64 3.0.13-0ubuntu3.6@20260101T000000Z\n"
                   + "apt-pin-snapshot openssl 3.0.13-0ubuntu3.6@20260101T000000Z\n"
                   + "pinned apt/libssl3t64 -\npinned apt/openssl -\n")
        result = self.run_lock("pins", "linux")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "apt/libssl3t64\t3.0.13-0ubuntu3.6\t-\t-",
            "apt/openssl\t3.0.13-0ubuntu3.6\t-\t-",
        ])

    def test_bake_args_refuses_a_missing_or_incomplete_lock(self):
        result = self.run_lock("bake-args", "linux")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no lock for linux", result.stderr)
        for kind in ("base", "apt-snapshot", "claude"):
            with self.subTest(kind):
                lines = [line for line in self.LOCK.splitlines() if not line.startswith(kind + " ")]
                self.write("linux/versions.lock", "\n".join(lines) + "\n")
                result = self.run_lock("bake-args", "linux")
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"has no {kind} line", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_path_names_the_lock_whether_or_not_it_exists(self):
        self.write("linux/versions.lock", self.LOCK)
        for type_ in ("linux", "newtype"):
            with self.subTest(type_):
                result = self.run_lock("path", type_)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, f"{self.tmp}/{type_}/versions.lock\n")
        for args in (("path",), ("path", "../linux"), ("path", "linux", "x")):
            with self.subTest(args):
                result = self.run_lock(*args)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")

    def test_write_puts_the_lock_where_path_says(self):
        # r3.f19: the one writer, for the watch and make cloud-lock WRITE=1.
        for type_ in ("linux", "newtype"):
            with self.subTest(type_):
                result = subprocess.run(["bash", str(SCRIPT), "write", type_], cwd=REPO, input=self.LOCK,
                                        capture_output=True, text=True, timeout=30,
                                        env={**os.environ, "LOCK_DIR": str(self.tmp)})
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                path = Path(self.run_lock("path", type_).stdout.strip())
                self.assertEqual(path.read_text(), self.LOCK)
                self.assertEqual(path.stat().st_mode & 0o777, 0o644)
                self.assertEqual(os.listdir(path.parent), ["versions.lock"], "no temporary file left")

    def test_make_cloud_lock_writes_and_finds_the_lock_through_lock_sh(self):
        recipe = subprocess.run(["make", "-n", "cloud-lock", "TYPE=linux", "WRITE=1"], cwd=REPO,
                                capture_output=True, text=True, timeout=30, check=True).stdout
        self.assertIn("scripts/cloud/lock.sh write linux <", recipe)
        self.assertIn('lock="$(scripts/cloud/lock.sh path linux)"', recipe)
        self.assertNotIn("versions.lock", recipe, "lock.sh names where a lock is")
        self.assertNotRegex(recipe, r"\bmv\b")

    def test_write_refuses_less_than_a_lock_and_keeps_the_old_one(self):
        self.write("linux/versions.lock", self.LOCK)
        partial = "".join(line + "\n" for line in self.LOCK.splitlines() if not line.startswith("base "))
        result = subprocess.run(["bash", str(SCRIPT), "write", "linux"], cwd=REPO, input=partial,
                                capture_output=True, text=True, timeout=30,
                                env={**os.environ, "LOCK_DIR": str(self.tmp)})
        self.assertEqual(result.returncode, 1)
        self.assertIn("the lock for linux has no base line", result.stderr)
        self.assertEqual((self.tmp / "linux/versions.lock").read_text(), self.LOCK)
        self.assertEqual(os.listdir(self.tmp / "linux"), ["versions.lock"], "no temporary file left")
        for args in (("write",), ("write", "../linux"), ("write", "linux", "x")):
            with self.subTest(args):
                self.assertEqual(self.run_lock(*args).returncode, 1)

    def test_bake_args_refuses_an_unknown_kind(self):
        self.write("linux/versions.lock", self.LOCK + "npm left-pad 1.3.0\n")
        result = self.run_lock("bake-args", "linux")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown line kind 'npm'", result.stderr)

    def test_diff_and_summary(self):
        old = self.write("old", self.LOCK)
        new = self.write("new", self.LOCK
                         .replace("2.1.318", "2.1.319")
                         .replace("1ubuntu2.8", "1ubuntu2.9")
                         .replace("20261101T000000Z", "20261106T220000Z")
                         .replace("nowline 0.4.0", "nowline 0.5.0")
                         .replace("brew go 1.27.3\n", "")
                         + "release virtualgl 3.1.5\n")
        diff = self.run_lock("diff", old, new).stdout.splitlines()
        self.assertEqual(diff, [
            "apt-snapshot/-: 20261101T000000Z -> 20261106T220000Z",
            "apt/sqlite3: 3.45.1-1ubuntu2.8 -> 3.45.1-1ubuntu2.9",
            "brew/go: 1.27.3 -> (none)",
            "brew/lolay/tap/nowline: 0.4.0 -> 0.5.0",
            "claude/-: 2.1.318 -> 2.1.319",
            "release/virtualgl: (none) -> 3.1.5",
        ])
        self.assertEqual(
            self.run_lock("summary", old, new).stdout.strip(),
            "claude 2.1.319, virtualgl 3.1.5, go removed, nowline 0.5.0, apt 1 package",
        )

    def test_diff_is_the_same_under_any_collation(self):
        # r3.f6: join ran in the caller's locale on keys sorted in C's, and a
        # collation that orders `apt/` before `apt-` (en_US.UTF-8 does, ignoring
        # punctuation) misjoined: "join: input is not in sorted order", spurious
        # added and removed lines, and a wrong summary.
        locale = self.punctuation_reversed_locale()
        old = self.write("old", self.LOCK + "apt-floating cuda-libs 12.9.1-1\n")
        new = self.write("new", self.LOCK.replace("20261101T000000Z", "20261106T220000Z"))
        expected = ["apt-floating/cuda-libs: 12.9.1-1 -> (none)", "apt-snapshot/-: 20261101T000000Z -> 20261106T220000Z"]
        for env in ({"LC_ALL": "C"}, locale):
            with self.subTest(env.get("LC_ALL")):
                result = self.run_lock_in(env, "diff", old, new)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual(result.stdout.splitlines(), expected)
                self.assertEqual(self.run_lock_in(env, "summary", old, new).stdout.strip(), "apt 1 package")

    def run_lock_in(self, env, *args):
        settings = {key: value for key, value in os.environ.items() if not key.startswith(("LC_", "LANG"))}
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=REPO, capture_output=True, text=True, timeout=30,
                              env={**settings, "LOCK_DIR": str(self.tmp), **env})

    def punctuation_reversed_locale(self):
        """A locale whose collation puts letters and digits before punctuation,
        and punctuation in reverse byte order, so `/` sorts before `-`, as in
        en_US.UTF-8 and unlike C. Built here from a definition written here, so
        the test needs no locale data installed (sessions have only C and
        POSIX); skipped only where there's no glibc localedef."""
        if shutil.which("localedef") is None:
            self.skipTest("no localedef (glibc) to build a non-C collation")
        root = self.tmp / "locale"
        root.mkdir()
        chars = [chr(code) for code in range(0x20, 0x7F)]
        charmap = ["<code_set_name> ASCII-TEST", "<comment_char> %", "<escape_char> /",
                   "<mb_cur_min> 1", "<mb_cur_max> 1", "CHARMAP", "<U0009> /x09", "<U000A> /x0a"]
        charmap += [f"<U{ord(c):04X}> /x{ord(c):02x}" for c in chars] + ["END CHARMAP"]
        order = [c for c in chars if c.isalnum()] + [c for c in chars if not c.isalnum()][::-1]
        definition = ["comment_char %", "escape_char /", "LC_CTYPE", "END LC_CTYPE", "LC_COLLATE", "order_start forward"]
        definition += [f"<U{ord(c):04X}>" for c in order] + ["<U0009>", "<U000A>", "order_end", "END LC_COLLATE"]
        (root / "charmap").write_text("\n".join(charmap) + "\n")
        (root / "definition").write_text("\n".join(definition) + "\n")
        # -c: the definition has only the categories the test needs, which
        # localedef warns about (exit 1) but still writes.
        subprocess.run(["localedef", "-c", "-f", str(root / "charmap"), "-i", str(root / "definition"),
                        str(root / "punct")], capture_output=True, text=True)
        env = {"LOCPATH": str(root), "LC_ALL": "punct"}
        ordered = subprocess.run(["sort"], input="apt-a\napt/b\n", capture_output=True, text=True,
                                 env={"PATH": os.environ["PATH"], **env})
        self.assertEqual(ordered.stdout, "apt/b\napt-a\n", f"the test locale didn't take: {ordered.stderr}")
        return env

    def test_an_unchanged_lock_has_no_diff(self):
        old = self.write("old", self.LOCK)
        self.assertEqual(self.run_lock("diff", old, old).stdout, "")
        self.assertEqual(self.run_lock("summary", old, old).stdout.strip(), "")

    def test_a_failed_fetch_names_its_url(self):
        # lock-watch run 43715897836 failed on a bare "curl: (22) ... 403".
        bin_ = self.tmp / "bin"
        bin_.mkdir()
        executable(bin_ / "curl", FAKE_CURL)
        (self.tmp / "urls.json").write_text(json.dumps({
            "status https://downloads.claude.ai/claude-code-releases/latest": [403]}))
        self.write("linux/versions.lock", self.LOCK + "pinned claude -\n")
        result = subprocess.run(
            ["bash", str(SCRIPT), "pins", "linux"], cwd=REPO, capture_output=True, text=True, timeout=30,
            env={**os.environ, "LOCK_DIR": str(self.tmp), "PATH": f"{bin_}:{os.environ['PATH']}",
                 "FAKE_URLS": str(self.tmp / "urls.json"), "FAKE_LOG": str(self.tmp / "log")})
        self.assertEqual(result.returncode, 1)
        self.assertIn("curl: (22) The requested URL returned error: 403", result.stderr)
        self.assertIn("lock: couldn't fetch https://downloads.claude.ai/claude-code-releases/latest", result.stderr)

    def test_usage(self):
        for args in ([], ["resolve"], ["bake-args"], ["diff", "a"], ["nope", "x"]):
            with self.subTest(args):
                self.assertEqual(self.run_lock(*args).returncode, 1)


if __name__ == "__main__":
    unittest.main()
