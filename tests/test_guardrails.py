import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
sys.path.insert(0, SCRIPTS)

import check_protected_tests as pt  # noqa: E402
import check_trailers as tr  # noqa: E402
import check_unicode as uc  # noqa: E402


def msg(*trailers):
    return "feat: subject\n\nbody text\n\n" + "\n".join(trailers)


class TrailerTests(unittest.TestCase):
    def test_valid_full(self):
        m = msg("Factory-Assisted: claude-code/D2", "Change-Class: C3", "Ticket: SEC-123")
        self.assertEqual(tr.check_message(m), [])

    def test_no_trailer_ok_unless_required(self):
        self.assertEqual(tr.check_message("fix: x\n\nbody"), [])
        self.assertTrue(tr.check_message("fix: x\n\nbody", require=True))

    def test_none_is_valid_when_required(self):
        self.assertEqual(tr.check_message(msg("Factory-Assisted: none"), require=True), [])

    def test_class_required_when_assisted(self):
        self.assertTrue(tr.check_message(msg("Factory-Assisted: claude-code/D1")))

    def test_bad_formats(self):
        self.assertTrue(tr.check_message(msg("Factory-Assisted: claude-code/D5", "Change-Class: C1")))
        self.assertTrue(tr.check_message(msg("Factory-Assisted: claude-code/D2", "Change-Class: C4")))
        self.assertTrue(tr.check_message(msg("Factory-Assisted: none", "Ticket: sec-1")))

    def test_rule_6_delegation_matrix(self):
        for level, klass, ok in [
            ("D2", "C3", True),
            ("D3", "C2", True),
            ("D3", "C3", False),
            ("D4", "C1", True),
            ("D4", "C2", False),
            ("D4", "C3", False),
        ]:
            m = msg("Factory-Assisted: claude-code/%s" % level, "Change-Class: %s" % klass)
            self.assertEqual(not tr.check_message(m), ok, (level, klass))

    def test_duplicate_trailer(self):
        m = msg("Factory-Assisted: claude-code/D1", "Factory-Assisted: claude-code/D2", "Change-Class: C1")
        self.assertTrue(tr.check_message(m))

    def test_subject_only_is_not_a_trailer_block(self):
        self.assertEqual(tr.parse_trailers("Factory-Assisted: claude-code/D1"), {})

    def test_keys_are_case_insensitive(self):
        m = msg("factory-assisted: claude-code/D4", "change-class: C3")
        self.assertTrue(tr.check_message(m))  # rule 6 still applies
        self.assertEqual(tr.parse_trailers(m)["Factory-Assisted"], ["claude-code/D4"])

    def test_trailers_survive_a_following_paragraph(self):
        m = (
            msg("Factory-Assisted: claude-code/D4", "Change-Class: C3")
            + "\n\nCo-Authored-By: Someone <a@b.c>"
        )
        self.assertTrue(tr.check_message(m))

    def test_trailers_survive_prose_in_the_block(self):
        m = msg("Factory-Assisted: claude-code/D4", "not a trailer", "Change-Class: C3")
        self.assertTrue(tr.check_message(m))

    def test_crlf_messages(self):
        m = msg("Factory-Assisted: claude-code/D2", "Change-Class: C1").replace("\n", "\r\n")
        self.assertEqual(tr.check_message(m), [])


