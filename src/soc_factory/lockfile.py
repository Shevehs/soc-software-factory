"""The lock file, .factory/lock.json: what was installed, from which version, with which digests."""

import json
import os
import re
from pathlib import Path

from soc_factory import errors, integrity, paths
from soc_factory.integrations import git

LOCK_PATH = ".factory/lock.json"
LOCK_SCHEMA = 1  # raise when a lock file can no longer be understood by older commands
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(-dev)?$")


def load_lock(target):
    """Read and validate the lock file; None when absent, FactoryError when malformed."""
    path = target / LOCK_PATH
    if os.path.islink(path):
        raise errors.FactoryError("lock file is a symlink: %s" % LOCK_PATH)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        files, params = data["files"], data["params"]
        data["factory_version"], data["source_ref"], params["tool"]
        schema = int(data.get("schema", LOCK_SCHEMA))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise errors.FactoryError("malformed lock file %s (%s)" % (LOCK_PATH, exc)) from exc
    if schema > LOCK_SCHEMA:
        raise errors.FactoryError(
            "this repository was installed by a newer factory (lock schema %d): upgrade the command" % schema
        )
    if not isinstance(files, dict) or not isinstance(params, dict):
        raise errors.FactoryError("malformed lock file %s" % LOCK_PATH)
    for rel in files:
        parts = Path(rel).parts
        if os.path.isabs(rel) or not parts or ".." in parts or "." in parts:
            raise errors.FactoryError("lock file lists an unsafe path: %r" % rel)
    return data


def version_key(text):
    """Sortable form of a factory version; a -dev version comes before its release."""
    match = VERSION_RE.fullmatch(str(text))
    if not match:
        raise errors.FactoryError("unreadable factory version %r" % errors.clean(text))
    return tuple(int(part) for part in match.groups()[:3]) + (0 if match.group(4) else 1,)


def save_lock(target, params, locked):
    """Write `.factory/lock.json`: factory version and source, parameters, each file's hash."""
    integrity.check_dest(target, LOCK_PATH)
    data = {
        "schema": LOCK_SCHEMA,
        "factory_version": paths.read_source("VERSION").strip(),
        "source_ref": git.source_ref(),
        "params": params,
        "files": locked,
    }
    integrity.write(target, LOCK_PATH, json.dumps(data, indent=2, sort_keys=True) + "\n", False)
