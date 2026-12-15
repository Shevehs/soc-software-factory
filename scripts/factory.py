#!/usr/bin/env python3
"""Run soc-factory from a clone, without installing it (ADR 0002); the code is in src/soc_factory."""

import sys
from pathlib import Path

# first on the path: the clone's code wins over an installed soc_factory
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from soc_factory.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