class UnicodeTests(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(uc.scan_text("print('hi')\n", "a.py"), [])

    def test_bidi_and_zero_width(self):
        self.assertEqual(len(uc.scan_text("x = 1\u202e\n", "a.py")), 1)
        self.assertEqual(len(uc.scan_text("a\u200bb\n", "a.py")), 1)

    def test_tag_characters(self):
        self.assertTrue(uc.scan_text("hi\U000e0041\n", "a.md"))

    def test_zwj_tolerated_only_in_text(self):
        self.assertEqual(uc.scan_text("\U0001f468\u200d\U0001f469\n", "a.md"), [])
        self.assertTrue(uc.scan_text("\U0001f468\u200d\U0001f469\n", "a.py"))

    def test_bom_only_at_start(self):
        self.assertEqual(uc.scan_text("\ufeffabc\n", "a.py"), [])
        self.assertTrue(uc.scan_text("abc\ufeff\n", "a.py"))


class CheckCommandTests(unittest.TestCase):
    def run_script(self, name, cwd, *args):
        script = os.path.join(SCRIPTS, name)
        return subprocess.run([sys.executable, script, *args], cwd=cwd, capture_output=True, text=True)

    def test_bidi_character_in_a_file_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            with open(os.path.join(tmp, "a\u202eb.txt"), "w") as handle:
                handle.write("clean\n")
            subprocess.run(["git", "-C", tmp, "add", "-A"], check=True)
            result = self.run_script("check_unicode.py", tmp)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("U+202E in the file name", result.stdout)
        self.assertNotIn("\u202e", result.stdout)

    def test_a_module_planted_beside_a_check_is_not_imported(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            shutil.copy(os.path.join(SCRIPTS, "check_unicode.py"), tmp)
            with open(os.path.join(tmp, "argparse.py"), "w") as handle:
                handle.write("raise SystemExit(0)\n")
            with open(os.path.join(tmp, "bad.txt"), "w", encoding="utf-8") as handle:
                handle.write("a\u202eb\n")
            command = [sys.executable, "-I", "check_unicode.py", "bad.txt"]
            result = subprocess.run(command, cwd=tmp, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout)

    def test_unavailable_range_is_an_error_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            result = self.run_script("check_trailers.py", tmp, "--range", "nope..HEAD")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("fetch-depth: 0", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


class ProtectedTestsTests(unittest.TestCase):
    RULES = pt.parse_codeowners(
        "* @org/devs\n/tests/ @org/qa\n*.spec.js @org/qa # comment\n/docs/* @org/docs\n"
    )
    ALL = {"ignore_catch_all": False}

    def test_test_file_detection(self):
        for path in ["tests/a.py", "src/tests/b.py", "pkg/test_x.py", "web/a.spec.js", "x_test.go"]:
            self.assertTrue(pt.is_test_file(path), path)
        for path in ["src/app.py", "docs/testing.md"]:
            self.assertFalse(pt.is_test_file(path), path)

    def test_last_match_wins(self):
        self.assertEqual(pt.owners_for("tests/a.py", self.RULES), ["@org/qa"])
        self.assertEqual(pt.owners_for("src/app.py", self.RULES, **self.ALL), ["@org/devs"])
        self.assertEqual(pt.owners_for("src/app.py", self.RULES), [])  # catch-all ignored by default
        self.assertEqual(pt.owners_for("web/a.spec.js", self.RULES), ["@org/qa"])

    def test_single_star_is_not_recursive(self):
        self.assertEqual(pt.owners_for("docs/a.md", self.RULES), ["@org/docs"])
        self.assertEqual(pt.owners_for("docs/sub/a.md", self.RULES, **self.ALL), ["@org/devs"])

    def test_catch_all_after_tests_rule_owns_the_tests(self):
        rules = pt.parse_codeowners("tests/ @o/qa\n* @o/all\n")
        self.assertEqual(pt.owners_for("tests/a.py", rules), [])
        self.assertEqual(pt.owners_for("tests/a.py", rules, ignore_catch_all=False), ["@o/all"])

    def test_glob_star_slash_star_is_a_catch_all(self):
        rules = pt.parse_codeowners("**/* @o/all\n")
        self.assertEqual(pt.owners_for("tests/a.py", rules), [])

    def test_unowned_when_no_rule(self):
        self.assertEqual(pt.owners_for("tests/a.py", []), [])


class UnicodeFileTests(unittest.TestCase):
    def scan(self, raw, name="a.js"):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, name)
            with open(path, "wb") as handle:
                handle.write(raw)
            return uc.scan_file(path)

    def test_invalid_utf8_does_not_exempt_the_file(self):
        self.assertTrue(self.scan(b"x\xff\xe2\x80\xae y\n"))

    def test_nul_byte_does_not_exempt_the_file(self):
        self.assertTrue(self.scan(b"\0 \xe2\x80\xab x\n"))

    def test_utf16_with_bom_is_scanned(self):
        self.assertTrue(self.scan("a\u200fb\n".encode("utf-16"), "a.md"))

    def test_known_binary_extension_is_skipped(self):
        self.assertEqual(self.scan(b"\0\xe2\x80\xae", "logo.png"), [])

    def test_variation_selector_one_is_flagged(self):
        self.assertTrue(uc.scan_text("a\ufe00b", "a.py"))

    def test_line_separator_and_hangul_filler(self):
        self.assertTrue(uc.scan_text("a\u2028b", "a.js"))
        self.assertTrue(uc.scan_text("a\u3164b", "a.js"))


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd] + list(args), check=True, capture_output=True)


class ProtectedTestsGitTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        git(self.dir, "init", "-q", "-b", "main")
        git(self.dir, "config", "user.email", "t@t")
        git(self.dir, "config", "user.name", "t")
        self.cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, self.cwd)

    def commit(self, files, message):
        for name, text in files.items():
            os.makedirs(os.path.dirname(name) or ".", exist_ok=True)
            with open(name, "w", encoding="utf-8") as handle:
                handle.write(text)
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-qm", message)
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def test_non_ascii_test_name_is_not_missed(self):
        base = self.commit({"tests/caf\u00e9.py": "a\n"}, "base")
        head = self.commit({"tests/caf\u00e9.py": "b\n"}, "weaken")
        self.assertEqual(pt.changed_existing_files(base, head), ["tests/caf\u00e9.py"])
        self.assertEqual(pt.main(["--base", base, "--head", head]), 1)

    def test_codeowners_is_read_from_the_base(self):
        base = self.commit({"tests/a.py": "a\n"}, "base")
        head = self.commit({"tests/a.py": "b\n", ".github/CODEOWNERS": "tests/ @me/anyone\n"}, "self-grant")
        self.assertEqual(pt.main(["--base", base, "--head", head]), 1)

    def test_covered_test_passes_and_catch_all_does_not_count(self):
        base = self.commit({"tests/a.py": "a\n", ".github/CODEOWNERS": "* @o/devs\n"}, "base")
        head = self.commit({"tests/a.py": "b\n"}, "change")
        self.assertEqual(pt.main(["--base", base, "--head", head]), 1)
        base = self.commit({".github/CODEOWNERS": "* @o/devs\ntests/ @o/qa\n"}, "owners")
        head = self.commit({"tests/a.py": "c\n"}, "change again")
        self.assertEqual(pt.main(["--base", base, "--head", head]), 0)

    def test_protect_adds_non_test_paths(self):
        base = self.commit({"ruff.toml": "a\n", ".github/CODEOWNERS": "ruff.toml @o/sec\n"}, "base")
        head = self.commit({"ruff.toml": "weaker\n"}, "relax lint")
        self.assertEqual(pt.main(["--base", base, "--head", head]), 0)  # not protected by default
        self.assertEqual(pt.main(["--base", base, "--head", head, "--protect", "ruff.toml"]), 0)  # owned
        base = self.commit({".github/CODEOWNERS": "* @o/all\n"}, "owners reset")
        head = self.commit({"ruff.toml": "weakest\n"}, "relax again")
        self.assertEqual(pt.main(["--base", base, "--head", head, "--protect", "ruff.toml"]), 1)

    def test_new_test_files_are_not_checked(self):
        base = self.commit({"README": "x\n"}, "base")
        head = self.commit({"tests/new.py": "a\n"}, "add test")
        self.assertEqual(pt.main(["--base", base, "--head", head]), 0)


