"""Where the files the command ships are, and how the command names and finds itself (ADR 0013).

The shipped files are in the clone, or in a folder of the installed package. `cli()` and `own_command()` name
the command in messages and hooks; `checks_on_path()` lets the diagnostics import the shipped checks.

Read these as `paths.ROOT` and `paths.PACKAGED`, never copied with `from soc_factory.paths import ROOT`:
a test that changes them must be seen by the code that reads them.
"""

import os
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGED = (HERE / "toolkit" / "VERSION").is_file()  # installed as `soc-factory`, not run from a clone
ROOT = HERE / "toolkit" if PACKAGED else HERE.parent.parent  # src/soc_factory -> the clone


def read_source(relative):
    """The text of a file of the factory, from the clone or from the installed package."""
    return (ROOT / relative).read_text(encoding="utf-8")


def cli():
    """How to run this tool again, as a command that can be pasted."""
    if PACKAGED:
        return "soc-factory"
    return "python3 %s" % shlex.quote(str(ROOT / "scripts" / "factory.py"))


def checks_on_path():
    """Put the shipped checks on the import path, for the modules that import them by name."""
    scripts = str(ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)


def own_command():
    """This command as full paths, for a hook that must not depend on the PATH."""
    if PACKAGED:
        return [os.path.abspath(sys.argv[0])]
    return [sys.executable, str(ROOT / "scripts" / "factory.py")]
