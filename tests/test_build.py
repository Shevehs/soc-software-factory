"""hatch_build.commit_of: the commit recorded in the package."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_hook():
    """Import hatch_build.py with a stand-in for hatchling, which the tests do not need."""
    interface = types.ModuleType("hatchling.builders.hooks.plugin.interface")
    interface.BuildHookInterface = object
    stubs = {
        name: types.ModuleType(name)
        for name in (
            "hatchling",
            "hatchling.builders",
            "hatchling.builders.hooks",
            "hatchling.builders.hooks.plugin",
        )
    }
    stubs[interface.__name__] = interface
    saved = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("hatch_build", ROOT / "hatch_build.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for name, previous in saved.items():
            if previous is None:
                del sys.modules[name]
            else:
                sys.modules[name] = previous


class CommitOfTests(unittest.TestCase):
    def test_only_a_clean_checkout_of_its_own_has_a_commit(self):
        hook = load_hook()
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        with tempfile.TemporaryDirectory() as tmp:

            def git(*args):
                return subprocess.run(
                    ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
                    check=True,
                    capture_output=True,
                    text=True,
                    env=env,
                ).stdout.strip()

            self.assertIsNone(hook.commit_of(tmp))
            git("init", "-q")
            Path(tmp, "a").write_text("a")
            git("add", "a")
            git("commit", "-qm", "a")
            self.assertEqual(hook.commit_of(tmp), git("rev-parse", "HEAD"))
            Path(tmp, "untracked").write_text("x")
            self.assertIsNone(hook.commit_of(tmp))
            nested = Path(tmp, "nested")
            nested.mkdir()
            self.assertIsNone(hook.commit_of(str(nested)))  # the surrounding repository does not count


if __name__ == "__main__":
    unittest.main()
