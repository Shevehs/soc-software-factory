"""The deps and sast steps: on by default, pinned, and reading their results with check_scan.py (ADR 0014)."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import copies, paths, profiles, render  # noqa: E402

BASE = {"tool": "codex", "factory_repo": "acme/factory", "sha": "a" * 40}


def workflow(**extra):
    return render.render({**BASE, **extra})[copies.WORKFLOW_PATH]


def action(name):
    return (paths.ROOT / (".github/actions/%s/action.yml" % name)).read_text()


class ScanStepTests(unittest.TestCase):
    def test_1_both_scans_run_at_the_standard_level(self):
        text = workflow()
        self.assertIn("      - uses: acme/factory/.github/actions/deps@%s\n" % ("a" * 40), text)
        sast = "      - uses: acme/factory/.github/actions/sast@%s\n        with:\n" % ("a" * 40)
        self.assertIn(
            sast + '          scope: changed\n          bandit-version: "%s"' % profiles.BANDIT_VERSION, text
        )

    def test_2_the_starter_level_runs_neither(self):
        text = workflow(level="starter")
        self.assertNotIn("/actions/deps", text)
        self.assertNotIn("/actions/sast", text)

    def test_3_a_new_repository_scans_every_file(self):
        text = workflow(profile="python", scaffold="pkg")
        self.assertIn("/actions/sast@%s\n        with:\n          scope: all\n" % ("a" * 40), text)

    def test_4_no_permission_beyond_reading_the_contents(self):
        text = workflow()
        for needle in ("security-events", "actions: read", "pull-requests"):
            self.assertNotIn(needle, text)

    def test_5_a_copied_install_copies_the_actions_and_the_check(self):
        files = render.render({**BASE, "vendor": True})
        for rel in (
            ".github/factory/actions/deps/action.yml",
            ".github/factory/actions/sast/action.yml",
            ".github/scripts/check_scan.py",
        ):
            self.assertIn(rel, files)
        self.assertNotIn(
            ".github/scripts/check_scan.py", render.render({**BASE, "vendor": True, "level": "starter"})
        )

    def test_6_the_osv_image_is_pinned_by_digest_and_reads_the_repository_only(self):
        text = action("deps")
        self.assertRegex(text, r"default: v\d+\.\d+\.\d+@sha256:[0-9a-f]{64}\n")
        self.assertIn('-v "$PWD:/src:ro"', text)

    def test_7_deps_never_passes_silently(self):
        text = action("deps")
        self.assertIn('if [ "$rc" != 0 ] && [ "$rc" != 1 ]; then', text)  # an error of the tool fails
        self.assertIn('grep -q "Error during extraction"', text)  # a lock file it could not read fails
        self.assertIn("--root /src", text)

    def test_8_sast_ignores_nosec_and_runs_once(self):
        text = action("sast")
        self.assertIn("--ignore-nosec", text)
        self.assertNotIn("xargs", text)  # several runs would leave only the last results file
        self.assertIn('"bandit==${BANDIT_VERSION}"', text)

    def test_9_both_read_their_results_with_the_check(self):
        for name in ("deps", "sast"):
            with self.subTest(name=name):
                text = action(name)
                self.assertIn("SCRIPT: ${{ github.action_path }}/../../../scripts/check_scan.py", text)
                self.assertRegex(text, r'python3 -I "\$SCRIPT" --scanner %s ' % name)
                self.assertIn("default: .factory/scan-exceptions.json", text)

    def test_10_the_pin_is_a_version(self):
        self.assertRegex(profiles.BANDIT_VERSION, r"^\d+\.\d+\.\d+$")
        self.assertTrue(
            re.search(
                r"BANDIT_VERSION = .*# pinned", (paths.ROOT / "src/soc_factory/profiles.py").read_text()
            )
        )


def run_block(name):
    """The shell of an action's step, as GitHub Actions runs it."""
    text = action(name)
    body = text[text.index("      run: |\n") + len("      run: |\n") :]
    return "".join(line[8:] + "\n" for line in body.splitlines())


BASH = shutil.which("bash")
MAPFILE = (
    BASH and subprocess.run([BASH, "-c", "mapfile -d '' x < /dev/null"], capture_output=True).returncode == 0
)
STUB_PYTHON = """#!/bin/sh
if [ "$1" = "-I" ] && [ "$2" = "-m" ] && [ "$3" = "venv" ]; then
  mkdir -p "$4/bin"
  printf '#!/bin/sh\\nexit 0\\n' > "$4/bin/pip"
  printf '#!/bin/sh\\nexec "%s" "%s" "$@"\\n' "$REAL_PYTHON" "$STUB_BANDIT" > "$4/bin/bandit"
  chmod +x "$4/bin/pip" "$4/bin/bandit"
  exit 0
fi
exec "$REAL_PYTHON" "$@"
"""
STUB_BANDIT = """import json, os, sys
args = sys.argv[1:]
with open(os.environ["STUB_ARGS"], "w") as handle:
    json.dump(args, handle)
with open(args[args.index("--output") + 1], "w") as handle:
    handle.write(os.environ.get("STUB_JSON", '{"results": [], "errors": []}'))
sys.exit(int(os.environ.get("STUB_RC", "0")))
"""
STUB_DOCKER = """#!/bin/sh
printf '%s' "$STUB_OUT"
printf '%s' "$STUB_ERR" >&2
exit "${STUB_RC:-0}"
"""


