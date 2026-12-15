"""What `doctor`, `sync` and `check --staged` report on a repository (ADR 0013).

They import the shipped checks by name (`check_unicode`, `check_trailers`, `check_protected_tests`), from
the folder the installer copies them from: `paths.checks_on_path()` puts it on the import path first.
"""

from soc_factory import paths

paths.checks_on_path()