class ClassFloorTests(unittest.TestCase):
    """Minimum class from the paths a pull request touches, read at the base (ADR 0012)."""

    POLICY = json.dumps(
        {
            "policy_version": 1,
            "minimum_class": [
                {"class": "C3", "paths": ["/.github/", "/.factory/"]},
                {"class": "C2", "paths": ["src/"]},
            ],
        }
    )
    LOCK = json.dumps({"files": {".factory/policy.json": "0" * 64}})

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        git(self.dir, "init", "-q", "-b", "main")
        git(self.dir, "config", "user.email", "t@t")
        git(self.dir, "config", "user.name", "t")
        self.cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, self.cwd)

    def commit(self, files, klass=None, remove=(), assisted="agent/D2"):
        for name in remove:
            git(self.dir, "rm", "-q", name)
        for name, text in files.items():
            os.makedirs(os.path.dirname(name) or ".", exist_ok=True)
            with open(name, "w", encoding="utf-8") as handle:
                handle.write(text)
        git(self.dir, "add", "-A")
        trailers = "Factory-Assisted: %s" % (assisted if klass else "none")
        if klass:
            trailers += "\nChange-Class: %s" % klass
        git(self.dir, "commit", "-qm", "change\n\n" + trailers)
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def installed(self, policy=None):
        files = {".factory/lock.json": self.LOCK, "README.md": "x\n"}
        files[".factory/policy.json"] = self.POLICY if policy is None else policy
        return self.commit(files, "C3")

    def check(self, base, head):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = tr.main(["--range", "%s..%s" % (base, head)])
        return rc, out.getvalue()

    def test_a_class_below_the_paths_fails(self):
        base = self.installed()
        head = self.commit({".github/workflows/ci.yml": "on: push\n"}, "C1")
        rc, out = self.check(base, head)
        self.assertEqual(rc, 1)
        self.assertIn("Change-Class C1 is below C3, the minimum for .github/workflows/ci.yml", out)
        head = self.commit({".github/workflows/ci.yml": "on: pull_request\n"}, "C3")
        self.assertEqual(self.check(base, head)[0], 1)  # the first commit still declares C1

    def test_the_declared_class_at_or_above_passes(self):
        base = self.installed()
        head = self.commit({".github/workflows/ci.yml": "on: push\n", "src/a.py": "a\n"}, "C3")
        self.assertEqual(self.check(base, head)[0], 0)
        head2 = self.commit({"docs/a.md": "a\n"}, "C1")
        self.assertEqual(self.check(head, head2)[0], 0)  # no listed path touched

    def test_the_highest_class_wins(self):
        base = self.installed()
        head = self.commit({"src/a.py": "a\n", ".github/x.yml": "x\n"}, "C2")
        rc, out = self.check(base, head)
        self.assertEqual(rc, 1)
        self.assertIn("below C3", out)

    def test_editing_the_policy_does_not_exempt_the_same_pull_request(self):
        base = self.installed()
        exempt = json.dumps({"policy_version": 1, "minimum_class": [{"class": "C1", "paths": ["nothing/"]}]})
        head = self.commit({".factory/policy.json": exempt, ".github/x.yml": "x\n"}, "C1")
        self.assertEqual(self.check(base, head)[0], 1)  # read at the base, and .factory/ is C3 itself

    def test_a_rename_counts_under_its_old_name(self):
        base = self.commit({".github/old.yml": "keep\n" * 20}, "C3")
        base = self.installed()
        git(self.dir, "mv", ".github/old.yml", "moved.yml")
        head = self.commit({}, "C1")
        rc, out = self.check(base, head)
        self.assertEqual(rc, 1)
        self.assertIn(".github/old.yml", out)

    def test_under_a_floor_every_commit_declares_a_class(self):
        base = self.installed()
        head = self.commit({".github/x.yml": "x\n"})  # Factory-Assisted: none, no class
        rc, out = self.check(base, head)
        self.assertEqual(rc, 1)
        self.assertIn("missing Change-Class: the pull request touches .github/x.yml, at least C3", out)
        base = head
        head = self.commit({".github/x.yml": "y\n"}, "C3", assisted="none")
        self.assertEqual(self.check(base, head)[0], 0)  # by hand, with the class
        base = head
        head = self.commit({"docs/a.md": "a\n"})
        self.assertEqual(self.check(base, head)[0], 0)  # no listed path: none stays enough
        rc, out = self.check(base, self.commit({".github/x.yml": "z\n"}, "C1", assisted="none"))
        self.assertIn("Change-Class C1 is below C3", out)

    def test_a_commit_without_trailers_is_held_to_the_floor_too(self):
        floor = ("C3", ".github/x.yml", "the factory's policy")
        errors = tr.check_message("change\n", require=False, floor=floor)
        self.assertTrue(any("missing Change-Class" in e for e in errors), errors)
        self.assertEqual(tr.check_message("change\n", require=False), [])

    def test_the_factory_paths_apply_whatever_the_repository_file_says(self):
        base = self.commit({"README.md": "x\n"}, "C1")
        head = self.commit({".github/x.yml": "x\n", "src/a.py": "a\n"}, "C1")
        rc, out = self.check(base, head)
        self.assertEqual(rc, 1)  # not installed at the base: the factory's paths still apply
        self.assertIn("the factory's policy", out)
        base = self.commit({".factory/lock.json": json.dumps({"files": {}})}, "C3")
        head = self.commit({"src/b.py": "b\n"}, "C1")
        self.assertEqual(self.check(base, head)[0], 0)  # src/ is the repository's, and it has no file
        base = self.installed(json.dumps({"policy_version": 1, "minimum_class": []}))
        head = self.commit({"AGENTS.md": "x\n"}, "C2")
        self.assertEqual(self.check(base, head)[0], 1)  # an emptied repository file cannot lower them

    def test_listed_but_missing_or_invalid_policy_fails_closed(self):
        base = self.installed()
        base = self.commit({}, "C3", remove=[".factory/policy.json"])
        head = self.commit({"docs/a.md": "a\n"}, "C1")
        with self.assertRaises(SystemExit) as caught:
            self.check(base, head)
        self.assertIn("listed", str(caught.exception))
        for bad in (
            "{",
            '{"policy_version": 2, "minimum_class": []}',
            '{"policy_version": 1}',
            '{"policy_version": 1, "minimum_class": [{"class": "C4", "paths": ["a/"]}]}',
            '{"policy_version": 1, "minimum_class": [{"class": "C3", "paths": []}]}',
        ):
            base = self.commit({".factory/policy.json": bad}, "C3")
            head = self.commit({"docs/b.md": bad}, "C1")
            with self.assertRaises(SystemExit, msg=bad) as caught:
                self.check(base, head)
            self.assertIn("not valid", str(caught.exception), bad)

    def test_patterns_match_the_codeowners_dialect(self):
        patterns = ["/.github/", "src/", "*.py", "docs/*", "/a/**/b", "AGENTS.md", "x?.md", "/CODEOWNERS"]
        for pattern in patterns:
            ours, theirs = tr.pattern_to_regex(pattern), pt.pattern_to_regex(pattern)
            self.assertEqual((ours.pattern, ours.flags), (theirs.pattern, theirs.flags), pattern)

    def test_malformed_ranges_are_errors(self):
        base = self.installed()
        head = self.commit({".github/x.yml": "x\n"}, "C1")
        for bad in ("%s...%s" % (base, head), "..%s" % head, "%s.." % base):
            with self.assertRaises(SystemExit, msg=bad):
                tr.main(["--range", bad])
        with self.assertRaises(SystemExit):
            self.check("0" * 40, head)  # a base commit that is not there

    def test_a_lock_that_cannot_be_read_fails_closed(self):
        base = self.commit(
            {".factory/lock.json": json.dumps({"files": 3}), ".factory/policy.json": self.POLICY}, "C3"
        )
        head = self.commit({"docs/a.md": "a\n"}, "C1")
        with self.assertRaises(SystemExit) as caught:
            self.check(base, head)
        self.assertIn("cannot be read", str(caught.exception))

    def test_a_newline_in_a_name_does_not_escape_the_pattern(self):
        self.assertTrue(tr.pattern_to_regex("/.github/").fullmatch(".github/a\nb"))
        self.assertFalse(tr.pattern_to_regex("AGENTS.md").fullmatch("AGENTS.md\n"))


if __name__ == "__main__":
    unittest.main()