@unittest.skipUnless(BASH, "needs bash")
class ActionShellTests(unittest.TestCase):
    """The two steps' shell, run with a stub docker and a stub Bandit: never a silent pass."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo, self.bin, self.temp = root / "repo", root / "bin", root / "runner"
        for folder in (self.repo, self.bin, self.temp):
            folder.mkdir()
        for name, text in (("python3", STUB_PYTHON), ("docker", STUB_DOCKER)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        (root / "bandit.py").write_text(STUB_BANDIT)
        self.args_file = root / "bandit-args.json"
        self.env = {
            **os.environ,
            "PATH": "%s:%s" % (self.bin, os.environ["PATH"]),
            "REAL_PYTHON": sys.executable,
            "STUB_BANDIT": str(root / "bandit.py"),
            "STUB_ARGS": str(self.args_file),
            "RUNNER_TEMP": str(self.temp),
            "SCRIPT": str(paths.ROOT / "scripts/check_scan.py"),
            "EXCEPTIONS": ".factory/scan-exceptions.json",
            "BANDIT_VERSION": "1.9.4",
            "INDEX_URL": "",
            "VERSION": "v0@sha256:" + "0" * 64,
        }
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        (self.repo / "README.md").write_text("x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "start")
        self.base = self.git("rev-parse", "HEAD").strip()

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=str(self.repo), capture_output=True, text=True, check=True
        ).stdout

    def run_step(self, name, **env):
        done = subprocess.run(
            [BASH, "-e", "-c", run_block(name)],
            cwd=str(self.repo),
            env={**self.env, **env},
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stdout + done.stderr

    def test_11_deps_passes_with_a_note_when_there_is_nothing_to_scan(self):
        rc, out = self.run_step("deps", STUB_RC="128")
        self.assertEqual(rc, 0, out)
        self.assertIn("deps: no lock file or manifest to scan", out)

    def test_12_deps_fails_when_the_tool_fails_or_cannot_read_a_file(self):
        rc, out = self.run_step("deps", STUB_RC="2")
        self.assertEqual(rc, 1, out)
        self.assertIn("OSV-Scanner failed (exit 2)", out)
        rc, out = self.run_step(
            "deps", STUB_RC="1", STUB_OUT='{"results": []}', STUB_ERR="Error during extraction"
        )
        self.assertEqual(rc, 1, out)
        self.assertIn("deps: a file could not be read", out)

    def test_13_deps_reads_the_results(self):
        results = {
            "results": [
                {
                    "source": {"path": "/src/requirements.txt"},
                    "packages": [
                        {
                            "package": {"name": "requests", "version": "2.19.0"},
                            "groups": [{"ids": ["PYSEC-2018-28"], "aliases": [], "max_severity": "7.5"}],
                        }
                    ],
                }
            ]
        }
        rc, out = self.run_step("deps", STUB_RC="1", STUB_OUT=json.dumps(results))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL PYSEC-2018-28 requests 2.19.0 in requirements.txt", out)
        rc, out = self.run_step("deps", STUB_RC="0", STUB_OUT='{"results": []}')
        self.assertEqual(rc, 0, out)

    def test_14_sast_fails_when_there_is_nothing_to_compare(self):
        rc, out = self.run_step("sast", SCOPE="changed", BASE="", HEAD="")
        self.assertEqual(rc, 1, out)
        self.assertIn("sast: no base or head to compare", out)
        rc, out = self.run_step("sast", SCOPE="changed", BASE="0" * 40, HEAD="HEAD")
        self.assertNotEqual(rc, 0, out)  # a diff that fails is never an empty list
        self.assertNotIn("no Python file changed", out)

    def test_15_sast_passes_when_no_python_file_changed(self):
        rc, out = self.run_step("sast", SCOPE="changed", BASE=self.base, HEAD="HEAD")
        self.assertEqual(rc, 0, out)
        self.assertIn("sast: no Python file changed", out)

    def test_16_sast_fails_when_bandit_fails(self):
        rc, out = self.run_step("sast", SCOPE="all", STUB_RC="2")
        self.assertEqual(rc, 1, out)
        self.assertIn("sast: Bandit failed (exit 2)", out)

    @unittest.skipUnless(MAPFILE, "needs bash 4.4 or later, as on GitHub's runners")
    def test_17_sast_runs_once_on_the_changed_files_names_with_spaces_included(self):
        for rel in ("a b.py", "src/c.py", "notes.txt"):
            target = self.repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x = 1\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        rc, out = self.run_step("sast", SCOPE="changed", BASE=self.base, HEAD="HEAD", STUB_RC="0")
        self.assertEqual(rc, 0, out)
        args = json.loads(self.args_file.read_text())
        self.assertEqual(args[args.index("--") + 1 :], ["a b.py", "src/c.py"])
        self.assertIn("--ignore-nosec", args)


if __name__ == "__main__":
    unittest.main()
