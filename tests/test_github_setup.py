"""`github-setup` adds and tightens, never loosens; `--repo` is read from `origin` when absent."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import cli, errors, paths  # noqa: E402
from soc_factory.integrations import github  # noqa: E402

PUT = [("PUT", "repos/acme/code/rulesets/7")]
BYPASS = {"actor_id": 5, "actor_type": "Integration", "bypass_mode": "always"}


def wanted():
    return json.loads(paths.read_source(github.RULESET_PATH))


def by_type(ruleset):
    return {rule["type"]: rule.get("parameters") for rule in ruleset["rules"]}


class FakeGitHub:
    """One repository with the factory's ruleset (or none) and one of its own; records every call."""

    def __init__(self, stored=None, lose=None):
        self.ruleset = None if stored is None else dict(stored, id=7)
        self.lose = lose  # what the "server" does to a body before keeping it
        self.writes, self.calls = [], []

    def __call__(self, args, body=None):
        self.calls.append(list(args))
        if args[0] == "-X":
            self.writes.append((args[1], args[2]))
            stored = copy.deepcopy(body)
            if self.lose:
                self.lose(stored)
            self.ruleset = dict(stored, id=7)
            return self.ruleset
        if args[0].split("?")[0].endswith("/rulesets"):
            mine = [] if self.ruleset is None else [{"id": 7, "name": self.ruleset["name"]}]
            return [{"id": 3, "name": "releases"}, *mine]
        return copy.deepcopy(self.ruleset)


class SetupCase(unittest.TestCase):
    def setup_run(self, fake, *argv, repo=("--repo", "acme/code")):
        lines = []
        with mock.patch.object(github, "gh_api", fake):
            args = cli.build_parser().parse_args(["github-setup", *repo, *argv])
            try:
                rc = github.cmd_github_setup(args, lines.append)
            except errors.FactoryError as exc:
                rc = 1
                lines.append("error: %s" % exc)
        return rc, "\n".join(lines)

    def apply(self, stored):
        """Apply over `stored`; return what GitHub now holds and the output."""
        fake = FakeGitHub(stored)
        rc, out = self.setup_run(fake, "--apply")
        self.assertEqual(rc, 0, out)
        return fake.ruleset, out


