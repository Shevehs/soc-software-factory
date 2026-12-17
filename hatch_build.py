"""Build hook: record the commit the package is built from, as soc_factory/toolkit/COMMIT."""

import os
import subprocess
import tempfile

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


def commit_of(root):
    """Commit of the checkout at `root`, or None: not its own repository, or uncommitted changes."""
    if not os.path.exists(os.path.join(root, ".git")):  # never the repository that happens to surround it
        return None

    def git(*args):
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=True).stdout

    try:
        if git("status", "--porcelain", "--untracked-files=all").strip():
            return None
        return git("rev-parse", "HEAD").strip()
    except (OSError, subprocess.CalledProcessError):
        return None


class CustomBuildHook(BuildHookInterface):
    """Ship the commit of the sources in the source archive and in the wheel."""

    def initialize(self, version, build_data):
        """Add the COMMIT file to the files of the build, when the commit is known."""
        recorded = os.path.join(self.root, "COMMIT")
        # a COMMIT file is only trusted in a source archive: in a checkout, git knows better
        if os.path.exists(os.path.join(self.root, ".git")) or not os.path.isfile(recorded):
            commit = commit_of(self.root)
            if commit is None:
                return
            handle, recorded = tempfile.mkstemp(prefix="soc-factory-commit-")
            with os.fdopen(handle, "w") as out:
                out.write(commit + "\n")
        target = "COMMIT" if self.target_name == "sdist" else "soc_factory/toolkit/COMMIT"
        build_data["force_include"][recorded] = target
