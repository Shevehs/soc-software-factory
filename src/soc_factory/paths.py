"""Where the files the command ships are: the clone, or the folder in the installed package (ADR 0013).

Read these as `paths.ROOT` and `paths.PACKAGED`, never copied with `from soc_factory.paths import ROOT`:
a test that changes them must be seen by the code that reads them.
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGED = (HERE / "data" / "VERSION").is_file()  # installed as `soc-factory`, not run from a clone
ROOT = HERE / "data" if PACKAGED else HERE.parent.parent  # src/soc_factory -> the clone