class ProtectionTests(SetupCase):
    def setUp(self):
        self.stored = wanted()
        self.stored["rules"] = [r for r in self.stored["rules"] if r["type"] != "deletion"]  # to be fixed

    def test_1_no_ruleset_yet_creates_the_factory_one(self):
        fake = FakeGitHub()
        rc, out = self.setup_run(fake, "--apply")
        self.assertEqual(rc, 0, out)
        self.assertEqual(fake.writes, [("POST", "repos/acme/code/rulesets")])
        self.assertEqual(by_type(fake.ruleset), by_type(wanted()))

    def test_2_an_extra_required_check_stays(self):
        by_type(self.stored)["required_status_checks"]["required_status_checks"] = [{"context": "build"}]
        kept, _ = self.apply(self.stored)
        checks = by_type(kept)["required_status_checks"]["required_status_checks"]
        self.assertEqual(checks, [{"context": "build"}, {"context": "guardrails", "integration_id": 15368}])

    def test_3_extra_rules_stay(self):
        self.stored["rules"].append({"type": "required_signatures"})
        kept, _ = self.apply(self.stored)
        self.assertIn("required_signatures", by_type(kept))
        self.assertIn("deletion", by_type(kept))

    def test_4_extra_protected_branches_stay(self):
        self.stored["conditions"]["ref_name"]["include"] = ["refs/heads/release/*"]
        kept, _ = self.apply(self.stored)
        self.assertEqual(
            kept["conditions"]["ref_name"]["include"], ["refs/heads/release/*", "~DEFAULT_BRANCH"]
        )

    def test_5_stricter_values_stay_and_weaker_ones_are_raised(self):
        pull = by_type(self.stored)["pull_request"]
        pull.update(required_approving_review_count=2, require_code_owner_review=False)
        by_type(self.stored)["required_status_checks"]["do_not_enforce_on_create"] = False
        kept, _ = self.apply(self.stored)
        self.assertEqual(by_type(kept)["pull_request"]["required_approving_review_count"], 2)
        self.assertTrue(by_type(kept)["pull_request"]["require_code_owner_review"])
        self.assertFalse(by_type(kept)["required_status_checks"]["do_not_enforce_on_create"])

    def test_6_settings_the_factory_does_not_set_stay(self):
        by_type(self.stored)["pull_request"]["allowed_merge_methods"] = ["squash"]
        kept, _ = self.apply(self.stored)
        self.assertEqual(by_type(kept)["pull_request"]["allowed_merge_methods"], ["squash"])

    def test_7_a_ruleset_that_is_not_enforced_becomes_active(self):
        for state in ("evaluate", "disabled"):
            stored = dict(wanted(), enforcement=state)
            self.assertEqual(self.apply(stored)[0]["enforcement"], "active")

    def test_8_bypass_actors_and_excluded_branches_are_removed_and_named(self):
        self.stored["bypass_actors"] = [BYPASS]
        self.stored["conditions"]["ref_name"]["exclude"] = ["refs/heads/hotfix"]
        kept, out = self.apply(self.stored)
        self.assertEqual(kept["bypass_actors"], [])
        self.assertEqual(kept["conditions"]["ref_name"]["exclude"], [])
        self.assertIn("Integration", out)
        self.assertIn("refs/heads/hotfix", out)

    def test_9_without_apply_it_says_and_writes_nothing(self):
        self.stored["bypass_actors"] = [BYPASS]
        fake = FakeGitHub(self.stored)
        rc, out = self.setup_run(fake)
        self.assertEqual((rc, fake.writes), (1, []), out)
        for needle in ("rule deletion is missing", "bypass_actors", "Integration"):
            self.assertIn(needle, out)

    def test_10_the_read_back_fails_when_something_is_lost(self):
        self.stored["rules"].append({"type": "required_signatures"})
        by_type(self.stored)["pull_request"]["allowed_merge_methods"] = ["squash"]

        def lose_rule(body):
            body["rules"] = [r for r in body["rules"] if r["type"] != "required_signatures"]

        def lose_setting(body):
            by_type(body)["pull_request"].pop("allowed_merge_methods")

        for lose, needle in ((lose_rule, "required_signatures"), (lose_setting, "allowed_merge_methods")):
            rc, out = self.setup_run(FakeGitHub(self.stored, lose), "--apply")
            self.assertEqual(rc, 1, out)
            self.assertIn(needle, out)
            self.assertIn("did not keep", out)

    def test_11_nothing_else_is_touched(self):
        fake = FakeGitHub(self.stored)
        self.setup_run(fake, "--apply")
        self.assertEqual(fake.writes, PUT)
        for call in fake.calls:
            self.assertIn("/rulesets", " ".join(call))
            self.assertNotIn("rulesets/3", " ".join(call))

    def test_12_a_second_run_changes_nothing(self):
        self.stored["rules"].append({"type": "required_signatures"})
        by_type(self.stored)["pull_request"]["required_approving_review_count"] = 2
        fake = FakeGitHub(self.stored)
        self.setup_run(fake, "--apply")
        rc, out = self.setup_run(fake, "--apply")
        self.assertEqual((rc, fake.writes), (0, PUT), out)
        self.assertEqual(self.setup_run(fake)[0], 0)

    def test_a_hidden_bypass_list_is_never_taken_as_empty(self):
        hidden = wanted()
        del hidden["bypass_actors"]
        self.assertNotEqual(github.ruleset_drift(wanted(), hidden), [])
        for argv in ((), ("--apply",)):
            fake = FakeGitHub(hidden)
            rc, out = self.setup_run(fake, *argv)
            self.assertEqual((rc, fake.writes), (1, []), out)
            self.assertIn("not visible", out)

    def test_a_tag_ruleset_with_the_same_name_is_not_turned_into_a_branch_one(self):
        fake = FakeGitHub(dict(wanted(), target="tag"))
        rc, out = self.setup_run(fake, "--apply")
        self.assertEqual((rc, fake.writes), (1, []), out)
        self.assertIn("rename it", out)


class RepositoryFromOriginTests(SetupCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CEILING_DIRECTORIES=str(self.root.parent),
        )
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)

    def git(self, *args):
        subprocess.run(["git", *args], check=True, capture_output=True)

    def origin(self, url):
        self.git("init", "-q")
        self.git("remote", "add", "origin", url)

    def inferred(self):
        fake = FakeGitHub()
        rc, out = self.setup_run(fake, repo=())
        return fake, out

    def test_r1_https_and_ssh_from_a_subfolder(self):
        self.origin("https://github.com/acme/code.git")
        (self.root / "sub").mkdir()
        os.chdir(self.root / "sub")
        for url in (
            "https://github.com/acme/code.git",
            "https://github.com/acme/code",
            "git@github.com:acme/code.git",
            "ssh://git@github.com/acme/code.git",
        ):
            self.git("remote", "set-url", "origin", url)
            fake, out = self.inferred()
            self.assertIn("repos/acme/code/rulesets", fake.calls[0][0], url)

    def test_r2_the_name_is_printed_before_anything(self):
        self.origin("https://github.com/acme/code.git")
        seen = []
        fake = FakeGitHub()

        def api(args, body=None):
            seen.append(list(lines))
            return fake(args, body)

        lines = []
        with mock.patch.object(github, "gh_api", api):
            args = cli.build_parser().parse_args(["github-setup", "--apply"])
            github.cmd_github_setup(args, lines.append)
        self.assertEqual(seen[0], ["repository: acme/code (from origin)"])

    def test_an_inferred_repository_is_only_used_on_github_com(self):
        self.origin("https://github.com/acme/code.git")
        os.environ["GH_HOST"] = "ghe.example.test"
        for repo, host in (((), "github.com"), (("--repo", "acme/code"), "ghe.example.test")):
            seen = []
            fake = FakeGitHub()

            def api(args, body=None, seen=seen, fake=fake):
                seen.append(os.environ.get("GH_HOST"))
                return fake(args, body)

            self.setup_run(api, "--apply", repo=repo)
            self.assertEqual(set(seen), {host})
            self.assertEqual(os.environ["GH_HOST"], "ghe.example.test")

    def test_r3_repo_given_wins(self):
        self.origin("https://github.com/other/thing.git")
        fake = FakeGitHub()
        rc, out = self.setup_run(fake)
        self.assertIn("repos/acme/code/rulesets", fake.calls[0][0])
        self.assertNotIn("other/thing", out)

    def test_r4_anything_else_asks_for_repo_and_calls_nothing(self):
        def check():
            fake, out = self.inferred()
            self.assertEqual(fake.calls, [], out)
            self.assertIn("--repo", out)

        check()  # not a repository
        self.git("init", "-q")
        check()  # no origin
        self.git("remote", "add", "origin", "https://github.com/acme/code.git")
        for url in (
            "https://gitlab.com/acme/code.git",
            "https://evilgithub.com/acme/code.git",
            "https://github.com.evil.test/acme/code.git",
            "git@evilgithub.com:acme/code.git",
            "https://example.test/github.com/acme/code",
            "../github.com/acme/code",
            "https://github.com/acme/code/extra",
        ):
            self.git("remote", "set-url", "origin", url)
            check()

    def test_r5_a_token_in_the_url_is_never_printed(self):
        for url in (
            "https://x-access-token:s3cretvalue@github.com/acme/code.git",
            "https://s3cretvalue@gitlab.com/acme/code.git",
        ):
            self.git("init", "-q")
            subprocess.run(["git", "remote", "remove", "origin"], capture_output=True)
            self.git("remote", "add", "origin", url)
            self.assertNotIn("s3cretvalue", self.inferred()[1])

    def test_r6_a_fork_uses_origin_not_upstream(self):
        self.origin("https://github.com/acme/code.git")
        self.git("remote", "add", "upstream", "https://github.com/other/code.git")
        fake, out = self.inferred()
        self.assertIn("repos/acme/code/rulesets", fake.calls[0][0])
        self.assertNotIn("other/code", out)


if __name__ == "__main__":
    unittest.main()
